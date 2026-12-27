"""Small HTTP endpoints on the data plane. Export metrics only on eth0."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import subprocess as sp
import sys
import threading
from urllib.request import urlopen


def output(*args):
    return sp.check_output(args, text=True, timeout=1)


def metrics(node):
    if node != "hq":
        try:
            with urlopen("http://10.20.20.10:8080/", timeout=0.8) as response:
                ok = json.load(response)["node"] == "server"
        except (OSError, ValueError, KeyError):
            ok = False
        return f'enl_http_up{{site="{node[2:]}"}} {int(ok)}\n'
    route = output("ip", "route", "show", "198.51.100.42/32")
    isp = 1 if "via 192.0.2.2 " in route else 2 if "via 192.0.2.6 " in route else 0
    peers = output("vtysh", "-c", "show ip ospf neighbor").count("Full/")
    lines = [f"enl_active_isp {isp}", f"enl_ospf_neighbors {peers}"]
    for row in output("wg", "show", "all", "transfer").splitlines():
        dev, _, rx, tx = row.split()
        lines.append(f'enl_wireguard_receive_bytes_total{{interface="{dev}"}} {rx}')
        lines.append(f'enl_wireguard_transmit_bytes_total{{interface="{dev}"}} {tx}')
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        port = self.server.server_port
        if port == 19100:
            if self.path != "/metrics":
                return self.send_error(404)
            try:
                content = metrics(NODE).encode()
            except (OSError, sp.SubprocessError, ValueError):
                return self.send_error(503)
            content_type = "text/plain; version=0.0.4"
        else:
            content = json.dumps({"node": NODE, "peer": self.client_address[0], "port": port}).encode()
            content_type = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    NODE = sys.argv[1]
    if NODE == "server":
        admin = ThreadingHTTPServer(("10.20.20.10", 9090), Handler)
        threading.Thread(target=admin.serve_forever, daemon=True).start()
        endpoint = ("10.20.20.10", 8080)
    elif NODE.startswith("isp"):
        endpoint = ("198.51.100.42", 8080)
    else:
        mgmt = json.loads(output("ip", "-j", "-4", "addr", "show", "dev", "eth0"))
        endpoint = (mgmt[0]["addr_info"][0]["local"], 19100)
    ThreadingHTTPServer(endpoint, Handler).serve_forever()
