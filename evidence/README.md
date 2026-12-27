# Local acceptance run

On 27 December 2026 the lab ran on Rancher Desktop with a WSL2 Linux kernel
6.18.58.1, Docker Engine 29.9.2, Python 3.12.16 on the controller, Containerlab
0.68.0 and FRRouting 8.4.4. The run started at 14:37:14 UTC. The addresses
and workloads belong to the lab.

- [drill.json](drill.json) is the controller's recorded output.
- [timeline.csv](timeline.csv) contains 41 points from Prometheus at two-second intervals.
- [timeline.svg](timeline.svg) displays those same samples.
- [Ansible results](../ansible/README.md#local-acceptance) cover all five routers and a deliberate reference mismatch.

## Interpretation

1. **Baseline.** Both clients obtained addresses in the configured pools, resolved the portal and reached it on port 8080. HQ reached port 9090. Each client received a reset on that port and incremented the HQ deny counter once. Both provider responses before the fault identified ISP 1 and source `192.0.2.1`.
2. **Underlay loss.** The controller started 60 timestamped pings from West to the server at a requested interval of 0.2 s, then disabled HQ eth3. West changed next hop from `10.255.0.1` to `10.255.0.10`. HQ used `10.255.0.6` for the return path. Of 60 requests, 43 received replies. The largest elapsed interval between two consecutive replies was 3.696 seconds. The controller verified both directions and a new HTTP response after 4.453 seconds.
3. **Primary provider loss.** With ISP 1 eth1 down, routing at HQ changed to `192.0.2.6`. Both PCs reached the second instance of the service and saw the expected translation to `192.0.2.5`. The elapsed time to verify the alternate BGP path and both HTTP responses was 3.672 seconds.
4. **Total provider loss.** With both handoffs down, the external /32 disappeared at HQ, West and East. Both PCs still received the internal HTTP response. ISP 2 recovered first, followed by ISP 1. The controller checked all baseline conditions again.
5. **Monitoring.** The three firing alerts were `OSPFRedundancyLost`, `BackupISPActive` and `NoISPRoute`. One West HTTP sample failed. The four-second alert hold prevented a sustained branch outage alert. The east probe succeeded at all 41 sampled points. No alerts were firing at the last sample.

The elapsed controller times start after the link command returns. They include Docker exec, polling and application checks. The ping gap includes the regular probe interval. The tests use fresh TCP connections. These observations describe one run on a shared machine and do not establish an SLA.

## Repeatability

The second run started at 14:41:47 UTC after destroying and recreating the topology and monitoring stack. It used new leases and keys. The [second report](rebuild.json) and [second set of samples](rebuild.csv) show the same detour, provider selection, withdrawal and recovery.

| Measurement | First run | Clean rebuild |
| --- | ---: | ---: |
| Lost ICMP probes out of 60 | 17 | 19 |
| Longest reply gap | 3.696 s | 4.085 s |
| Time to verify both OSPF paths and HTTP | 4.453 s | 4.204 s |
| Time to verify ISP 2 and SNAT from both branches | 3.672 s | 1.250 s |
| Final checks | Pass | Pass |

## Reproduce

With the [lab and monitoring running](../README.md#observe-the-failure), run
`python3 lab.py drill --report .run/drill.json`. Wait until at least 80 seconds
after the report's start timestamp. Then run the command below while the same
Prometheus data is retained. Extend the window for a slower machine.

```sh
python3 monitoring/timeline.py --report .run/drill.json --output .run --seconds 80
```

The exporter queries the Prometheus API at two-second steps. A blank numeric
cell or a grey strip means no observed value. `active_isp=0` means a scrape
succeeded and HQ reported no route for the external service. `firing_alerts`
contains the alert name and node. An alert can remain visible for a sample
after the underlying metric recovers because scrapes and rule evaluations
run on separate schedules.
