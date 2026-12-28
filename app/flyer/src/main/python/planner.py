"""The flight planner, on the phone: the page flights are planned on (assets/planner/flight.html) and what it asks for,
served to the app's own web view and nothing else. No signal is needed but to find and download climbs' meshes
(rocks.py), and nothing of a flight leaves the phone.

The planning is the site's own modules (backend/flights.py and what it uses), copied into the app as it's built
(flyer/build.gradle.kts has the list). Flights are kept as flights.py keeps them; beside each that's approved as it is
now there's a plan.json, the file it's flown from, which Kotlin (Flights.kt) reads by itself.

On a computer: python3 planner.py [folder] [port] serves the same page there, for trying it; tests/test_flights.py tests it.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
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

import rocks

PLAN = "plan.json"
MOST_BYTES = 200_000_000    # in one request: a phone's biggest photo, or a big mesh's shape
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


def take_shape(root: Path, mid: str, data: bytes) -> None:
    """Keep a mesh's shape as the page read it (rock.js's geometry()), as what flights are kept clear of."""
    import numpy as np

    import flightrock
    rock = rocks.load(root, mid)
    if not rock["mpu"]:
        raise ValueError("how big this mesh really is isn't known on boulderme.sh, so no flight can be planned on it")
    magic, points, faces = np.frombuffer(data[:12], "<u4") if len(data) >= 12 else (0, 0, 0)
    if magic != 0x4D474B52 or len(data) != 12 + 12 * int(points) + 12 * int(faces):
        raise ValueError("that isn't a mesh's shape")
    V = np.frombuffer(data, "<f4", 3 * int(points), 12).reshape(-1, 3)
    F = np.frombuffer(data, "<u4", 3 * int(faces), 12 + 12 * int(points)).reshape(-1, 3)
    solid, seen = flightrock.Solid.of(V, F, rock["mpu"]), rock.get("scouted")
    if seen:
        solid.scouted(np.frombuffer((root / mid / "empty").read_bytes(), np.uint8).reshape(seen["n"]), seen["low"], seen["cell"])
    solid.save(root / mid / "solid.npz")


def solid_of(root: Path, mid: str):
    import flightrock
    rock = rocks.load(root, mid)
    try:
        return rock, flightrock.Solid.load(root / mid / "solid.npz")
    except OSError:
        raise ValueError("this mesh's shape hasn't been read yet") from None


def chosen(rock: dict, body: dict) -> tuple[list[dict], list[dict]]:
    """The lines (by their place in the mesh's list) and the set's holds asked for."""
    lines = body.get("lines") or []
    if not isinstance(lines, list) or not all(isinstance(n, int) and 0 <= n < len(rock["lines"]) for n in lines):
        raise ValueError("the mesh has no such line")
    one = next((s for s in rock["sets"] if s["id"] == body.get("set")), None)
    if body.get("set") and one is None:
        raise ValueError("the mesh has no such set of beta")
    return [rock["lines"][n] for n in lines], one["holds"] if one else []


def stand(root: Path, mid: str, body: dict) -> dict:
    """The camera to draw a mesh from, to plan on (flightrock.stand())."""
    import flightrock
    rock, solid = solid_of(root, mid)
    lines, holds = chosen(rock, body)
    return flightrock.stand(solid, [p for x in lines for p in x["p"]] + [h["p"] for h in holds])


def parts(data: bytes) -> list[bytes]:
    """What the page packs into one body: each part after its length, four bytes, the low one first."""
    out, at = [], 0
    while at < len(data):
        n = int.from_bytes(data[at:at + 4], "little")
        out.append(data[at + 4:at + 4 + n])
        if len(out[-1]) != n:
            raise ValueError("part of that is missing")
        at += 4 + n
    return out


def flight_on(root: Path, rocks_root: Path, mid: str, data: bytes) -> dict:
    """A new flight on a mesh, from what the page drew of it: parts [{cam: stand()'s, lines, set, fw, fh}, the JPEG, how far
    ahead each pixel of a smaller picture is, two bytes each in millimetres]."""
    import numpy as np

    import flightrock
    said, jpeg, far = parts(data)
    said = json.loads(said)
    rock, solid = solid_of(rocks_root, mid)
    lines, holds = chosen(rock, said)
    cam = said["cam"]
    depth = np.frombuffer(far, "<u2").reshape(int(said["fh"]), int(said["fw"])) / 1000.0
    part, where, notes = flightrock.document(solid, cam, depth, lines, holds, rock["heading"], rock["place"])
    if rock.get("scouted"):
        where["live_hfov"] = rock["scouted"]["hfov"]
    got = flights.create(root, jpeg, rock["name"], part, {"mesh": mid, "name": rock["name"], **({"scouted": True} if rock.get("scouted") else {})}, solid, where)
    return {**got, "notes": notes}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    root: Path
    rocks: Path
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
            return self.answer({"error": "that's too big"}, 413)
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
        if p.startswith("/static/") and p[8:] in self.pages:
            return self.send(200, *self.pages[p[8:]])
        if p == "/api/rocks":
            return self.answer(rocks.listed(self.rocks))
        m = re.fullmatch(r"/api/rocks/([0-9a-f]{12})(?:/([a-z0-9.]+))?", p)
        if m:
            return self.send(200, "application/octet-stream", rocks.file(self.rocks, m[1], m[2])) if m[2] else self.answer(rocks.load(self.rocks, m[1]))
        m = re.fullmatch(r"/api/find(?:/([0-9a-f]{12}))?", p)
        if m:       # on boulderme.sh: climbs by name, or one climb's meshes
            return self.answer({"meshes": rocks.meshes_of(m[1])} if m[1] else {"climbs": rocks.search(parse_qs(urlsplit(self.path).query).get("q", [""])[0])})
        if p == "/api/flights":
            return self.answer({"flights": flights.listed(self.root)})
        m = re.fullmatch(r"/api/flights/([0-9a-f]{12})(/photo|/views)?", p)
        if not m:
            raise KeyError(p)
        flight = flights.load(self.root, m[1])
        if m[2] == "/views":
            key, asked = flights.views(self.root, m[1])
            return self.answer({"key": key, "views": [v["camera"] for v in asked]})
        if m[2]:
            return self.send(200, "image/jpeg", (self.root / m[1] / flights.PHOTO).read_bytes())
        self.answer(flights.view(self.root, flight))

    def post(self, p: str) -> None:
        if p == "/api/flights":     # the photo itself is the body, its name in a header
            return self.answer(flights.create(self.root, self.body, unquote(self.headers.get("X-Name") or "")), 201)
        m = re.fullmatch(r"/api/rocks/([0-9a-f]{12})/(download|shape|stand|flight)", p)
        if m:
            if m[2] == "shape":
                take_shape(self.rocks, m[1], self.body)
            elif m[2] == "flight":
                return self.answer(flight_on(self.root, self.rocks, m[1], self.body), 201)
            else:
                body = json.loads(self.body or b"{}")
                if m[2] == "stand":
                    return self.answer(stand(self.rocks, m[1], body))
                rocks.start(self.rocks, m[1], body.get("climb"))
            return self.answer(rocks.listed(self.rocks))
        m = re.fullmatch(r"/api/flights/([0-9a-f]{12})/views/([0-9a-f]{24})/(\d{1,2})", p)
        if m:
            jpeg, far = parts(self.body)
            flights.keep_view(self.root, m[1], m[2], int(m[3]), jpeg, far)
            return self.answer({"kept": True})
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
        m = re.fullmatch(r"/api/rocks/([0-9a-f]{12})", p)
        if m:
            rocks.delete(self.rocks, m[1])
            return self.answer(rocks.listed(self.rocks))
        m = re.fullmatch(r"/api/flights/([0-9a-f]{12})", p)
        if not m:
            raise KeyError(p)
        with _changing:
            flights.delete(self.root, m[1])
        self.answer({"deleted": True})


def start(folder: str, page: str, units: str, port: int = 0, rock: str = "", decoder: str = "") -> str:
    """Serve the planner on this device alone, until the app ends.

    Args:
        folder: where flights are kept; meshes are in one beside it called rocks.
        page, units, rock, decoder: flight.html and what it uses, as text: units.js, rock.js and meshoptimizer's meshopt_decoder.mjs.

    Returns:
        The address to open it at (once opened, any page of it at the same origin works).
    """
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    for one in flights.listed(root):
        keep_plan(root, one["id"])
    key = secrets.token_hex(16)
    script = "text/javascript; charset=utf-8"
    pages = {"flight.html": ("text/html; charset=utf-8", page.encode()), "units.js": (script, units.encode()), "rock.js": (script, rock.encode()),
             "meshopt_decoder.mjs": (script, decoder.encode())}
    kept = root.parent / "rocks"
    for left in kept.glob("*.partial"):
        shutil.rmtree(left, ignore_errors=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), type("Planner", (Handler,), {"root": root, "rocks": kept, "pages": pages, "key": key}))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True, name="planner").start()
    return f"http://127.0.0.1:{httpd.server_address[1]}/flights?k={key}"


if __name__ == "__main__":
    here = Path(__file__).resolve()
    print(start(sys.argv[1] if len(sys.argv) > 1 else "flights", (here.parents[1] / "assets/planner/flight.html").read_text(),
                (REPO / "frontend/units.js").read_text(), int(sys.argv[2]) if len(sys.argv) > 2 else 0, (here.parents[1] / "assets/planner/rock.js").read_text(),
                (REPO / "backend/vendor/meshoptimizer/meshopt_decoder.mjs").read_text()), flush=True)
    threading.Event().wait()
