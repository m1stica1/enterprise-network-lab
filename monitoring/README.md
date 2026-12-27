# Observe the WAN

Start the [network lab](../README.md) first. Use the same Docker engine for
Containerlab and Compose, then run these commands from the repository root.

```sh
docker compose -f monitoring/compose.yaml up -d
python3 monitoring/check.py
```

Open [Grafana](http://127.0.0.1:13000/d/enl-wan) or check the
[Prometheus targets](http://127.0.0.1:19090/targets) and
[alert states](http://127.0.0.1:19090/alerts). The dashboard provides anonymous
viewer access. Both UI ports bind to IPv4 loopback on the Docker host. Only
Prometheus joins the lab management network. Neither service mounts the Docker
socket.

Run the check before injecting faults. It retries for up to 120 seconds while
Grafana loads the dashboard and Prometheus collects the first samples. It
queries the provisioned data source through Grafana, checks the six rules
and verifies the expected healthy values across all ten panels.

## Reading the dashboard

| Signal | Baseline | During a fault |
| --- | --- | --- |
| Branch HTTP | Both clients reach the HQ application | A red interval marks a failed probe. A gap can mean a missing sample. |
| BGP path | ISP 1 reaches `198.51.100.42/32` | ISP 2 means the backup route won. Check the destination separately to verify packet delivery. |
| OSPF neighbors | HQ has two Full adjacencies | One adjacency can still serve both branches over the inter-branch tunnel. |
| Exporters | Three reachable targets | Check the management network first if a target disappears. |
| WireGuard | RX and TX rates per HQ tunnel | Look for traffic moving onto the surviving tunnel. Rates average the last 20 seconds and include routing packets. |

Prometheus polls HQ and both branch clients on management port `19100` every
two seconds. The clients perform the HTTP checks over the routed lab network.
Brief outages can fall between scrapes. Use the drill's packet measurements
for convergence timing.

## Alerts and tests

The rules distinguish a failed branch request, an exporter missing its probe
metric and an unreachable exporter. They also report a switch to ISP 2,
loss of both routes and reduced OSPF redundancy. Prometheus evaluates them
every two seconds. A condition must persist for the duration in
[rules.yml](prometheus/rules.yml) before it fires. Alerts stay local to
Prometheus.

Run these checks in a POSIX shell without deploying the lab. The fixtures
simulate failures and recovery independently of the live drill.

```sh
image=$(docker compose -f monitoring/compose.yaml config --images | grep '^prom/prometheus:')
docker run --rm --entrypoint /bin/promtool \
  -v "$PWD/monitoring/prometheus:/inputs:ro" -w /inputs "$image" check config prometheus.yml
docker run --rm --entrypoint /bin/promtool \
  -v "$PWD/monitoring/prometheus:/inputs:ro" -w /inputs "$image" test rules rules.test.yml
```

## Cleanup

Stop monitoring **before** destroying the topology so Docker can release
`enl-mgmt`. The command below removes the monitoring project's samples.
Omit `-v` to retain the volume. Prometheus keeps six hours of history.

```sh
docker compose -f monitoring/compose.yaml down -v
```
