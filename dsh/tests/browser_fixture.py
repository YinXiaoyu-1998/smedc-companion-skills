"""Single-use loopback targets for manual DSH window and download probes.

Run only on a test desktop. No files are served from disk or accepted from the
browser. Paths are synthetic; never point this at a host workspace.
"""
from http.server import BaseHTTPRequestHandler, HTTPServer
import argparse
import hashlib
import html
import io
import json
from pathlib import Path
import secrets
import tempfile
import time
from zipfile import ZipFile, ZIP_DEFLATED

from dsh.tests.business_fixture import baseline, write_book


def payloads():
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "sample.xlsx"
        write_book(p, baseline(), "complete")
        workbook = p.read_bytes()
        queued = Path(tmp) / "queued.xlsx"
        alternative = baseline()
        alternative["date"] = "2025-01-18"
        write_book(queued, alternative, "complete")
        asynchronous = queued.read_bytes()
    zip_bytes = io.BytesIO()
    with ZipFile(zip_bytes, "w", ZIP_DEFLATED) as bundle:
        bundle.writestr("synthetic-01.xlsx", workbook)
        bundle.writestr("synthetic-02.xlsx", asynchronous)
    return {"direct.xlsx": workbook, "async.xlsx": asynchronous, "batch.zip": zip_bytes.getvalue()}


class Fixture:
    def __init__(self, files, *, timeout, clock=time.monotonic):
        self.files = files
        self.clock = clock
        self.cutoff = clock() + timeout
        self.prefix = "/" + secrets.token_hex(10) + "/"
        self.ready = None
        self.sent = set()

    def request(self, path):
        if not path.startswith(self.prefix):
            return 404, None, b""
        name = path[len(self.prefix):]
        if self.clock() >= self.cutoff or name in self.sent:
            return 410, None, b""
        if name in self.files:
            if name == "async.xlsx" and (self.ready is None or self.clock() < self.ready):
                return 409, None, b""
            self.sent.add(name)
            return 200, name, self.files[name]
        if name not in ("", "queue"):
            return 404, None, b""
        if name == "queue" and self.ready is None:
            self.ready = self.clock() + 5
        queue = "queue" if self.ready is None or self.clock() < self.ready else "async.xlsx"
        links = [("direct.xlsx", "Direct XLSX"), (queue, "Queue / refresh" if queue == "queue"
                  else "Download ready XLSX"), ("batch.zip", "ZIP bundle")]
        body = "<title>DSH download probe</title><h1>DSH download probe</h1>"
        for key, label in links:
            if key not in self.sent:
                body += f'<p><a href="{html.escape(self.prefix + key)}">{label}</a></p>'
        return 200, None, body.encode()


def serve(timeout):
    fixture = Fixture(payloads(), timeout=timeout)

    class Handler(BaseHTTPRequestHandler):
        # Bound a speculative connection that never sends an HTTP request.
        timeout = 2

        def log_message(self, *_):
            pass

        def do_GET(self):
            status, name, body = fixture.request(self.path)
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            if name:
                self.send_header("Content-Disposition", f'attachment; filename="probe-{name}"')
            self.send_header("Content-Type", "application/octet-stream" if name else "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            if name or self.path == fixture.prefix + "queue":
                print(json.dumps({"status": status, "file": name, "at": time.time()}), flush=True)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        print(json.dumps({"url": f"http://127.0.0.1:{server.server_port}{fixture.prefix}",
                          "sha256": {k: hashlib.sha256(v).hexdigest() for k, v in fixture.files.items()}}),
              flush=True)
        server.timeout = 1
        while fixture.clock() < fixture.cutoff and len(fixture.sent) < len(fixture.files):
            server.handle_request()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=1200)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 3600:
        parser.error("seconds must be in 1..3600")
    serve(args.seconds)
