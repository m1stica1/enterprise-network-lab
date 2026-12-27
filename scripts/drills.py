"""Inject reversible link failures inside the lab and measure their effect."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import re
import time

from .checks import SERVER, VIP, check, external, http, require
from .control import CLIENTS, bgp_paths, inside, ready, route, wait_for


@contextmanager
def disconnected(node, dev):
    print(f"Link down: {node}/{dev}", flush=True)
    try:
        inside(node, "ip", "link", "set", dev, "down")
        yield
    finally:
        inside(node, "ip", "link", "set", dev, "up")
        print(f"Link restored: {node}/{dev}", flush=True)


def path(node, network):
    routes = json.loads(inside(node, "ip", "-j", "route", "show", network))
    if not routes:
        return None
    return {field: routes[0][field] for field in ("dev", "gateway", "protocol")}


def summarize_ping(log):
    counts = re.search(r"(\d+) packets transmitted, (\d+) received", log)
    stamps = [float(t) for t in re.findall(r"^\[([0-9.]+)\] .*bytes from ", log, re.M)]
    require(counts and len(stamps) >= 2, "No usable timestamped ping sample")
    sent, received = map(int, counts.groups())
    require(len(stamps) == received, "Incomplete ping output")
    return {"sent": sent, "received": received, "lost": sent - received,
            "max_reply_gap_s": round(max(b - a for a, b in zip(stamps, stamps[1:])), 3)}


def ospf_drill():
    network = "10.20.20.0/24"
    result = {"before": path("west", network)}
    with ThreadPoolExecutor(max_workers=1) as pool:
        # Keep the WireGuard interface administratively up. OSPF has to detect loss.
        ping = pool.submit(inside, "pcwest", "ping", "-n", "-D", "-i", "0.2", "-c", "60", "-W", "1", SERVER)
        time.sleep(1.5)
        with disconnected("hq", "eth3"):
            start = time.monotonic()
            wait_for(lambda: route("west", SERVER) == "wg-east"
                     and route("hq", "10.10.10.1") == "wg-east", "bidirectional OSPF detour", 25)
            require(http("pcwest", SERVER)["node"] == "server", "Portal unavailable on detour")
            result["detour_verified_s"] = round(time.monotonic() - start, 3)
            result["during"] = path("west", network)
            result["return_path"] = path("hq", "10.10.10.0/24")
            result["ping"] = summarize_ping(ping.result())
    wait_for(ready, "OSPF failback")
    result["after"] = path("west", network)
    require(result["before"] == result["after"], "OSPF path did not revert")
    return result


def provider_drill():
    result = {"before": path("hq", VIP + "/32")}
    with disconnected("isp1", "eth1"):
        start = time.monotonic()
        wait_for(lambda: route("hq", VIP) == "eth2"
                 and bgp_paths() == {"192.0.2.6": (100, True)}, "ISP2 best path")
        result["during"] = path("hq", VIP + "/32")
        result["connections"] = {c: wait_for(lambda: external(c, "isp2"), "ISP2 SNAT") for c in CLIENTS}
        result["backup_verified_s"] = round(time.monotonic() - start, 3)
        time.sleep(6)  # allow two 2s monitoring evaluations and a scrape
        with disconnected("isp2", "eth1"):
            wait_for(lambda: all(path(r, VIP + "/32") is None for r in ("hq", "west", "east")),
                     "withdrawal from BGP and both branch routing tables")
            for c in CLIENTS:
                require(http(c, SERVER)["node"] == "server", f"{c} lost internal service")
            result["both_down"] = {"vip_routes": 0, "internal_http": "up at both branches"}
            time.sleep(8)
        wait_for(lambda: external("pcwest", "isp2"), "backup after total provider loss")
    wait_for(ready, "ISP1 failback")
    result["after"] = path("hq", VIP + "/32")
    require(result["before"] == result["after"], "ISP1 did not regain preference")
    return result


def drill():
    data = {"baseline": check()}
    data["ospf"] = ospf_drill()
    data["bgp"] = provider_drill()
    check()
    data["final_checks"] = "passed"
    return data
