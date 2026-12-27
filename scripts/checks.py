"""Check the real forwarding path, including negative policy assertions."""
import json
from .control import CLIENTS, SITES, bgp_paths, inside, ready, wait_for

SERVER = "10.20.20.10"
VIP = "198.51.100.42"
PORTAL = "portal.enl.test"


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def http(node, host, port=8080):
    return json.loads(inside(node, "curl", "--noproxy", "*", "-fsS", "--max-time", "2",
                             f"http://{host}:{port}/"))


def external(node, isp):
    actual = http(node, VIP)
    required = {"node": isp, "peer": {"isp1": "192.0.2.1", "isp2": "192.0.2.5"}[isp], "port": 8080}
    require(actual == required, f"Unexpected egress for {node}: {actual}, wanted {required}")
    return actual


def counter():
    data = json.loads(inside("hq", "nft", "-j", "list", "counter", "inet", "office", "admin_denied"))
    return next(row["counter"]["packets"] for row in data["nftables"] if "counter" in row)


def check_client(node, tag):
    address, gateway, dns = inside(node, "cat", "/run/lease").split()
    prefix = f"10.{tag}.{tag}."
    require(address.startswith(prefix) and 100 <= int(address.split(".")[-1]) <= 149
            and gateway == prefix + "1" and dns == SERVER, f"Invalid DHCP lease on {node}")
    require(inside(node, "dig", "+short", "+tries=1", "+time=2", PORTAL, "A") == SERVER,
            f"Bad DNS response at {node}")
    actual = http(node, PORTAL)
    require(actual == {"node": "server", "port": 8080, "peer": address},
            f"Unexpected HTTP response on {node}: {actual}")
    before = counter()
    # A connection refused alone cannot prove that the firewall enforced policy.
    code = inside(node, "sh", "-c",
                  'curl --noproxy "*" -s -m 2 http://10.20.20.10:9090/ >/dev/null; echo $?')
    denied = counter() - before
    require(code == "7" and denied > 0, f"Admin policy failed for {node} (curl={code}, hits={denied})")
    return {"lease": address, "gateway": gateway, "dns": dns, "portal": actual,
            "admin_denied_packets": denied, "egress": external(node, "isp1")}


def check():
    wait_for(ready, "normal forwarding and all peers", 45)
    sessions = {}
    for site in SITES:
        handshakes = inside(site, "wg", "show", "all", "latest-handshakes").splitlines()
        require(len(handshakes) == 2 and all(int(row.split()[-1]) > 0 for row in handshakes),
                f"Incomplete WireGuard handshakes at {site}")
        sessions[site] = len(handshakes)
    require(http("hq", SERVER, 9090)["port"] == 9090, "Admin service is down at HQ")
    clients = {node: check_client(node, tag) for node, tag in zip(CLIENTS, (10, 30))}
    return {"bgp_localpref_and_best": bgp_paths(), "wireguard_peers_with_handshake": sessions,
            "admin_from_hq": "reachable", "clients": clients}
