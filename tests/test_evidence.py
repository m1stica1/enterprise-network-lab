"""Check that the published measurements agree with the drill's claims."""
import csv
from datetime import datetime
import json
from pathlib import Path
import unittest
from xml.etree import ElementTree

from monitoring.timeline import chart

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "evidence"


class RecordedRuns(unittest.TestCase):
    def test_controller_reports_and_prometheus_agree(self):
        for report, samples in (("drill.json", "timeline.csv"), ("rebuild.json", "rebuild.csv")):
            with self.subTest(report=report):
                run = json.loads((DATA / report).read_text(encoding="utf-8"))
                with (DATA / samples).open(encoding="utf-8") as stream:
                    rows = list(csv.DictReader(stream))
                start = datetime.fromisoformat(run["started_utc"])
                self.assertEqual(len(rows), 41)
                for i, row in enumerate(rows):
                    stamp = datetime.fromisoformat(row["utc"])
                    self.assertEqual((stamp - start).total_seconds(), i * 2)
                    self.assertEqual(int(row["elapsed_s"]), i * 2)
                self.assertEqual(run["final_checks"], "passed")
                for protocol in ("ospf", "bgp"):
                    segment = run[protocol]
                    self.assertEqual(segment["before"], segment["after"])
                    self.assertNotEqual(segment["before"]["gateway"], segment["during"]["gateway"])
                ping = run["ospf"]["ping"]
                self.assertEqual(ping["received"] + ping["lost"], ping["sent"])
                self.assertIn("1", {r["ospf_full"] for r in rows})
                self.assertEqual({r["active_isp"] for r in rows}, {"0", "1", "2"})
                for row in rows:
                    if row["active_isp"] == "0":
                        self.assertEqual((row["west_http"], row["east_http"]), ("1", "1"))
                self.assertEqual(rows[-1]["active_isp"], "1")
                self.assertEqual(rows[-1]["ospf_full"], "2")
                self.assertEqual(rows[-1]["firing_alerts"], "none")

    def test_figure_matches_recorded_csv(self):
        with (DATA / "timeline.csv").open(encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        for row in rows:
            for field in ("west_http", "east_http", "active_isp", "ospf_full", "elapsed_s"):
                row[field] = int(row[field]) if row[field] else None
        self.assertEqual(chart(rows), (DATA / "timeline.svg").read_text(encoding="utf-8"))

    def test_diagrams_are_well_formed(self):
        for path in (ROOT / "diagrams/topology.svg", DATA / "timeline.svg"):
            svg = ElementTree.parse(path).getroot()
            self.assertEqual(svg.tag, "{http://www.w3.org/2000/svg}svg")
            self.assertIsNotNone(svg.find("{http://www.w3.org/2000/svg}desc"))
