# Address plan and traffic policy

The [Containerlab topology](../topology/enl.clab.yml) creates eight point-to-point veth pairs. The [node bootstrap](../scripts/node/setup.py) adds the addresses and tagged interfaces. In every namespace, `eth0` belongs to Docker management on `172.29.244.0/24`. The clients install a new default via DHCP and the server points to HQ.

## Tagged access links

| Site | Router | Endpoint | Prefix | Gateway |
| --- | --- | --- | --- | --- |
| West | west eth3, lan10 | pcwest eth1, lan10 | 10.10.10.0/24 | 10.10.10.1 |
| HQ | hq eth5, lan20 | server eth1, lan20 | 10.20.20.0/24 | 10.20.20.1 |
| East | east eth3, lan30 | pceast eth1, lan30 | 10.30.30.0/24 | 10.30.30.1 |

The VLAN ID matches the number in the logical interface name. The tagged interfaces use MTU 1400, below the tunnels' MTU of 1420. Each branch runs dnsmasq for DHCP, offering .100–.149 for one hour. The bundled lab client assumes a /24 and a single router and DNS server. It renews through [a lease hook](../scripts/node/lease.sh). The HQ server at `10.20.20.10` answers DNS for `portal.enl.test` locally and has no upstream resolver.

## Routed links

Each row lists the addresses in the same order as the endpoints. All transit networks use /30.

| Endpoints | Transport IPs | WireGuard IPs | UDP port | OSPF cost |
| --- | --- | --- | --- | --- |
| hq eth3 ↔ west eth1 | 172.20.0.1 ↔ .2 | 10.255.0.1 ↔ .2 | 51820 | 10 |
| hq eth4 ↔ east eth1 | 172.20.0.5 ↔ .6 | 10.255.0.5 ↔ .6 | 51821 | 10 |
| west eth2 ↔ east eth2 | 172.20.0.9 ↔ .10 | 10.255.0.9 ↔ .10 | 51822 | 50 |
| hq eth1 ↔ isp1 eth1 | 192.0.2.1 ↔ .2 | — | — | eBGP AS 65001 |
| hq eth2 ↔ isp2 eth1 | 192.0.2.5 ↔ .6 | — | — | eBGP AS 65002 |

Each site creates a fresh WireGuard key pair on startup. Only public keys cross the controller. After configuration, the bootstrap removes the temporary private key file. The two tunnels at a site share its key pair and use different UDP ports. One peer per interface allows `0.0.0.0/0` to carry OSPF multicast and transit traffic, including traffic rerouted from a third site. Linux chooses the tunnel using the routes installed by FRR. The lab uses `wg set` without automatic route installation.

This design trusts each router to forward packets with legitimate source addresses. Reverse-path filtering is disabled inside the namespaces to allow asymmetric convergence. Before adapting the design to less trusted networks, review peer source validation, control-plane access and key management.

## Policy matrix

| Source | Destination | Result | Where to verify |
| --- | --- | --- | --- |
| Branch PCs | HQ server, DNS TCP/UDP 53 | Allow | `dig portal.enl.test` |
| Branch PCs | HQ server, HTTP TCP 8080 and ICMP echo | Allow | Response preserves the client IP |
| Branch PCs | HQ server, admin TCP 9090 | Reject with TCP reset | HQ counter `admin_denied` |
| HQ router | HQ server, TCP 9090 | Allow | The listener must respond before testing denial |
| Branch PCs | Other branch LAN | Drop | Branch forward policy permits only the HQ host and test VIP as destinations |
| Branch PCs | 198.51.100.42, TCP 8080 | Allow with SNAT | Provider response echoes .1 or .5 |
| Provider | Unsolicited forwarded traffic to offices | Drop | Default forward policy at HQ |

The [branch](../firewall/branch.nft) and [HQ](../firewall/hq.nft) rules govern forwarding. They are intentionally scoped to the lab and do not implement a complete host input policy. The monitoring HTTP listeners bind to management addresses. Data-plane listeners bind to the server's VLAN address and the providers' loopbacks.

## Fault boundaries

A failure of HQ itself would also stop the HQ application path and external routing. A failure of a branch's **direct link** to HQ leaves a working transit router at the other branch. The [drill](../scripts/drills.py) tests the latter case. Local preference at HQ chooses the preferred provider, while OSPF cost chooses an internal path. A provider change can leave both branch next hops intact.
