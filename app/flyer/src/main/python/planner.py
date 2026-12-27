"""The flight planner, on the phone: the page flights are planned on (assets/planner/flight.html) and what it asks for,
served to the app's own web view and nothing else. No signal is needed and nothing leaves the phone.

The planning is the site's own modules (backend/flights.py and what it uses), copied into the app as it's built
(flyer/build.gradle.kts has the list). Flights are kept as flights.py keeps them; beside each that's approved as it is
now there's a plan.json, the file it's flown from, which Kotlin (Flights.kt) reads by itself.

On a computer: python3 planner.py [folder] serves the same page there, for trying it and for tests/test_flightapp.py.
"""
from __future__ import annotations

import json
import re
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

try:
    import flights
except ImportError:     # on a computer: in the repository
    REPO = Path(__file__).resolve().parents[5]
    sys.path.insert(0, str(REPO / "backend"))
    import flights

PLAN = "plan.json"
MOST_BYTES = 60_000_000     # in one request: a phone's biggest photo is well under it
_changing = threading.Lock()


def keep_plan(root: Path, fid: str) -> None:
    """Leave a flight's plan.json only where the flight, as it is now, is approved."""
    f = root / fid / PLAN
    try:
        plan = flights.approved_plan(root, fid)
    except KeyError:
        return
    if plan is None:
        f.unlink(missing_ok=True)
        return
    tmp = f.with_suffix(".partial")
    tmp.write_text(json.dumps(plan))
    tmp.replace(f)


def find(root: Path, fid: str, body: dict) -> dict:
    """The lines drawn on a flight's photo ("lines"), or the one under a tap ("trace", at): topoline.py's."""
    import topoline
    flights.load(root, fid)
    photo = root / fid / flights.PHOTO
    if body.get("what") == "lines":
        return {"lines": topoline.lines(photo)}
    if body.get("what") == "trace":
        return topoline.trace(photo, body.get("at"))
    raise ValueError("what to find is lines or trace")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    root: Path
    pages: dict[str, tuple[str, bytes]]
    key: str

    def log_message(self, fmt, *args):
        pass

    def send(self, code: int, kind: str, body: bytes, **headers) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def answer(self, got, code: int = 200) -> None:
        self.send(code, "application/json", json.dumps(got).encode())

    def ours(self) -> bool:
        """Whether it's the app's own page asking: it has the key the app opened it with."""
        return f"planner={self.key}" in (self.headers.get("Cookie") or "").split("; ")

    def handled(self, f) -> None:
        length = self.headers.get("Content-Length") or "0"
        n = int(length) if length.isdigit() else MOST_BYTES + 1
        if n > MOST_BYTES:
            self.close_connection = True
            return self.answer({"error": "that photo is too big"}, 413)
        self.body = self.rfile.read(n)
        u = urlsplit(self.path)
        if self.command == "GET" and parse_qs(u.query).get("k") == [self.key]:
            return self.send(302, "text/plain", b"", Location=u.path, Set_Cookie=f"planner={self.key}; Path=/; HttpOnly; SameSite=Strict")
        if not self.ours():
            return self.answer({"error": "open the planner from the app"}, 403)
        try:
            f(u.path)
        except KeyError:
            self.answer({"error": "not found"}, 404)
        except flights.Changed as e:
            self.answer({"error": str(e), "view": e.view}, 409)
        except ValueError as e:
            self.answer({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001 - the page says what went wrong
            print(f"planner: {self.command} {u.path}: {type(e).__name__}: {e}", flush=True)
            self.answer({"error": f"it failed ({type(e).__name__}: {e})"}, 500)

    def do_GET(self):
        self.handled(self.get)

    def do_POST(self):
        self.handled(self.post)

    def do_DELETE(self):
        self.handled(self.delete)

    def get(self, p: str) -> None:
        if re.fullmatch(r"/flights|/flight/[0-9a-f]{12}", p):
            return self.send(200, *self.pages["flight.html"])
        if p == "/static/units.js":
            return self.send(200, *self.pages["units.js"])
        if p == "/api/flights":
            return self.answer({"flights": flights.listed(self.root)})
        m = re.fullmatch(r"/api/flights/([0-9a-f]{12})(/photo)?", p)
        if not m:
            raise KeyError(p)
        flight = flights.load(self.root, m[1])
        if m[2]:
            return self.send(200, "image/jpeg", (self.root / m[1] / flights.PHOTO).read_bytes())
        self.answer(flights.view(flight))

    def post(self, p: str) -> None:
        if p == "/api/flights":     # the photo itself is the body, its name in a header
            return self.answer(flights.create(self.root, self.body, unquote(self.headers.get("X-Name") or "")), 201)
        m = re.fullmatch(r"/api/flights/([0-9a-f]{12})(?:/(rename|find|approve|unapprove))?", p)
        if not m:
            raise KeyError(p)
        fid, body = m[1], json.loads(self.body or b"{}")
        if not isinstance(body, dict):
            raise ValueError("that isn't an object")
        if m[2] == "find":
            return self.answer(find(self.root, fid, body))
        with _changing:
            flights.load(self.root, fid)
            # gone before anything changes, so that no plan can be flown that the flight, if the app dies here, no longer has
            (self.root / fid / PLAN).unlink(missing_ok=True)
            try:
                if m[2] == "rename":
                    got = flights.rename(self.root, fid, body.get("name"))
                elif m[2] == "approve":
                    got = flights.approve(self.root, fid, body.get("key"), None)
                elif m[2] == "unapprove":
                    got = flights.unapprove(self.root, fid)
                else:
                    got = flights.change(self.root, fid, body.get("doc"), body.get("rev"))
            finally:
                keep_plan(self.root, fid)
        self.answer(got)

    def delete(self, p: str) -> None:
        m = re.fullmatch(r"/api/flights/([0-9a-f]{12})", p)
        if not m:
            raise KeyError(p)
        with _changing:
            flights.delete(self.root, m[1])
        self.answer({"deleted": True})


def start(folder: str, page: str, units: str, port: int = 0) -> str:
    """Serve the planner on this device alone, until the app ends.

    Args:
        folder: where flights are kept.
        page, units: flight.html and the units.js it uses, as text.

    Returns:
        The address to open it at (once opened, any page of it at the same origin works).
    """
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    for one in flights.listed(root):
        keep_plan(root, one["id"])
    key = secrets.token_hex(16)
    pages = {"flight.html": ("text/html; charset=utf-8", page.encode()), "units.js": ("text/javascript; charset=utf-8", units.encode())}
    httpd = ThreadingHTTPServer(("127.0.0.1", port), type("Planner", (Handler,), {"root": root, "pages": pages, "key": key}))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True, name="planner").start()
    return f"http://127.0.0.1:{httpd.server_address[1]}/flights?k={key}"


if __name__ == "__main__":
    here = Path(__file__).resolve()
    print(start(sys.argv[1] if len(sys.argv) > 1 else "flights", (here.parents[1] / "assets/planner/flight.html").read_text(),
                (REPO / "frontend/units.js").read_text()), flush=True)
    threading.Event().wait()
