# Reading the routing table

The five files here are integrated FRRouting configurations. Linux owns the
addresses, VLANs and WireGuard keys. FRR learns paths across those interfaces.
Run the commands below inside the indicated router.

## Which route should win?

| Lookup | Healthy path | Single fault | Replacement |
|---|---|---|---|
| West to HQ LAN | `wg-hq` via 10.255.0.1 | West loses its HQ link | `wg-east` via 10.255.0.10 |
| HQ to West LAN | `wg-west` via 10.255.0.2 | West loses its HQ link | `wg-east` via 10.255.0.6 |
| HQ to 198.51.100.42 | AS 65001 via 192.0.2.2 | ISP1 drops its advertisement | AS 65002 via 192.0.2.6 |

Both HQ tunnels have OSPF cost 10. The link between branches costs 50.
With all three adjacencies up, even West-to-East traffic prefers the two
HQ links (20) to the direct tunnel (50). If West loses HQ, it can still
reach HQ via East (50 + 10). These sums describe tunnel costs only.
Destination LAN cost is added in the route table. The LANs are passive,
so clients receive no OSPF hellos.

On West, compare the neighbor state, the OSPF decision and the kernel lookup.

```sh
vtysh -c 'show ip ospf neighbor'
vtysh -c 'show ip route 10.20.20.0/24'
ip route get 10.20.20.1
```

## What crosses the AS boundary?

Each provider originates the same test address from a local loopback.
HQ accepts only this /32 and sets local preference 200 for ISP1 and 100
for ISP2. It denies every outbound BGP advertisement. Each provider also
rejects inbound routes. HQ redistributes the selected service prefix to
OSPF as an external type 1 route. A switch between providers can leave
the branch next hop unchanged. Inspect the selected BGP path at HQ to
distinguish a provider change from a branch change.

```sh
vtysh -c 'show bgp ipv4 unicast 198.51.100.42/32'
vtysh -c 'show bgp ipv4 unicast neighbors 192.0.2.2 advertised-routes'
vtysh -c 'show ip ospf database external'
ip route get 198.51.100.42
```

If both advertisements disappear, the test prefix should disappear from
OSPF. The internal LAN routes should survive. Check the exact /32 in FRR.
The lab removes the default route through Docker management during setup.

The OSPF hello/dead intervals are 1/4 seconds and the BGP keepalive/hold
intervals are 1/3 seconds. A local interface-down notification may arrive
before a timer expires. Recovery time also includes forwarding updates
and application retries. Existing translated connections can break when
the egress address changes.
