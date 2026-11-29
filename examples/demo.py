"""Run Autonoma against the bundled demo app (no LLM, no Docker needed).

  pip install ./services/agent && playwright install chromium
  python examples/demo.py              # natural-language goal
  python examples/demo.py --case       # structured JSON test case
"""
import functools
import http.server
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))


def serve() -> str:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=os.path.join(HERE, "demo-app")))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}/index.html"


def main() -> int:
    sys.path.insert(0, os.path.join(HERE, "..", "services", "agent"))
    os.environ.setdefault("LLM_PROVIDER", "none")
    from autonoma import cli

    url = serve()
    out = os.environ.get("DEMO_OUT") or tempfile.mkdtemp(prefix="autonoma-demo-")
    os.makedirs(out, exist_ok=True)
    report = os.path.join(out, "report.html")
    if "--case" in sys.argv:
        case = os.path.join(out, "login.case.json")
        with open(os.path.join(HERE, "login.case.json"), encoding="utf-8") as fh:
            text = fh.read().replace("__URL__", url)
        with open(case, "w", encoding="utf-8") as fh:
            fh.write(text)
        args = ["--case", case]
    else:
        args = [f"Go to {url} then type alice in Username and secret in Password, "
                "click Login and verify Welcome alice"]
    rc = cli.main([*args, "--out", out, "--report", report, "--fail-on", "high"])
    print(f"\nReport: {report}\nEvidence: {out}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
