"""Tiny local server: serves the report page and lets its "Email draft" button open the draft in Outlook directly."""

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from report_automation.mailer import send_report_once, write_eml

PORT = 8765


def make_server(report_path: Path, mail, subject, day, port=PORT):
    class Handler(BaseHTTPRequestHandler):
        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Private-Network", "true")

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self):
            body = report_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path not in ("/draft", "/send"):
                self.send_error(404)
                return
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            try:
                if self.path == "/send":
                    send_report_once(mail, subject, payload["html"], day)
                else:
                    eml = write_eml(mail, subject, payload["html"], report_path.with_suffix(".eml"))
                    os.startfile(eml)
            except Exception as exc:
                body = str(exc).encode()
                self.send_response(500)
                self._cors()
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self._cors()
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    return HTTPServer(("127.0.0.1", port), Handler)
