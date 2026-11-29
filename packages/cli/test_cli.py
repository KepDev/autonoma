import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import autonoma_cli as cli


def _server(final_status, findings):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self._send(200, {"id": "r1", "status": "queued"})

        def do_GET(self):
            if "report" in self.path:
                return self._send(200, b"<html>ok</html>", "text/html")
            self._send(200, {"id": "r1", "status": final_status, "verdict": "v", "findings": findings})

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


@pytest.mark.parametrize("status,findings,fail_on,code", [
    ("passed", [], "high", 0),
    ("failed", [], "high", 1),
    ("passed", [{"severity": "high", "type": "http_error", "message": "500"}], "high", 1),
    ("passed", [{"severity": "low", "type": "console_error", "message": "x"}], "high", 0),
    ("passed", [{"severity": "high", "type": "http_error", "message": "500"}], "none", 0),
])
def test_exit_codes(monkeypatch, tmp_path, status, findings, fail_on, code):
    srv, url = _server(status, findings)
    monkeypatch.setenv("AUTONOMA_TOKEN", "t")
    report = tmp_path / "r.html"
    rc = cli.main(["run", "goal here", "--url", url, "--fail-on", fail_on, "--report", str(report)])
    srv.shutdown()
    assert rc == code
    assert report.read_bytes() == b"<html>ok</html>"


def test_missing_credentials_is_usage_error(monkeypatch):
    for k in ("AUTONOMA_TOKEN", "AUTONOMA_EMAIL", "AUTONOMA_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(["run", "goal", "--url", "http://127.0.0.1:1"]) == 2
