"""Offline checks for wiring, measurement and recovery logic."""
from ipaddress import ip_interface
from pathlib import Path
import re
import unittest
from unittest.mock import call, patch

from scripts import control, drills
from scripts.node.setup import LANS, TUNNELS

TOPOLOGY = (Path(__file__).resolve().parents[1] / "topology/enl.clab.yml").read_text()
LINKS = re.findall(r'endpoints: \["(.*?)", "(.*?)"\]', TOPOLOGY)


class Wiring(unittest.TestCase):
    def test_each_endpoint_used_once(self):
        endpoints = [entry for link in LINKS for entry in link]
        self.assertEqual(len(endpoints), 16)
        self.assertEqual(len(set(endpoints)), len(endpoints))
        self.assertTrue(all(not endpoint.endswith(":eth0") for endpoint in endpoints))
        self.assertEqual({name.split(":")[0] for name in endpoints}, set(control.NODES))

    def test_tag_matches_on_each_access_link(self):
        for router, client in [("west", "pcwest"), ("east", "pceast"), ("hq", "server")]:
            dev, tag = LANS[router]
            remote, other = LANS[client]
            self.assertEqual(tag, other)
            self.assertIn((f"{router}:{dev}", f"{client}:{remote}"), LINKS)

    def test_tunnel_endpoints_have_matching_subnets_and_udp_ports(self):
        for site, peers in TUNNELS.items():
            self.assertEqual(set(peers), set(control.SITES) - {site})
            self.assertEqual(len({t[-1] for t in peers.values()}), len(peers))
            for peer, (dev, a, b, ip, port) in peers.items():
                far, c, d, remote, udp = TUNNELS[peer][site]
                self.assertEqual((a, b, port), (d, c, udp))
                self.assertIn({f"{site}:{dev}", f"{peer}:{far}"}, [set(link) for link in LINKS])
                for local, other in [(a, b), (ip, remote)]:
                    subnet = ip_interface(local + "/30").network
                    self.assertEqual({local, other}, {str(h) for h in subnet.hosts()})


class Recovery(unittest.TestCase):
    def test_ping_loss_and_gap_measured_independently(self):
        log = """[1.10] 64 bytes from test
[1.30] 64 bytes from test
[2.15] 64 bytes from test
6 packets transmitted, 3 received, 50% packet loss"""
        self.assertEqual(drills.summarize_ping(log),
                         {"sent": 6, "received": 3, "lost": 3, "max_reply_gap_s": 0.85})

    def test_incomplete_measurement_fails(self):
        with self.assertRaises(RuntimeError):
            drills.summarize_ping("1 packets transmitted, 0 received")

    @patch("scripts.drills.inside")
    def test_nested_failures_restore_both_links(self, execute):
        with self.assertRaisesRegex(RuntimeError, "probe failed"):
            with drills.disconnected("isp1", "eth1"), drills.disconnected("isp2", "eth1"):
                raise RuntimeError("probe failed")
        self.assertEqual(execute.call_args_list, [
            call(node, "ip", "link", "set", "eth1", state)
            for node, state in [("isp1", "down"), ("isp2", "down"), ("isp2", "up"), ("isp1", "up")]
        ])

    @patch("scripts.control.docker")
    def test_refuse_deploy_on_name_collision(self, docker):
        docker.return_value = "existing-container"
        with self.assertRaisesRegex(RuntimeError, "already in use"):
            control.deploy()
        docker.assert_called_once()

    @patch("scripts.control.docker")
    def test_no_exec_outside_lab(self, docker):
        with self.assertRaises(ValueError):
            control.inside("unrelated", "ip", "route")
        docker.assert_not_called()
