# Troubleshooting the network lab

Use the commands from the Docker controller. Inspect the network before restarting anything. During `lab.py drill`, link and route changes are expected. Wait for the final checks before treating them as persistent faults.

## Establish scope

```sh
docker ps --filter label=containerlab=enl
python3 lab.py status
docker exec clab-enl-pcwest curl --max-time 2 http://portal.enl.test:8080/
docker exec clab-enl-pceast curl --max-time 2 http://portal.enl.test:8080/
```

Expect eight containers, two Full neighbors per office router and two valid paths for the service /32 at HQ. Successful portal responses contain the original client address. If both clients lose the portal together, start with HQ and the server. If only one fails, start in that branch.

## One branch cannot open the portal

| Inspect | Expected | Next step if it differs |
| --- | --- | --- |
| `docker exec clab-enl-pcwest cat /run/lease` | 10.10.10.100–149, gateway .1 and DNS 10.20.20.10 | Compare `ip -d link show lan10` on West and its client. Check `/run/leases` on West. |
| `docker exec clab-enl-pcwest dig +short portal.enl.test` | 10.20.20.10 | Try HTTP directly by IP. If it works, check the DNS server and the client's `/etc/resolv.conf`. |
| `docker exec clab-enl-west ip route get 10.20.20.10` | wg-hq normally, wg-east during the detour | Compare OSPF neighbors and WireGuard handshakes at both ends. |
| `docker exec clab-enl-hq ip route get 10.10.10.1` | wg-west normally, wg-east during the detour | Verify the reverse route before changing firewall rules. |
| `docker exec clab-enl-server ss -lntup` | DNS on 53, HTTP on 8080 and 9090 | Check `/var/log/enl.log` in the server container. |

For a closer look at transport, run these during an active test.

```sh
docker exec clab-enl-west wg show wg-hq latest-handshakes
docker exec clab-enl-west vtysh -c 'show ip ospf interface wg-hq'
docker exec clab-enl-west timeout 8 tcpdump -ni eth1 -c 4 udp port 51820
docker exec clab-enl-west timeout 8 tcpdump -ni wg-hq -c 3 proto 89
```

The transport capture should show WireGuard UDP. The tunnel capture should show OSPF hellos. A WireGuard interface can remain up while its transport fails. Compare the peer timestamps, receive counters and OSPF state.

## An admin request is rejected

Run `docker exec clab-enl-hq nft list counter inet office admin_denied`, make one request from a PC to `http://10.20.20.10:9090/`, then read the counter again. A new counter hit and a successful HQ request to the same URL demonstrate the intended policy. A refused connection without a counter increment can indicate a stopped listener or another fault.

## The portal works but the provider test fails

```sh
docker exec clab-enl-hq vtysh -c 'show bgp summary'
docker exec clab-enl-hq vtysh -c 'show bgp ipv4 unicast 198.51.100.42/32'
docker exec clab-enl-west ip route show 198.51.100.42/32
docker exec clab-enl-hq nft list chain inet office postrouting
docker exec clab-enl-pcwest curl --max-time 2 http://198.51.100.42:8080/
```

With two valid routes, local preference 200 wins. The response should show ISP 1 and `192.0.2.1`. On the backup path the corresponding pair is ISP 2 and `192.0.2.5`. If HQ has a route but the branch does not, examine OSPF external advertisements and `TO-OSPF`. If the service /32 disappears at all three routers, check the two eBGP sessions before investigating the LANs.

## Monitoring shows missing data

Look at [Prometheus targets](http://127.0.0.1:19090/targets). If a target is down, test management reachability and inspect the node's `/var/log/enl.log`. If the target is up with `enl_http_up=0`, the exporter answered but the application probe failed. See the [alert rules](../monitoring/prometheus/rules.yml) for timing.

## Restore a known state

The fault runner raises each disabled link in a `finally` block. An abrupt controller shutdown can interrupt cleanup. After confirming the runner has stopped, restore only the links it touched.

```sh
docker exec clab-enl-hq ip link set eth3 up
docker exec clab-enl-isp1 ip link set eth1 up
docker exec clab-enl-isp2 ip link set eth1 up
python3 lab.py check
```

If bootstrap failed, check Docker privileges, kernel module support and address overlap. Stop the optional monitoring stack, run `python3 lab.py down`, then repeat `up`. This replaces the lab nodes, their leases and their keys. Avoid re-running the bootstrap against partially configured nodes.
