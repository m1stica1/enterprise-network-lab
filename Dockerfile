FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    frr iproute2 iputils-ping wireguard-tools nftables dnsmasq-base busybox \
    curl procps python3 bind9-dnsutils tcpdump \
    && rm -rf /var/lib/apt/lists/*
COPY routers/ /opt/enl/routers/
COPY scripts/node/ /opt/enl/
COPY firewall/ /opt/enl/firewall/
RUN chmod 755 /opt/enl/lease.sh
CMD ["sleep", "infinity"]
