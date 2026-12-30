"""Stands in for GitHub in try_update.ps1: its newest release is the setup we just built.

python fake_github.py SETUP VERSION CERTIFICATE KEY   (says each address it's asked for)
"""

import hashlib
import json
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

setup, version, certificate, key = sys.argv[1:]
data = Path(setup).read_bytes()
release = json.dumps({"tag_name": f"v{version}", "assets": [{
    "name": Path(setup).name, "browser_download_url": "https://api.github.com/setup.exe",
    "digest": f"sha256:{hashlib.sha256(data).hexdigest()}"}]}).encode()


class GitHub(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = {"/setup.exe": data,
                "/repos/AndrewStrong615/HONEYWISE/releases/latest": release}.get(self.path)
        print("GET", self.path, flush=True)
        self.send_response(200 if body else 404)
        self.send_header("Content-Length", str(len(body or b"")))
        self.end_headers()
        self.wfile.write(body or b"")

    def log_message(self, *_) -> None:
        pass


server = ThreadingHTTPServer(("127.0.0.1", 443), GitHub)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(certificate, key)
server.socket = context.wrap_socket(server.socket, server_side=True)
print("ready", flush=True)
server.serve_forever()
