"""Check relationships between FRR policies without starting any containers."""

import unittest
from pathlib import Path


ROUTERS = Path(__file__).resolve().parents[1] / "routers"
OFFICES = {"hq": "lan20", "west": "lan10", "east": "lan30"}
PROVIDERS = {
    # ISP name, HQ address, ISP address, ASN, local preference
    "isp1": ("192.0.2.1", "192.0.2.2", 65001, 200),
    "isp2": ("192.0.2.5", "192.0.2.6", 65002, 100),
}
SERVICE = "198.51.100.42/32"


def lines(node):
    return (ROUTERS / f"{node}.conf").read_text(encoding="utf-8").splitlines()


def section(node, header):
    config = lines(node)
    start = config.index(header) + 1
    return [s.strip() for s in config[start:config.index("exit", start)]]


class RoutingPolicy(unittest.TestCase):
    def test_no_fallthrough_permits(self):
        """A later permit clause would bypass the one-prefix policies."""
        for node in ("hq", *PROVIDERS):
            with self.subTest(node=node):
                clauses = [s for s in lines(node) if s.startswith("route-map ")]
                if node == "hq":
                    expected = ["route-map FROM-ISP1 permit 10", "route-map FROM-ISP2 permit 10",
                                "route-map TO-OSPF permit 10", "route-map EXPORT-NONE deny 10"]
                else:
                    expected = ["route-map IMPORT-NONE deny 10", "route-map TO-HQ permit 10"]
                self.assertCountEqual(clauses, expected)

    def test_ospf_interfaces_and_passive_lans(self):
        for node, lan in OFFICES.items():
            with self.subTest(node=node):
                peers = OFFICES.keys() - {node}
                expected = {lan} | {f"wg-{peer}" for peer in peers}
                interfaces = {s.split()[1] for s in lines(node) if s.startswith("interface ")}
                self.assertEqual(interfaces, expected)
                self.assertIn(f"passive-interface {lan}", section(node, "router ospf"))
                for interface in interfaces:
                    self.assertIn("ip ospf area 0.0.0.0", section(node, f"interface {interface}"))

    def test_tunnel_costs_and_timers_on_both_ends(self):
        for node in OFFICES:
            for peer in OFFICES.keys() - {node}:
                with self.subTest(node=node, peer=peer):
                    link = section(node, f"interface wg-{peer}")
                    cost = 10 if "hq" in (node, peer) else 50
                    self.assertIn(f"ip ospf cost {cost}", link)
                    self.assertIn("ip ospf network point-to-point", link)
                    self.assertIn("ip ospf hello-interval 1", link)
                    self.assertIn("ip ospf dead-interval 4", link)

    def test_bgp_peer_pairs_and_preference(self):
        hq = section("hq", "router bgp 65000")
        for isp, (local, remote, asn, preference) in PROVIDERS.items():
            with self.subTest(isp=isp):
                provider = section(isp, f"router bgp {asn}")
                self.assertIn(f"neighbor {remote} remote-as {asn}", hq)
                self.assertIn(f"neighbor {local} remote-as 65000", provider)
                self.assertIn(f"neighbor {remote} timers 1 3", hq)
                self.assertIn(f"neighbor {local} timers 1 3", provider)
                policy = f"FROM-{isp.upper()}"
                self.assertIn(f"neighbor {remote} route-map {policy} in", hq)
                self.assertEqual(section("hq", f"route-map {policy} permit 10"), [
                    "match ip address prefix-list SERVICE",
                    f"set local-preference {preference}",
                ])

    def test_no_branch_routes_to_providers(self):
        hq = section("hq", "router bgp 65000")
        self.assertIn("route-map EXPORT-NONE deny 10", lines("hq"))
        for isp, (local, remote, asn, _) in PROVIDERS.items():
            with self.subTest(isp=isp):
                provider = section(isp, f"router bgp {asn}")
                self.assertIn(f"neighbor {remote} route-map EXPORT-NONE out", hq)
                self.assertIn(f"neighbor {local} route-map IMPORT-NONE in", provider)
                self.assertIn("route-map IMPORT-NONE deny 10", lines(isp))
                self.assertIn(f"network {SERVICE}", provider)
                self.assertIn(f"neighbor {local} route-map TO-HQ out", provider)
                self.assertEqual(section(isp, "route-map TO-HQ permit 10"),
                                 ["match ip address prefix-list SERVICE"])

    def test_only_service_enters_ospf(self):
        for node in ("hq", *PROVIDERS):
            prefixes = [s for s in lines(node) if s.startswith("ip prefix-list SERVICE ")]
            self.assertEqual(prefixes, [f"ip prefix-list SERVICE seq 10 permit {SERVICE}"])
        self.assertEqual(section("hq", "route-map TO-OSPF permit 10"),
                         ["match ip address prefix-list SERVICE"])
        for node in OFFICES:
            commands = section(node, "router ospf")
            external = [s for s in commands if s.startswith(("redistribute ", "default-information "))]
            expected = ["redistribute bgp metric-type 1 route-map TO-OSPF"] if node == "hq" else []
            self.assertEqual(external, expected)
