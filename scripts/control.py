"""Docker is the only host dependency besides Python."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess as sp
import time

ROOT = Path(__file__).resolve().parents[1]
CLAB = "ghcr.io/srl-labs/clab:0.68.0@sha256:22b2389319f3793d151fc0e4d91e59889a0b9584ad7aa257c04355d0e7af1874"
SITES = ("hq", "west", "east")
CLIENTS = ("pcwest", "pceast")
NODES = (*SITES, "isp1", "isp2", "server", *CLIENTS)


def docker(*args, stdin=None, capture=True, timeout=40):
    result = sp.run(["docker", *args], cwd=ROOT, input=stdin, text=True, encoding="utf-8",
                    errors="replace", capture_output=capture, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"docker {' '.join(args[:4])} failed: {result.stderr or 'see log above'}")
    return (result.stdout or "").strip()


def inside(node, *args):
    if node not in NODES:
        raise ValueError(f"Unknown lab node {node}")
    return docker("exec", "clab-enl-" + node, *args)


def containerlab(action):
    if action not in ("deploy", "destroy"):
        raise ValueError(action)
    if action == "destroy":
        if not docker("ps", "-aq", "--filter", "label=containerlab=enl"):
            print("No enl nodes to destroy.")
            return
        if docker("ps", "-q", "--filter", "network=enl-mgmt", "--filter", "label=com.docker.compose.project=enl-mon"):
            raise RuntimeError("Run docker compose -f monitoring/compose.yaml down before removing the network.")
    topology = (ROOT / "topology/enl.clab.yml").read_text()
    docker("run", "--rm", "-i", "--privileged", "--pid=host", "--network=host",
           "-v", "/var/run/docker.sock:/var/run/docker.sock", "-w", "/tmp", CLAB,
           "sh", "-ec", f"cat > enl.clab.yml; containerlab {action} -t enl.clab.yml",
           stdin=topology, capture=False, timeout=240)


def configure():
    # The private keys never leave their own namespaces.
    keys = {site: inside(site, "sh", "-ec", "umask 077; wg genkey > /run/site.key; wg pubkey < /run/site.key")
            for site in SITES}

    def setup(node):
        peers = [f"{peer}={public}" for peer, public in keys.items() if peer != node and node in SITES]
        inside(node, "python3", "/opt/enl/setup.py", node, *peers)

    with ThreadPoolExecutor(max_workers=6) as pool:
        for batch in (NODES[:-2], CLIENTS):
            list(pool.map(setup, batch))


def wait_for(check, reason, seconds=60):
    deadline = time.monotonic() + seconds
    last = ""
    while time.monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except (RuntimeError, ValueError, KeyError) as error:
            last = str(error)
        time.sleep(0.5)
    raise RuntimeError(f"Timeout waiting for {reason}. {last}")


def route(node, destination):
    rows = json.loads(inside(node, "ip", "-j", "route", "get", destination))
    return rows[0]["dev"]


def bgp_paths():
    raw = inside("hq", "vtysh", "-c", "show bgp ipv4 unicast 198.51.100.42/32 json")
    return {path["peer"]["peerId"]: (path["locPrf"], path.get("bestpath", {}).get("overall", False))
            for path in json.loads(raw).get("paths", []) if path.get("valid")}


def ready():
    return (route("hq", "198.51.100.42") == "eth1"
            and route("hq", "10.10.10.1") == "wg-west"
            and route("hq", "10.30.30.1") == "wg-east"
            and route("west", "10.20.20.10") == route("east", "10.20.20.10") == "wg-hq"
            and all(inside(site, "vtysh", "-c", "show ip ospf neighbor").count("Full/") == 2
                    for site in SITES)
            and all(route(site, "198.51.100.42") == "wg-hq" for site in ("west", "east"))
            and bgp_paths() == {"192.0.2.2": (200, True), "192.0.2.6": (100, False)})


def deploy():
    if docker("ps", "-aq", "--filter", "label=containerlab=enl") or \
            "enl-mgmt" in docker("network", "ls", "--format", "{{.Name}}").splitlines():
        raise RuntimeError("Lab name or network already in use. Inspect before running down.")
    docker("build", "-t", "enl-node:1", ".", capture=False, timeout=900)
    containerlab("deploy")
    configure()
    wait_for(ready, "two eBGP paths and all OSPF adjacencies", 90)
    print("Both providers and all three office tunnels are ready.")
