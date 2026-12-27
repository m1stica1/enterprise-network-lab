"""Configure one freshly deployed Containerlab network namespace."""
import os
from pathlib import Path
import subprocess as sp
import sys

HERE = Path(__file__).parent
# (link, local transport, peer transport, local overlay, UDP port) per tunnel
TUNNELS = {
    "hq": {
        "west": ("eth3", "172.20.0.1", "172.20.0.2", "10.255.0.1", 51820),
        "east": ("eth4", "172.20.0.5", "172.20.0.6", "10.255.0.5", 51821),
    },
    "west": {
        "hq": ("eth1", "172.20.0.2", "172.20.0.1", "10.255.0.2", 51820),
        "east": ("eth2", "172.20.0.9", "172.20.0.10", "10.255.0.9", 51822),
    },
    "east": {
        "hq": ("eth1", "172.20.0.6", "172.20.0.5", "10.255.0.6", 51821),
        "west": ("eth2", "172.20.0.10", "172.20.0.9", "10.255.0.10", 51822),
    },
}
LANS = {"hq": ("eth5", 20), "west": ("eth3", 10), "east": ("eth3", 30),
        "server": ("eth1", 20), "pcwest": ("eth1", 10), "pceast": ("eth1", 30)}
ISP = {"isp1": "192.0.2.2", "isp2": "192.0.2.6"}


def run(*args):
    sp.run(args, check=True)


def address(dev, value):
    run("ip", "address", "add", value, "dev", dev)


def background(*args):
    with open("/var/log/enl.log", "ab") as log:
        sp.Popen(args, start_new_session=True, stdin=sp.DEVNULL, stdout=log, stderr=log)


def tunnel(peer, settings, key):
    dev, local, remote, overlay, port = settings
    wg = "wg-" + peer
    address(dev, local + "/30")
    run("ip", "link", "add", wg, "type", "wireguard")
    # One peer per interface. FRR, not wg-quick, installs the data routes.
    run("wg", "set", wg, "private-key", "/run/site.key", "listen-port", str(port),
        "peer", key, "allowed-ips", "0.0.0.0/0", "endpoint", f"{remote}:{port}")
    address(wg, overlay + "/30")
    run("ip", "link", "set", wg, "mtu", "1420", "multicast", "on", "up")


def lan(node):
    parent, tag = LANS[node]
    dev = f"lan{tag}"
    prefix = f"10.{tag}.{tag}."
    run("ip", "link", "add", "link", parent, "name", dev, "type", "vlan", "id", str(tag))
    run("ip", "link", "set", dev, "mtu", "1400", "up")
    if node.startswith("pc"):
        run("busybox", "udhcpc", "-i", dev, "-s", HERE / "lease.sh", "-n", "-t", "8", "-T", "1")
    elif node == "server":
        address(dev, prefix + "10/24")
        run("ip", "route", "add", "default", "via", prefix + "1")
        run("dnsmasq", "--bind-interfaces", "--listen-address=10.20.20.10", "--no-resolv",
            "--no-hosts", "--host-record=portal.enl.test,10.20.20.10")
    else:
        address(dev, prefix + "1/24")
        if node != "hq":
            run("dnsmasq", "--port=0", "--bind-interfaces", "--interface=" + dev,
                f"--dhcp-range={prefix}100,{prefix}149,255.255.255.0,1h",
                "--dhcp-option=option:dns-server,10.20.20.10", "--dhcp-authoritative",
                "--dhcp-leasefile=/run/leases")


def frr(node):
    run("install", "-o", "frr", "-g", "frr", "-m", "640",
        HERE / "routers" / (node + ".conf"), "/etc/frr/frr.conf")
    daemons = Path("/etc/frr/daemons")
    config = daemons.read_text()
    if node in TUNNELS:
        config = config.replace("ospfd=no", "ospfd=yes")
    if node in ISP or node == "hq":
        config = config.replace("bgpd=no", "bgpd=yes")
    daemons.write_text(config)
    run("/usr/lib/frr/frrinit.sh", "start")


def configure(node, keys):
    # eth0 is for management only. No fallback path through the Docker gateway.
    run("ip", "route", "del", "default", "dev", "eth0")
    run("sysctl", "-q", "-w", f"net.ipv4.ip_forward={int(node in TUNNELS)}")
    for path in Path("/proc/sys/net/ipv4/conf").glob("*/rp_filter"):
        path.write_text("0")
    if node in LANS:
        lan(node)
    if node == "hq":
        address("eth1", "192.0.2.1/30")
        address("eth2", "192.0.2.5/30")
    if node in ISP:
        address("eth1", ISP[node] + "/30")
        address("lo", "198.51.100.42/32")
    if node in TUNNELS:
        for peer, settings in TUNNELS[node].items():
            tunnel(peer, settings, keys[peer])
        os.unlink("/run/site.key")
        policy = "hq.nft" if node == "hq" else "branch.nft"
        run("nft", "-f", HERE / "firewall" / policy)
    if node in TUNNELS or node in ISP:
        frr(node)
    if node not in ("west", "east"):
        background("python3", HERE / "service.py", node)


if __name__ == "__main__":
    configure(sys.argv[1], dict(item.split("=", 1) for item in sys.argv[2:]))
