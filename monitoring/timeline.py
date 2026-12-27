"""Export an evenly spaced view of a drill from the lab's local Prometheus."""

import argparse
import csv
import json
import math
import time
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.sax.saxutils import escape


STEP = 2
URL = "http://127.0.0.1:19090/api/v1/query_range"
QUERY = (
    '{job=~"enl-.*",__name__=~"enl_http_up|enl_active_isp|enl_ospf_neighbors|up"}'
    ' or ALERTS{job=~"enl-.*",alertstate="firing"}'
)


def fetch(start, seconds):
    params = urlencode(dict(query=QUERY, start=start, end=start + seconds, step=STEP))
    with urlopen(f"{URL}?{params}", timeout=10) as response:
        series = json.load(response)["data"]["result"]
    if not series:
        raise SystemExit("No lab data for this interval. Check the report time and Prometheus retention.")

    rows = {}
    for offset in range(0, seconds + 1, STEP):
        stamp = start + offset
        rows[stamp] = dict(elapsed_s=offset, utc=datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                           west_http=None, east_http=None, active_isp=None, ospf_full=None,
                           firing_alerts=None)

    for item in series:
        labels = item["metric"]
        metric = labels["__name__"]
        for stamp, raw in item["values"]:
            value = float(raw)
            if not math.isfinite(value):
                continue
            row = rows[stamp]
            if metric == "enl_http_up":
                row[labels["site"] + "_http"] = int(value)
            elif metric == "enl_active_isp":
                row["active_isp"] = int(value)
            elif metric == "enl_ospf_neighbors":
                row["ospf_full"] = int(value)
            elif metric == "ALERTS" and value == 1:
                alert = labels["alertname"] + "@" + labels["node"]
                prior = row["firing_alerts"]
                row["firing_alerts"] = alert if prior in (None, "none") else prior + "|" + alert
            elif metric == "up" and row["firing_alerts"] is None:
                # ALERTS is sparse. Only mark "none" during observed scrapes.
                row["firing_alerts"] = "none"
    return list(rows.values())


def chart(rows):
    """Draw sample-centered strips. A single failed probe occupies one cell."""
    green, amber, red, purple, missing, idle = (
        "#6ee1c6", "#ffc587", "#ff8e8f", "#c5acff", "#91a4ba", "#21384d"
    )
    unknown = ("?", missing)
    http = {1: ("Up", green), 0: ("Down", red)}
    fields = [
        ("West → HQ HTTP", "west_http", http),
        ("East → HQ HTTP", "east_http", http),
        ("HQ OSPF neighbors", "ospf_full", {2: ("2", green), 1: ("1", amber), 0: ("0", red)}),
        ("HQ egress", "active_isp", {1: ("ISP 1", green), 2: ("ISP 2", amber), 0: ("None", red)}),
    ]
    alerts = [r["firing_alerts"].split("|") if r["firing_alerts"] else [] for r in rows]
    names = list(dict.fromkeys(name for group in alerts for name in group if name != "none"))
    height = 326 + 38 * max(len(names), 1)
    cell = 800 / len(rows)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="{height}" '
        f'viewBox="0 0 1100 {height}" role="img" aria-labelledby="title desc">',
        '<title id="title">Prometheus drill timeline</title>',
        '<desc id="desc">Branch HTTP probes, HQ routing and firing alerts. '
        'Each sample is centered on its query time. A question mark means no data.</desc>',
        '<rect width="100%" height="100%" rx="16" fill="#0c1c2e"/>',
        '<g font-family="Arial, Helvetica, sans-serif" fill="#eaf3fb">',
    ]

    def text(x, y, label, size=17, anchor="start", color="#eaf3fb", weight=400):
        svg.append(f'<text x="{x:.2f}" y="{y}" text-anchor="{anchor}" fill="{color}" '
                   f'font-size="{size}" font-weight="{weight}">{escape(label)}</text>')

    def strip(y, title, states):
        text(26, y + 20, title)
        i = 0
        for (label, color), group in groupby(states):
            end = i + sum(1 for _ in group)
            x, width = 270 + cell * i, cell * (end - i)
            start_s, end_s = rows[i]["elapsed_s"], rows[end - 1]["elapsed_s"]
            seconds = f"{start_s}s" if i + 1 == end else f"{start_s}–{end_s}s"
            note = f'{title}, {seconds}, {label or "inactive"}'
            svg.append(f'<rect x="{x:.2f}" y="{y}" width="{width:.2f}" height="28" '
                       f'fill="{color}" stroke="#0c1c2e" rx="4"><title>{escape(note)}</title></rect>')
            if label and width >= 15:
                short = {"Down": "×", "Firing": "!", "None": "0", "Up": "✓"}
                mark = label if width >= len(label) * 9 + 12 else short.get(label, label[-1])
                text(x + width / 2, y + 20, mark, 16, "middle", "#0c1c2e", 700)
            i = end

    text(26, 40, "Prometheus drill timeline", 26, weight=700)
    start = datetime.fromisoformat(rows[0]["utc"])
    text(1070, 40, f"{start:%Y-%m-%d %H:%M:%S} UTC  ·  {STEP} s step", 18, "end", "#c0d3e2")
    for x, color, label in [(26, green, "Baseline"), (198, amber, "Backup / degraded"),
                            (460, red, "Down / no route"), (696, purple, "Alert firing"),
                            (900, missing, "No data")]:
        svg.append(f'<rect x="{x}" y="64" width="15" height="15" rx="3" fill="{color}"/>')
        text(x + 24, 78, label)

    text(26, 117, "Elapsed", color="#acc5da")
    steps = len(rows) - 1
    for tick in range(min(steps, 8) + 1):
        index = round(tick * steps / min(steps, 8))
        x = 270 + cell * (index + 0.5)
        text(x, 117, f'{rows[index]["elapsed_s"]}s', 16, "middle", "#acc5da")
        svg.append(f'<path d="M{x:.2f} 124V{height - 24}" stroke="#2b435a"/>')
    for i, (title, key, palette) in enumerate(fields):
        strip(132 + 38 * i, title, (palette.get(row[key], unknown) for row in rows))

    text(26, 309, "FIRING ALERTS", 15, color="#c5acff", weight=700)
    for i, name in enumerate(names or ["No firing alerts"]):
        states = (unknown if not group else ("Firing", purple) if name in group else ("", idle)
                  for group in alerts)
        strip(326 + 38 * i, name, states)
    return "\n".join(svg + ["</g>", "</svg>", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=Path("evidence/drill.json"))
    parser.add_argument("--output", type=Path, default=Path("evidence"))
    parser.add_argument("--seconds", type=int, default=80)
    args = parser.parse_args()
    if args.seconds <= 0 or args.seconds % STEP:
        parser.error("--seconds must be a positive multiple of 2")
    report = json.loads(args.report.read_text(encoding="utf-8"))
    start = datetime.fromisoformat(report["started_utc"]).timestamp()
    remaining = start + args.seconds - time.time()
    if remaining > 120:
        parser.error("Collection window extends more than two minutes into the future")
    if remaining > 0:
        print(f"Waiting {remaining:.0f}s for the requested monitoring window to finish")
        time.sleep(remaining)
    rows = fetch(start, args.seconds)
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "timeline.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (args.output / "timeline.svg").write_text(chart(rows), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
