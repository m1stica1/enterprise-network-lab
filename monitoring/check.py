"""Verify the baseline through the Grafana viewer's provisioned data source."""

import json
import math
import time
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen


GRAFANA = "http://127.0.0.1:13000/api"
SOURCE = "enl-prometheus"
PROM = f"{GRAFANA}/datasources/proxy/uid/{SOURCE}/api/v1"
SPEC = Path(__file__).parent / "grafana/dashboards/wan.json"


def get(url):
    with urlopen(url, timeout=3) as response:
        return json.load(response)


def check():
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    dashboard = get(f"{GRAFANA}/dashboards/uid/{spec['uid']}")["dashboard"]
    panels = {p["id"]: p for p in dashboard["panels"]}
    rules = [r for g in get(PROM + "/rules")["data"]["groups"]
             if g["name"] == "enterprise-network" for r in g["rules"]]
    if len(rules) != 6 or any(r["health"] != "ok" for r in rules):
        raise ValueError("Expected six successfully evaluated Prometheus alerts")

    baseline = {1: [1], 2: [1], 3: [1], 4: [2], 5: [3], 6: [1, 1], 7: [1], 8: [2]}
    for expected in spec["panels"]:
        panel = panels[expected["id"]]
        expr = panel["targets"][0]["expr"]
        if panel["datasource"]["uid"] != SOURCE or expr != expected["targets"][0]["expr"]:
            raise ValueError(f"{panel['title']} differs from its provisioning file")
        series = get(PROM + "/query?" + urlencode({"query": expr}))["data"]["result"]
        values = [float(s["value"][1]) for s in series]
        if panel["id"] in baseline:
            if values != baseline[panel["id"]]:
                raise ValueError(f"{panel['title']} returned {values}, expected {baseline[panel['id']]}")
        else:
            interfaces = {s["metric"]["interface"] for s in series}
            if (interfaces != {"wg-west", "wg-east"} or len(values) != 2 or
                    any(not math.isfinite(v) or v < 0 for v in values)):
                raise ValueError(f"{panel['title']} needs rates for both HQ tunnels")
    print(f"PASS: {len(spec['panels'])} dashboard queries and {len(rules)} alert rules")
    print("West and east HTTP up, ISP 1 selected, two Full OSPF neighbors, three exporters up")


if __name__ == "__main__":
    deadline = time.monotonic() + 120
    while True:
        try:
            check()
            break
        except (OSError, HTTPException, ValueError, KeyError) as error:
            if time.monotonic() >= deadline:
                raise SystemExit(f"Monitoring baseline failed: {error}") from error
            time.sleep(2)
