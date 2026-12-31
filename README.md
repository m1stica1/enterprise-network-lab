# Enterprise Network Lab

[![GitHub Actions on main](https://github.com/m1stica1/enterprise-network-lab/actions/workflows/lab.yml/badge.svg?branch=main)](https://github.com/m1stica1/enterprise-network-lab/actions/workflows/lab.yml)

What happens to an office when its primary link goes down? Eight nodes in Containerlab run FRRouting, forward Linux traffic and make HTTP requests to measure the interruption, follow the new route and verify recovery.

[Architecture](#architecture) · [Quick start](#quick-start) · [Verified results](#verified-results) · [Scope](#scope-and-limitations) · [Troubleshooting](docs/runbook.md) · [Разбор на русском](docs/interview.ru.md)

## Architecture

![HQ, West and East connected by three WireGuard tunnels, with two upstream providers at HQ](diagrams/topology.svg)

### Design decisions

- **Keep the data path observable.** Each office has a tagged access link. DHCP gives both PCs their gateway and DNS server. The lab removes the default route through Docker's management network. Tests call the HQ portal by DNS name and verify the source address seen at the destination.
- **Detect failure above the physical link.** Three point-to-point WireGuard tunnels carry OSPF area 0. Dropping the underlying link leaves the tunnel interface up. OSPF detects missed hellos and installs the detour. The [routing guide](routers/README.md) explains the costs and timers.
- **Constrain the external route.** Both provider containers originate the same documentation prefix, `198.51.100.42/32`. HQ imports only that prefix, exports nothing and redistributes the selected route into OSPF. This models two providers without an Internet dependency during the drill.
- **Prove the access policy.** HQ can reach the admin listener. Each client must reach the portal, fail to reach the admin listener and increment a dedicated [nftables counter](firewall/hq.nft). The provider reports the SNAT address on each fresh connection.
- **Separate configuration from live state.** The [Ansible audit](ansible/README.md) checks startup files and daemons. The [Python checks](scripts/checks.py) exercise leases, handshakes, routing and packet delivery. The [fault runner](scripts/drills.py) restores links on exceptions and repeats the checks.

## Quick start

<a name="run-the-lab"></a>

Use **Python 3.10+** and a local **rootful Docker Engine** running Linux containers. The engine's kernel needs WireGuard, 802.1Q, veth and nftables. The Python controller uses only the standard library. The first run downloads Containerlab and builds a Debian image. Reserve Docker network `172.29.244.0/24` and the names `enl-mgmt` and `clab-enl-*`.

> **Use a disposable lab machine.** Containerlab requires a privileged container, host PID/network namespaces and the Docker socket. Review the [launcher](scripts/control.py) and [topology](topology/enl.clab.yml) before running them. Keep these privileges off shared production hosts.

```sh
git clone https://github.com/m1stica1/enterprise-network-lab.git
cd enterprise-network-lab
python3 lab.py up
python3 lab.py status
python3 lab.py check
python3 lab.py drill --report .run/drill.json
python3 lab.py down
```

On Windows use `python` or `py -3` with the same arguments and a Linux Docker backend. The [recorded run](evidence/README.md) used Rancher Desktop on WSL2. For a live dashboard, pause after `python3 lab.py check` and use the sequence below in place of the last two commands.

### Observe the failure

```sh
docker compose -f monitoring/compose.yaml up -d
python3 monitoring/check.py
python3 lab.py drill --report .run/drill.json
python3 monitoring/timeline.py --report .run/drill.json --output .run --seconds 80
docker compose -f monitoring/compose.yaml down
python3 lab.py down
```

Open [Grafana](http://127.0.0.1:13000/d/enl-wan) during the drill. [Prometheus](http://127.0.0.1:19090/alerts) evaluates six local alerts. Both UIs bind to loopback. Adding `-v` to the Compose teardown command removes this monitoring project's samples, so export any evidence you want to keep first. [Dashboard and rule tests](monitoring/README.md)

### Validation

```sh
python3 -m unittest discover -s tests -v
# Optional, with the lab running and ansible-core installed on a Linux controller
ansible-playbook -i ansible/inventory.yml ansible/audit.yml
```

## Verified results

### Local verification on 2026-12-30

All **17 Python tests** passed on Windows with Python 3.12.16. They covered routing policy, link recovery logic and consistency between the recorded reports and monitoring data. This run used the saved evidence and did not deploy Containerlab.

### GitHub Actions

<!-- ci:results:start -->

[Run #2](https://github.com/m1stica1/enterprise-network-lab/actions/runs/52821333375) **passed** on 2026-12-30 UTC at commit [`ebb8fdc`](https://github.com/m1stica1/enterprise-network-lab/commit/ebb8fdc842df914e63dc3e1e41af8fce50d6ff88). [Workflow](.github/workflows/lab.yml)

| Job | Observed result |
| --- | --- |
| [Policy and alert checks](https://github.com/m1stica1/enterprise-network-lab/actions/runs/52821333375/job/163507564144) | **17 Python tests** passed. Compose and Prometheus configuration checks passed, including tests for six alert rules. |
| [Live failover drill](https://github.com/m1stica1/enterprise-network-lab/actions/runs/52821333375/job/163643225259) | West rerouted through East. **18 of 60 probes** were lost. The longest gap between replies was **3.952 s**. |

The drill confirmed the OSPF detour after **3.834 s** and the switch to ISP 2 after **0.727 s** in separate fault scenarios. With both providers down, the external route disappeared and both branches still reached the HQ portal. The runner verified all ten dashboard queries and six alert rules before and after the drill. Final checks and cleanup passed.

<!-- ci:results:end -->

The workflow uploads `failover-report`. For comparison, in [run #1](https://github.com/m1stica1/enterprise-network-lab/actions/runs/52125434706), the same detour lost 16 of 60 probes with a longest reply gap of 3.536 s. That run also restored the original routes.

Pull requests run only the policy job. Pushes and manual runs on `main` also run the privileged Containerlab drill.

### What happened during the drill

The table and timeline below come from a **separate local run**. Routing timers, host load and probe timing can affect the measured gap.

| Fault injected | Observed forwarding behavior | Evidence |
| --- | --- | --- |
| West lost its direct link to HQ | West rerouted through East. The longest gap between ping replies was **3.696 s**. | [17 of 60 probes lost](evidence/drill.json), both next hops recorded |
| ISP 1 went offline | HQ selected ISP 2. Both clients opened fresh HTTP connections. The provider saw the new source address `192.0.2.5`. | [BGP, next hop and SNAT](evidence/drill.json) |
| Both providers went offline | The service /32 disappeared from all three office routers. Both branches could still reach the internal HTTP server. | [Alert timeline](evidence/timeline.csv) |
| Links were restored | The lower-cost tunnels and ISP 1 became preferred again. The full baseline passed. | [Test method and limits](evidence/README.md) |

![Prometheus samples from the same run showing HTTP reachability, OSPF neighbors, active provider and alerts](evidence/timeline.svg)

The chart uses two-second samples. The ping stream uses a 200 ms interval. West briefly lost access during OSPF convergence and recovered while the direct link was still down. The later loss of both providers withdrew the external route while the internal service stayed reachable.

A [second run after a full rebuild](evidence/rebuild.json) reproduced the route changes. It lost 19 of 60 probes with a longest reply gap of 4.085 s. Both runs passed the final checks.

## Scope and limitations

<a name="scope"></a>

This learning project models IPv4 forwarding in isolated namespaces. HQ combines the edge, firewall and core roles and remains a single point of failure. Each provider serves its own instance of a test endpoint. Existing NAT sessions may break during failover. Each VLAN uses its own link, so this topology does not model a shared switching fabric. [Address plan and policy matrix](docs/design.md)
