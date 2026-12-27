"""Entry point for the Enterprise Network Lab."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from scripts.checks import check
from scripts.control import containerlab, deploy, inside
from scripts.drills import drill


def status():
    for node in ("hq", "west", "east"):
        print(node.upper(), inside(node, "vtysh", "-c", "show ip ospf neighbor"), sep="\n")
    print(inside("hq", "vtysh", "-c", "show bgp ipv4 unicast 198.51.100.42/32"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", "check", "status", "drill", "down"))
    parser.add_argument("--report", type=Path, help="write JSON for check or drill")
    args = parser.parse_args()
    if args.report and args.action not in ("check", "drill"):
        parser.error("--report requires check or drill")
    if args.action == "up":
        deploy()
    elif args.action == "down":
        containerlab("destroy")
    elif args.action == "status":
        status()
    else:
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        result = check() if args.action == "check" else drill()
        data = json.dumps({"started_utc": started, **result}, indent=2)
        print(data)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(data + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Lab failed: {error}")
