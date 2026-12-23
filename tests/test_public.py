#!/usr/bin/env python3
"""What the site does when exposed: the editing token and read-only modes, refusing other sites' pages, the page's
Content-Security-Policy and the other headers, files served as what they are or as downloads, 304s, bad lengths, and
the fetcher's refusal of private addresses, HEAD requests, the sender's address from a proxy's header, the build deploy/build.sh records, which remote
machines then run, and files sent in parts, including a video turned into a project's photos. Starts the server three times on free ports; offline.

    python3 tests/test_public.py
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from climbs import common  # noqa: E402

TOKEN = "an-editing-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """The server on a free port with its own data directory, stopped as Docker would stop it."""

    def __init__(self, tmp: Path, **env: str):
        self.port, self.admin_port = free_port(), free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        full = dict(os.environ, DOWNLOAD_AHEAD="0", DATA_DIR=str(tmp / "data"), PORT=str(self.port), HOST="127.0.0.1", ADMIN_PORT=str(self.admin_port),
                    HTTP_MIN_INTERVAL="0", STOP_WAIT_MINUTES="0.1", **env)
        for k in ("EDIT_TOKEN", "READ_ONLY", "CSP", "CLIENT_IP_HEADER", "BOULDERMESH_COMMIT", "BOULDERMESH_IMAGE", "ADMIN_SSH",
                  "BOULDERMESH_WORKER_IMAGE", "ADMIN_BIND", "ADMIN_PUBLISHED_PORT", "ADMIN_URL", "ADMIN_PASSWORD", "ADMIN_HOST",
                  "SITE_URL", "SITE_HOST"):
            if k not in env:
                full.pop(k, None)
        self.proc = subprocess.Popen([sys.executable, str(ROOT / "backend" / "server.py")], env=full,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for _ in range(100):
            try:
                assert json.loads(urllib.request.urlopen(self.url + "/api/status", timeout=1).read())["started"]
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("the server didn't start: " + self.proc.communicate(timeout=5)[0][-2000:])

    def stop(self) -> str:
        self.proc.terminate()
        try:
            out = self.proc.communicate(timeout=30)[0]
        except subprocess.TimeoutExpired:
            self.proc.kill()
            out = self.proc.communicate()[0]
        assert "Traceback" not in out, out[-3000:]
        return out


def req(B: str, method: str, path: str, body: dict | bytes | None = None, headers: dict | None = None, files=None,
        form: dict | None = None):
    """(status, headers, decoded JSON or bytes)."""
    data, hdrs = None, dict(headers or {})
    if isinstance(body, bytes):
        data, hdrs["Content-Type"] = body, "application/octet-stream"
    elif body is not None:
        data, hdrs["Content-Type"] = json.dumps(body).encode(), "application/json"
    if files is not None:
        bnd, buf = uuid.uuid4().hex, io.BytesIO()
        for k, v in (form or {}).items():
            buf.write(f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        for name, fname, blob in files:
            buf.write(f'--{bnd}\r\nContent-Disposition: form-data; name="{name}"; filename="{fname}"\r\n'
                      f"Content-Type: application/octet-stream\r\n\r\n".encode() + blob + b"\r\n")
        buf.write(f"--{bnd}--\r\n".encode())
        data, hdrs["Content-Type"] = buf.getvalue(), f"multipart/form-data; boundary={bnd}"
    try:
        with urllib.request.urlopen(urllib.request.Request(B + path, data=data, headers=hdrs, method=method)) as r:
            raw, status, rh = r.read(), r.status, r.headers
    except urllib.error.HTTPError as e:
        raw, status, rh = e.read(), e.code, e.headers
    if rh.get("Content-Type", "").startswith("application/json"):
        return status, rh, json.loads(raw or b"{}")
    return status, rh, raw


def raw_request(port: int, text: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(text)
        out = b""
        while chunk := s.recv(65536):
            out += chunk
    return out


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
def _glb(positions: list[float], indices: list[int]) -> bytes:
    """A GLB of one indexed mesh, with no material."""
    pos, idx = struct.pack(f"<{len(positions)}f", *positions), struct.pack(f"<{len(indices)}I", *indices)
    n = len(positions) // 3
    j = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}], "buffers": [{"byteLength": len(pos) + len(idx)}],
         "bufferViews": [{"buffer": 0, "byteLength": len(pos)}, {"buffer": 0, "byteOffset": len(pos), "byteLength": len(idx)}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": n, "type": "VEC3",
                        "min": [min(positions[k::3]) for k in range(3)], "max": [max(positions[k::3]) for k in range(3)]},
                       {"bufferView": 1, "componentType": 5125, "count": len(indices), "type": "SCALAR"}]}
    js = json.dumps(j).encode()
    js += b" " * (-len(js) % 4)
    body = pos + idx
    return (struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(body)) + struct.pack("<II", len(js), 0x4E4F534A) + js
            + struct.pack("<II", len(body), 0x004E4942) + body)


TRIANGLE_GLB = _glb([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2])
PLY = b"ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\nproperty float z\nelement face 1\nproperty list uchar int vertex_indices\nend_header\n0 0 0\n1 0 0\n0 1 0\n3 0 1 2\n"


def with_token(tmp: Path) -> None:
    """EDIT_TOKEN set, READ_ONLY=auto and CLIENT_IP_HEADER=X-Real-IP as the public setup has them: a token site."""
    srv = Server(tmp, EDIT_TOKEN=TOKEN, READ_ONLY="auto", CLIENT_IP_HEADER="X-Real-IP", SITE_URL="https://rocks.example/")
    B, port = srv.url, srv.port
    try:
        # the page, with its policy: a hash for each inline script, nothing framed, and the other headers
        st, h, page = req(B, "GET", "/")
        assert st == 200 and h["Content-Type"].startswith("text/html") and h["Cache-Control"] == "no-cache, no-transform", (st, h)
        csp = h["Content-Security-Policy"]
        inline = re.findall(rb"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", (ROOT / "frontend" / "index.html").read_bytes(), re.S)
        want = {f"'sha256-{base64.b64encode(hashlib.sha256(m).digest()).decode()}'" for m in inline}
        assert len(inline) == 4 and want <= set(re.findall(r"'sha256-[^']+'", csp)), (want, csp)
        assert "frame-src 'self'" in csp, csp     # a gym's page, framed in the right side
        assert "frame-ancestors 'none'" in csp and "object-src 'none'" in csp and "'unsafe-inline'" not in csp.split("style-src")[0], csp
        assert b'onclick="' not in page, "an inline handler, which the policy would block"
        assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY" and h["Referrer-Policy"], h
        assert "Python" not in h.get("Server", ""), h.get("Server")
        st, _, _ = req(B, "GET", "/", headers={"If-None-Match": h["ETag"]})
        assert st == 304, st

        # the page as served: its styles and module script in files named by what's in them, kept a year; the page
        # itself small, and compressed here, as its no-transform keeps Caddy and Cloudflare from doing that
        source = (ROOT / "frontend" / "index.html").read_text()
        assets = re.findall(r'(?:src|href)="/static/(app\.[0-9a-f]{16}\.(js|css))"', page.decode())
        assert sorted(ext for _, ext in assets) == ["css", "js"] and len(page) < len(source) / 5, (assets, len(page))
        assert b"<style>" not in page and b'<script type="module">' not in page and b'<script type="importmap">' in page
        for name, ext in assets:
            st, h, body = req(B, "GET", f"/static/{name}")
            assert st == 200 and h["Cache-Control"] == "public, max-age=31536000, immutable" and body.decode() in source, (name, h)
            assert h["Content-Type"].startswith("text/javascript" if ext == "js" else "text/css"), h
            st, h, gz = req(B, "GET", f"/static/{name}", headers={"Accept-Encoding": "gzip"})
            assert h["Content-Encoding"] == "gzip" and gzip.decompress(gz) == body and h["Vary"] == "Accept-Encoding", h
            assert req(B, "GET", f"/static/{name}", headers={"If-None-Match": h["ETag"]})[0] == 304
        st, h, _ = req(B, "GET", "/static/app.0123456789abcdef.js")
        assert st == 404 and h["Cache-Control"] == "no-store", "an older page's, gone after a restart: kept by no one"
        st, h, gz = req(B, "GET", "/", headers={"Accept-Encoding": "gzip, br"})
        assert h["Content-Encoding"] == "gzip" and gzip.decompress(gz) == page and h["Cache-Control"] == "no-cache, no-transform", h
        assert b'<meta property="og:title" content="boulderme.sh">' in page and b'href="https://rocks.example/"' in page, "its preview"
        # with the site's own picture, its icon as wide and tall as a mesh's: LinkedIn shows no preview of a link without one
        pic = re.search(rb'<meta property="og:image" content="https://rocks\.example(/static/preview\.png\?v=[0-9a-f]{8})">', page)
        assert pic and b'<meta property="og:image:width" content="1200">' in page and b'<meta property="og:image:height" content="630">' in page \
            and b'<meta name="twitter:card" content="summary_large_image">' in page, page[:2500]
        st, h, png = req(B, "GET", pic[1].decode())
        assert st == 200 and h["Content-Type"] == "image/png" and h["Cache-Control"].startswith("public, max-age="), (st, h)
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (1200, 630) and len(png) < 5 << 20, "a PNG of that size"
        assert png == (ROOT / "frontend" / "preview.png").read_bytes()
        assert f"connect-src 'self' data: blob: http://localhost:{srv.admin_port}" in csp, \
            "buffers embedded in a mesh load as data: URLs; the Admin button may look for the admin page"
        st, h, s = req(B, "GET", "/api/status")
        assert st == 200 and s["editing"] == "token" and s["editor"] is False and h["Cache-Control"] == "no-cache", s
        assert s["admin"] is None, "where the admin page is, and how to reach it, are for editors"
        assert s["map_km"] == 1 and "volunteer_url" in s, "how far the map opens around a boulder, and the Volunteer button's page"
        assert "Content-Security-Policy" not in h, "the policy is for the page"
        st, _, s = req(B, "GET", "/api/status", headers=AUTH)
        assert s["editor"] is True, s
        p = srv.admin_port
        assert s["admin"] == {"url": f"http://localhost:{p}", "local": f"http://localhost:{p}", "lan": False, "password": False,
                              "ssh": f"ssh -N -L {p}:127.0.0.1:{p} <you>@<this server>", "ssh_known": False}, s["admin"]

        # what went wrong in a visitor's browser is kept, from anyone viewing it, but only from its own pages, small, not too often
        report = {"kind": "mesh", "message": "THREE.GLTFLoader: Failed to load buffer " + "x" * 2000, "mesh": "abc123", "file": "mesh.glb"}
        st, _, r = req(B, "POST", "/api/client-errors", report, headers={"User-Agent": "TestBrowser/1", "X-Real-IP": "198.51.100.7"})
        assert st == 202 and r == {"kept": True}, (st, r)
        kept = [json.loads(x) for x in (tmp / "data" / "client-errors.jsonl").read_text().splitlines()]
        assert kept[-1]["kind"] == "mesh" and kept[-1]["mesh"] == "abc123" and len(kept[-1]["message"]) == 1000, kept[-1]
        assert kept[-1]["browser"] == "TestBrowser/1" and kept[-1]["editor"] is False and "198.51.100.7" not in json.dumps(kept), kept[-1]
        # the build of the page it came from: one no longer served is marked old (a tab left open across a deploy)
        page = urllib.request.urlopen(B + "/").read().decode()
        now = re.search(r"/static/app\.([0-9a-f]{16})\.js", page)[1]
        for build, old in ((now, None), ("0123456789abcdef", True), ("not a build", "none")):
            req(B, "POST", "/api/client-errors", {**report, "build": build}, headers={"X-Real-IP": "198.51.100.10"})
            got = json.loads((tmp / "data" / "client-errors.jsonl").read_text().splitlines()[-1])
            assert (got.get("build"), got.get("old")) == ((build, old) if old != "none" else (None, None)), got
        assert req(B, "POST", "/api/client-errors", report, headers={"Origin": "https://evil.example"})[0] == 403
        assert req(B, "POST", "/api/client-errors", b"x" * 9000)[0] == 413
        assert req(B, "POST", "/api/client-errors", b"[1]")[0] == 400
        codes = [req(B, "POST", "/api/client-errors", report, headers={"X-Real-IP": "198.51.100.8"})[0] for _ in range(21)]
        assert codes == [202] * 20 + [429], codes
        assert req(B, "POST", "/api/client-errors", report, headers={"X-Real-IP": "198.51.100.9"})[0] == 202, "others still can"

        # a tab's crash, told by the browser itself (the Reporting API) as the page named the place: kept as a "crash"
        # with why and whether it was hidden; its other reports, and those of other sites' pages, left
        st, h, _ = req(B, "GET", "/m/abc123")
        assert h["Reporting-Endpoints"] == 'default="/api/browser-reports"' and "crash" in h["Document-Policy"], h
        crash = {"type": "crash", "age": 4200, "url": f"http://127.0.0.1:{port}/m/abc123?x=1", "user_agent": "TestBrowser/2",
                 "body": {"reason": "oom", "visibility_state": "hidden", "is_top_level": True}}
        others = [{"type": "deprecation", "url": crash["url"], "body": {"id": "x"}}, {**crash, "url": "https://evil.example/m/abc123"}]
        st, _, r = req(B, "POST", "/api/browser-reports", json.dumps([crash, *others]).encode(), headers={"X-Real-IP": "198.51.100.11"})
        assert st == 202, (st, r)
        lines = [json.loads(x) for x in (tmp / "data" / "client-errors.jsonl").read_text().splitlines()]
        got = [x for x in lines if x["kind"] == "crash"]
        assert len(got) == 1 and got[0]["reason"] == "oom" and got[0]["hidden"] is True and got[0]["page"] == "/m/abc123?x=1", got
        assert got[0]["browser"] == "TestBrowser/2" and got[0]["age_s"] == 4 and "198.51.100.11" not in json.dumps(got), got
        assert req(B, "POST", "/api/browser-reports", b"x" * 70000)[0] == 413 and req(B, "POST", "/api/browser-reports", b"{")[0] == 400

        # an address blocked from the admin page: refused everything here, others not; unblocked, answered again
        A = f"http://127.0.0.1:{srv.admin_port}"
        st, _, r = req(A, "POST", "/api/admin/actions/address", {"ip": "8.8.8.8", "mark": "block"})
        assert st == 200 and "blocked here only" in r["result"] and r["addresses"][0]["ip"] == "8.8.8.8", r
        st, h, e = req(B, "GET", "/api/status", headers={"X-Real-IP": "8.8.8.8"})
        assert st == 403 and h["Cache-Control"] == "private, no-store", (st, h)
        assert req(B, "GET", "/api/status", headers={"X-Real-IP": "8.8.4.4"})[0] == 200
        assert req(A, "GET", "/api/admin/state")[2]["addresses"][0]["mark"] == "block"
        assert req(A, "POST", "/api/admin/actions/address", {"ip": "8.8.8.8", "forget": True})[0] == 200
        assert req(B, "GET", "/api/status", headers={"X-Real-IP": "8.8.8.8"})[0] == 200
        assert req(A, "POST", "/api/admin/actions/address", {"ip": "nope", "mark": "block"})[0] == 400

        # the editing token to a phone: the admin page's QR has a code for it, not the token, which works once and is replaced
        A = f"http://127.0.0.1:{srv.admin_port}"
        st, _, pr = req(A, "GET", "/api/admin/state")
        assert pr["pairing"] == {"editing": "token", "site_url": "https://rocks.example", "waiting": False, "given": None}, pr["pairing"]
        st, _, a = req(A, "POST", "/api/admin/actions/edit-pair", {})
        assert st == 200 and a["seconds"] == 300, (st, a)
        try:
            import segno  # noqa: F401
            assert a["qr"].startswith("<svg"), a["qr"]
        except ImportError:
            assert a["qr"] is None, "without segno, no QR code"
        assert a["text"].startswith("https://rocks.example/#pair=") and TOKEN not in json.dumps(a), "a link with a code, not the token"
        assert req(A, "GET", "/api/admin/state")[2]["pairing"]["waiting"] is True
        b = req(A, "POST", "/api/admin/actions/edit-pair", {})[2]
        old, code = a["text"].split("#pair=")[1], b["text"].split("#pair=")[1]
        assert old != code and (b["qr"] != a["qr"] or not a["qr"]), "a new code each time"
        pair = lambda c, **h: req(B, "POST", "/api/pair", {"code": c}, headers={"X-Real-IP": "198.51.100.50", "User-Agent": "Phone/1", **h})  # noqa: E731
        st, _, e = pair(old)
        assert st == 403 and "admin page" in e["error"], ("the code it replaced", st, e)
        assert pair(code, Origin="https://evil.example")[0] == 403, "only from the site's own pages"
        assert req(B, "POST", "/api/pair", b"x" * 2000)[0] == 400 and req(B, "POST", "/api/pair", b"[1]")[0] == 400
        st, _, t = pair(code)
        assert st == 200 and t == {"token": TOKEN}, (st, t)
        assert pair(code)[0] == 403, "once only"
        pr = req(A, "GET", "/api/admin/state")[2]["pairing"]
        assert pr["waiting"] is False and pr["given"]["to"] == "198.51.100.50 (Phone/1)" and pr["given"]["at"] >= b["made"], pr
        assert "camera=(self)" in req(B, "GET", "/")[1]["Permissions-Policy"], "Edit…'s Scan button uses the camera"

        # an A/B test's runs, for the page comparing two meshes: only with the token
        ab = tmp / "data" / "abtests" / "20261123-112337-cf58448c395a"
        (ab / "out" / "3.9.1").mkdir(parents=True)
        (ab / "out" / "3.9.1" / "mesh.glb").write_bytes(b"glTF-ish")
        assert req(B, "GET", f"/api/abtests/{ab.name}")[0] == 403 and req(B, "GET", f"/api/compare/ab-{ab.name}-3.9.1")[0] == 403
        assert req(B, "GET", f"/api/abtests/{ab.name}", headers=AUTH)[2]["made"] == ["3.9.1"]

        # changes: refused without the token, before the body is read; with it, as before; never from another site's page
        st, h, e = req(B, "POST", "/api/projects", {"name": "x"})
        assert st == 401 and "token" in e["error"] and h["WWW-Authenticate"].startswith("Bearer"), (st, e, h)
        st, _, e = req(B, "POST", "/api/projects", {"name": "x"}, headers={"Authorization": "Bearer wrong"})
        assert st == 401, (st, e)
        st, _, e = req(B, "POST", "/api/projects", {"name": "x"}, headers={"Authorization": f"Bearer {TOKEN} "})
        assert st == 401, (st, e)
        st, _, e = req(B, "PATCH", "/api/climbs/abc", {"name": "x"}, headers={"X-Real-IP": "203.0.113.7"})
        assert st == 401, (st, e)
        st, _, e = req(B, "DELETE", "/api/climbs/abc")
        assert st == 401, (st, e)
        st, _, e = req(B, "POST", "/api/projects", {"name": "x"}, headers={**AUTH, "Origin": "https://evil.example"})
        assert st == 403 and "another site" in e["error"], (st, e)
        st, _, e = req(B, "POST", "/api/projects", {"name": "x"}, headers={**AUTH, "Sec-Fetch-Site": "cross-site"})
        assert st == 403, (st, e)
        st, _, p = req(B, "POST", "/api/projects", {"name": "same site"}, headers={**AUTH, "Origin": f"http://127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin"})
        assert st == 201, (st, p)
        # behind a proxy that names the site in X-Forwarded-Host
        st, _, p = req(B, "POST", "/api/projects", {"name": "proxied"}, headers={**AUTH, "Origin": "https://rocks.example", "X-Forwarded-Host": "rocks.example"})
        assert st == 201, (st, p)
        st, _, p = req(B, "POST", "/api/projects", {"name": "plain"}, headers=AUTH)
        assert st == 201, (st, p)
        assert len(req(B, "GET", "/api/projects", headers=AUTH)[2]) == 3 and req(B, "GET", "/api/projects")[2] == [], "uploads of no climbing area: editors'"

        # what's the client's fault is a 400, not a 500
        st, _, e = req(B, "POST", "/api/climbs/import", {"url": "ftp://x"}, headers=AUTH)
        assert st == 400 and "unsupported" in e["error"], (st, e)
        out = raw_request(port, f"POST /api/projects HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {TOKEN}\r\n"
                                f"Content-Type: application/json\r\nContent-Length: -5\r\n\r\n".encode())
        assert out.startswith(b"HTTP/1.0 400") and b"negative" in out, out[:300]
        out = raw_request(port, f"POST /api/projects HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 99999999999\r\n\r\n".encode())
        assert out.startswith(b"HTTP/1.0 401"), out[:300]     # refused without reading any of it

        # an uploaded mesh: the mesh and its textures are kept, nothing that could be a page; what's served and how
        st, _, up = req(B, "POST", "/api/meshes", headers=AUTH, files=[("files", "cube.ply", PLY), ("files", "evil.html", b"<script>1</script>"),
                                                                       ("files", "tex.png", PNG), ("files", "run.svg", b"<svg onload=alert(1)>")])
        assert st == 201 and up["filename"] == "cube.ply" and sorted(up["skipped"]) == ["evil.html", "run.svg"], up
        mid = up["id"]
        # each mesh a visitor's browser shows is kept, with how it was asked for; not one that isn't there
        view = {"mesh": mid, "via": "random", "seconds": 2.345, "note": "Texture reduced to 4096 pixels"}
        st, _, r = req(B, "POST", "/api/mesh-views", view, headers={"X-Real-IP": "198.51.100.20"})
        assert st == 202, (st, r)
        seen = [json.loads(x) for x in (tmp / "data" / "mesh-views.jsonl").read_text().splitlines()]
        assert {k: seen[-1].get(k) for k in ("mesh", "via", "seconds", "note", "editor")} == \
            {"mesh": mid, "via": "random", "seconds": 2.3, "note": "Texture reduced to 4096 pixels", "editor": False}, seen[-1]
        assert seen[-1]["name"] and "198.51.100.20" not in json.dumps(seen), seen[-1]
        assert req(B, "POST", "/api/mesh-views", {"mesh": "0123456789ab"})[0] == 404
        # a mesh given up on while loading, how smoothly one moved, and the page's first view's timings; an editor's told apart
        st, _, r = req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "left", "left": "page", "seconds": 12.34, "via": "link"},
                       headers={"X-Real-IP": "198.51.100.21"})
        assert st == 202, (st, r)
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "frames", "frames": {"n": 300, "median_ms": 61.4, "p95_ms": "x", "slow": 7},
                                           "gpu": "ANGLE (Intel)" + "x" * 300, "memory_gb": 4, "cores": 8}, headers=AUTH)
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "bogus", "seconds": 1, "page_seconds": 3.21, "list_seconds": -1})
        seen = [json.loads(x) for x in (tmp / "data" / "mesh-views.jsonl").read_text().splitlines()]
        left, frames, shown = seen[-3:]
        assert left["event"] == "left" and left["left"] == "page" and left["seconds"] == 12.3 and left["editor"] is False, left
        assert frames["frames"] == {"n": 300, "median_ms": 61, "p95_ms": None, "slow": 7} and len(frames["gpu"]) == 120, frames
        assert frames["memory_gb"] == 4 and frames["cores"] == 8 and frames["editor"] is True, frames
        assert "event" not in shown and shown["page_seconds"] == 3.2 and "list_seconds" not in shown, shown
        # what a view's detail came to, and on what device, roughly: bad values dropped, nothing more of the browser kept
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "detail", "view": "k3x9q2ab", "how": "over", "lod": "middle", "side": 2048,
                                           "faces": 499955, "gpu_mb": 210, "budget_mb": 256, "over_mb": "lots", "learnt": "yes",
                                           "device": {"gpu": "Apple GPU", "os": "iOS", "browser": "Safari", "memory_gb": None, "cores": 4,
                                                      "screen": [390, 844, 3], "max_texture": 16384, "small": True, "ua": "Mozilla/5.0 (iPhone...)"}},
            headers={"X-Real-IP": "198.51.100.24"})
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "detail", "view": "../etc", "how": "rm", "lod": "huge", "device": "x"},
            headers={"X-Real-IP": "198.51.100.25"})
        got, bad = [json.loads(x) for x in (tmp / "data" / "mesh-views.jsonl").read_text().splitlines()][-2:]
        assert {k: got.get(k) for k in ("event", "view", "how", "lod", "side", "faces", "gpu_mb", "budget_mb", "over_mb", "learnt")} == \
            {"event": "detail", "view": "k3x9q2ab", "how": "over", "lod": "middle", "side": 2048, "faces": 499955, "gpu_mb": 210,
             "budget_mb": 256, "over_mb": None, "learnt": None}, got
        assert got["device"] == {"gpu": "Apple GPU", "os": "iOS", "browser": "Safari", "app": None, "memory_gb": None, "cores": 4,
                                 "max_texture": 16384, "small": True, "screen": [390, 844, 3]}, got["device"]
        assert (bad.get("view"), bad.get("how"), bad.get("lod"), bad["device"].get("gpu"), bad["device"].get("screen")) == (None,) * 5, bad
        # what a view's tiles came to
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "tiles", "view": "t7y2m4cd", "how": "reloaded", "room_mb": 730,
                                           "held_mb": 702, "peak_mb": 801, "shown": 37, "loaded": 52, "depth": 4, "maps": "x",
                                           "long_worst_ms": 19273, "long_worst_fn": "FrameRequestCallback tick app.js:9" * 20,
                                           "device": {"gpu": "Intel Iris Xe", "memory_gb": 8}}, headers={"X-Real-IP": "198.51.100.26"})
        tl = json.loads((tmp / "data" / "mesh-views.jsonl").read_text().splitlines()[-1])
        assert {k: tl.get(k) for k in ("event", "view", "how", "room_mb", "held_mb", "peak_mb", "shown", "loaded", "depth", "maps", "lod")} == \
            {"event": "tiles", "view": "t7y2m4cd", "how": "reloaded", "room_mb": 730, "held_mb": 702, "peak_mb": 801, "shown": 37,
             "loaded": 52, "depth": 4, "maps": None, "lod": None} and tl["device"]["gpu"] == "Intel Iris Xe", tl
        assert tl["long_worst_ms"] == 19273 and len(tl["long_worst_fn"]) == 160, "the longest frame, and its script cut short"
        # one the page lost while hidden (iOS dropping a background page): kept apart from those lost to their detail
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "tiles", "view": "a2w4y6zz", "how": "away", "held_mb": 62},
            headers={"X-Real-IP": "198.51.100.26"})
        assert json.loads((tmp / "data" / "mesh-views.jsonl").read_text().splitlines()[-1])["how"] == "away"
        # a view lost in a hidden tab, with what the site's other tabs held then and what it had let go while hidden
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "tiles", "view": "h3d9k2mm", "how": "lost", "held_mb": 26,
                                           "others_mb": 258, "tabs": 1, "released": 2, "released_mb": 233, "hidden": 1},
            headers={"X-Real-IP": "198.51.100.27"})
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "detail", "view": "h3d9k2mm", "how": "lost", "gpu_mb": 26,
                                           "others_mb": 258, "tabs": "x", "hidden": 1}, headers={"X-Real-IP": "198.51.100.27"})
        tabs_tl, tabs_dl = [json.loads(x) for x in (tmp / "data" / "mesh-views.jsonl").read_text().splitlines()[-2:]]
        assert {k: tabs_tl.get(k) for k in ("how", "others_mb", "tabs", "released", "released_mb", "hidden")} == \
            {"how": "lost", "others_mb": 258, "tabs": 1, "released": 2, "released_mb": 233, "hidden": 1}, tabs_tl
        assert {k: tabs_dl.get(k) for k in ("event", "how", "others_mb", "tabs", "hidden")} == \
            {"event": "detail", "how": "lost", "others_mb": 258, "tabs": None, "hidden": 1}, tabs_dl
        # whether a view's tiles fetch the rest of the mesh, and what the connection was said to be
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "prefetch", "view": "p4q8r2st", "how": "change", "why": "cellular",
                                           "on": True, "setting": "sometimes", "prefetched_mb": 41, "stored_mb": 12,
                                           "conn": {"type": "cellular", "effective_type": "4g", "downlink": 9.65, "rtt": 150, "save_data": 1},
                                           "device": {"os": "Android"}}, headers={"X-Real-IP": "198.51.100.31"})
        pf = json.loads((tmp / "data" / "mesh-views.jsonl").read_text().splitlines()[-1])
        assert {k: pf.get(k) for k in ("event", "view", "how", "why", "on", "setting", "prefetched_mb", "stored_mb", "conn", "all_kept")} == \
            {"event": "prefetch", "view": "p4q8r2st", "how": "change", "why": "cellular", "on": True, "setting": None, "prefetched_mb": 41,
             "stored_mb": 12, "conn": {"type": "cellular", "effective_type": "4g", "downlink": 9.65, "rtt": 150, "save_data": False},
             "all_kept": None} and pf["device"]["os"] == "Android", pf
        # the viewer asking before more detail it expects to crash the page: what it said, and the answer
        req(B, "POST", "/api/mesh-views", {"mesh": mid, "event": "ask", "view": "a1b2c3d4", "answer": "yes", "need_mb": 1830,
                                           "room_mb": 640, "learnt_mb": 640, "dropped_mb": 914, "why": "dropped",
                                           "parts": [{"kind": "shape", "lod": "full", "swap": True, "side": 4096, "mb": 46, "gpu_mb": 1830},
                                                     "x", {"kind": "texture", "lod": "huge", "gpu_mb": -3}],
                                           "device": {"gpu": "NVIDIA", "memory_gb": 8}}, headers={"X-Real-IP": "198.51.100.27"})
        ak = json.loads((tmp / "data" / "mesh-views.jsonl").read_text().splitlines()[-1])
        assert {k: ak.get(k) for k in ("event", "view", "answer", "why", "need_mb", "room_mb", "learnt_mb", "dropped_mb", "editing")} == \
            {"event": "ask", "view": "a1b2c3d4", "answer": "yes", "why": "dropped", "need_mb": 1830, "room_mb": 640, "learnt_mb": 640,
             "dropped_mb": 914, "editing": None}, ak
        assert ak["parts"] == [{"kind": "shape", "lod": "full", "side": 4096, "swap": True, "mb": 46, "gpu_mb": 1830},
                               {"kind": "texture", "lod": None, "side": None, "swap": None, "mb": None, "gpu_mb": None}], ak["parts"]
        # the page opening: roughly where (Cloudflare's headers, to a tenth of a degree), the linking site's host, ids left out
        cf = {"X-Real-IP": "198.51.100.22", "CF-IPCountry": "FR", "CF-IPCity": "Fontainebleau", "CF-Region": "Ile-de-France",
              "CF-IPLatitude": "48.40471", "CF-IPLongitude": "2.70162"}
        st, _, r = req(B, "POST", "/api/page-views", {"path": f"/m/{mid}", "ref": "https://www.reddit.com/r/bouldering/x", "new": True,
                                                      "app": "yes"}, headers=cf)
        assert st == 202, (st, r)
        req(B, "POST", "/api/page-views", {"path": "/"}, headers={"X-Real-IP": "198.51.100.23", "User-Agent": "Googlebot/2.1"})
        opened = [json.loads(x) for x in (tmp / "data" / "page-views.jsonl").read_text().splitlines()]
        assert {k: opened[0].get(k) for k in ("country", "city", "region", "lat", "lng", "path", "ref", "new", "app", "editor")} == \
            {"country": "FR", "city": "Fontainebleau", "region": "Ile-de-France", "lat": 48.4, "lng": 2.7, "path": "/m/<id>",
             "ref": "www.reddit.com", "new": True, "app": None, "editor": None}, opened[0]
        assert opened[1]["bot"] is True and "lat" not in opened[1] and "198.51.100" not in json.dumps(opened), opened

        # downloading a mesh: a link from /download, for editors and accounts, not visitors (the user, Dec 3)
        assert req(B, "GET", f"/api/meshes/{mid}/download")[0] == 403, "a visitor"
        link = req(B, "GET", f"/api/meshes/{mid}/download", headers=AUTH)[2]["url"]
        assert req(B, "GET", link.split("&e=")[0])[0] == 403, "not without its signature"
        got = req(B, "GET", link)
        assert got[0] == 200 and "attachment" in got[1]["Content-Disposition"] and got[1]["Cache-Control"] == "private, no-store", got[1]

        # visitors' list of meshes is made once and kept a while; a change is in it once it's made again, in the
        # background (the older copy given meanwhile), but in the list of the editor who made it at once
        mine = lambda: [m["id"] for m in req(B, "GET", "/api/meshes")[2]]  # noqa: E731
        soon(lambda: mid in mine(), "a new mesh in visitors' list once made again")
        assert mine() == mine()
        cid = req(B, "POST", "/api/climbs/manual", {"name": "Hidden Arete"}, headers=AUTH)[2]["id"]
        assert req(B, "POST", f"/api/meshes/{mid}/links", {"climb_id": cid}, headers=AUTH)[0] == 201
        assert req(B, "POST", f"/api/meshes/{mid}/hide", {"why": "a test"}, headers=AUTH)[0] == 200
        # a climb whose only mesh is hidden: to visitors, unmeshed; editors see it counted as hidden
        meshed = lambda **h: [c["id"] for c in req(B, "GET", "/api/climbs?meshed=1", headers=h)[2]]  # noqa: E731
        assert cid not in meshed() and cid in meshed(**AUTH)
        unmeshed = lambda **h: [c["id"] for c in req(B, "GET", "/api/climbs?unmeshed=1", headers=h)[2]]  # noqa: E731
        assert cid in unmeshed() and cid not in unmeshed(**AUTH)
        seen = req(B, "GET", f"/api/climbs/{cid}")[2]
        assert (seen["n_links"], seen["meshes"]) == (0, []), seen
        seen = req(B, "GET", f"/api/climbs/{cid}", headers=AUTH)[2]
        assert (seen["n_links"], seen["n_links_hidden"], seen["meshes"][0]["hidden"]) == (1, 1, "a test"), seen
        soon(lambda: mid not in mine(), "hidden from visitors once their list is made again")
        assert mid in [m["id"] for m in req(B, "GET", "/api/meshes", headers=AUTH)[2]], "editors still see it"
        # an editor's list is kept too, and their own change is in it at once
        theirs = lambda: {m["id"]: m.get("hidden") for m in req(B, "GET", "/api/meshes", headers=AUTH)[2]}  # noqa: E731
        assert theirs()[mid] == "a test" and theirs() == theirs()
        assert req(B, "POST", f"/api/meshes/{mid}/hide", {"why": None}, headers=AUTH)[0] == 200
        assert theirs()[mid] is None, "the editor's own change at once"
        soon(lambda: mid in mine(), "shown again to visitors")
        # the labelling page: open to load, its data and labels only for editors
        st, h, page = req(B, "GET", "/label")
        assert st == 200 and "Is it rock?" in (page if isinstance(page, str) else page.decode()), (st, h)
        assert req(B, "GET", "/api/labels")[0] == 403
        assert req(B, "POST", f"/api/meshes/{mid}/label", {"label": "rock"})[0] in (401, 403)
        assert req(B, "POST", f"/api/meshes/{mid}/label", {"label": "a rock"}, headers=AUTH)[0] == 400
        assert req(B, "POST", f"/api/meshes/{mid}/label", {"label": "card"}, headers=AUTH)[2] == {"id": mid, "label": "card"}
        listed = req(B, "GET", "/api/labels", headers=AUTH)[2]
        assert listed["labels"][0] == "rock" and next(m for m in listed["meshes"] if m["id"] == mid)["label"] == "card", listed
        assert req(B, "POST", f"/api/meshes/{mid}/label", {"label": None}, headers=AUTH)[0] == 200
        assert next(m for m in req(B, "GET", "/api/labels", headers=AUTH)[2]["meshes"] if m["id"] == mid)["label"] is None
        # a visitor's rating and comment: from anyone, as reports are; one each per browser, wherever from, replaced as changed
        rate = lambda body, ip="198.51.100.30", **h: req(B, "POST", f"/api/meshes/{mid}/rating", body, headers={"X-Real-IP": ip, **h})  # noqa: E731
        st, _, r = rate({"browser": "a" * 32, "rating": 1, "comment": "holes all over"})
        assert st == 200 and r["rating"] == {"mean": 1.0, "n": 1}, (st, r)
        assert rate({"browser": "a" * 32, "rating": 3, "comment": " better now "})[2]["rating"] == {"mean": 3.0, "n": 1}, "replaced"
        assert rate({"browser": "b" * 32, "rating": 2})[2]["rating"] == {"mean": 2.5, "n": 2}, "another browser"
        assert rate({"browser": "a" * 32, "rating": 1, "comment": "worse on my phone"}, ip="198.51.100.31")[2]["rating"] == \
            {"mean": 1.5, "n": 2}, "the same browser from another address: still its one"
        assert rate({"browser": "b" * 32, "rating": None, "comment": "  "})[2]["rating"] == {"mean": 1.0, "n": 1}, "taken back: gone"
        assert rate({"browser": "c" * 32, "comment": "only a comment"})[2]["rating"] == {"mean": 1.0, "n": 1}, "a comment isn't a rating"
        soon(lambda: next(m for m in req(B, "GET", "/api/meshes")[2] if m["id"] == mid)["rating"] == {"mean": 1.0, "n": 1},
             "the rating in the list once it's made again")
        with sqlite3.connect(tmp / "data" / "bouldermesh.sqlite") as con:
            kept = con.execute("SELECT browser, address, rating, comment FROM mesh_ratings WHERE mesh_id=? ORDER BY browser", (mid,)).fetchall()
        assert kept == [("a" * 32, "198.51.100.31", 1, "worse on my phone"), ("c" * 32, "198.51.100.30", None, "only a comment")], kept
        for bad in ({"browser": "a" * 32, "rating": 4}, {"browser": "a" * 32, "rating": True}, {"browser": "x", "rating": 1}, [1]):
            assert rate(bad)[0] == 400, bad
        assert req(B, "POST", "/api/meshes/0123456789ab/rating", {"browser": "a" * 32, "rating": 1})[0] == 404
        assert rate({"browser": "a" * 32, "rating": 1}, Origin="https://evil.example")[0] == 403
        out = subprocess.run([sys.executable, str(ROOT / "cli.py"), "mesh-ratings", "--data", str(tmp / "data")],
                             capture_output=True, text=True, check=True).stdout
        assert f"1.00  {mid} " in out and ": 0 good, 0 OK, 1 bad" in out and "(bad):\n    worse on my phone" in out and "only a comment" in out, out
        assert "198.51.100" not in out and "a" * 32 not in out, "not who"
        codes = [rate({"browser": "d" * 32, "rating": 2}, ip="198.51.100.40")[0] for _ in range(121)]
        assert codes[:120] == [200] * 120 and codes[120] == 429, "not too often from one address"
        assert req(B, "POST", "/api/mesh-views", view, headers={"Origin": "https://evil.example"})[0] == 403
        out = subprocess.run([sys.executable, str(ROOT / "cli.py"), "mesh-views", "--data", str(tmp / "data")],
                             capture_output=True, text=True, check=True).stdout
        assert f"{mid} " in out and "from random in 2.3 s" in out and "LEFT while loading after 12.3 s (page)" in out and "2 view(s) of 1 mesh(es); by how: random 1, other 1" in out, out
        # a scene splat beside it is listed and served; the page's policy lets the splat viewer's worker run
        (tmp / "data" / "meshes" / mid / "scene.splat").write_bytes(b"\0" * 64)
        soon(lambda: next(m for m in req(B, "GET", "/api/meshes")[2] if m["id"] == mid)["splat"] is True, "its splat listed")
        st, h, body = req(B, "GET", f"/meshes/{mid}/scene.splat")
        assert st == 200 and h["Content-Type"] == "application/octet-stream" and len(body) == 64 and "Content-Disposition" not in h, h
        assert "worker-src 'self' blob:" in csp and "media-src 'self' blob:" in csp and "'wasm-unsafe-eval'" in csp and "'unsafe-eval'" not in csp.replace("'wasm-unsafe-eval'", ""), csp
        assert req(B, "GET", f"/meshes/{mid}/evil.html")[0] == 404
        st, h, body = req(B, "GET", f"/meshes/{mid}/tex.png")
        assert st == 200 and h["Content-Type"] == "image/png" and body == PNG and h["Cache-Control"].startswith("public") and "Content-Disposition" not in h, h
        assert req(B, "GET", f"/meshes/{mid}/tex.png", headers={"If-Modified-Since": h["Last-Modified"]})[0] == 304
        # HEAD: a GET's headers without its body; a method the server hasn't got is a 501, not a dropped connection
        for path, length in ((f"/meshes/{mid}/tex.png", len(PNG)), ("/", None), ("/api/status", None)):
            out = raw_request(port, f"HEAD {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            head, _, body = out.partition(b"\r\n\r\n")
            got = int(re.search(rb"Content-Length: (\d+)", head)[1])
            assert head.startswith(b"HTTP/1.0 200") and body == b"" and got == (length or got) > 0, out[:400]
        out = raw_request(port, f"PUT / HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        assert out.startswith(b"HTTP/1.0 501"), out[:300]
        st, h, _ = req(B, "GET", f"/meshes/{mid}/cube.ply")
        assert st == 200 and h["Content-Type"] == "application/octet-stream" and "Content-Disposition" not in h, h
        (tmp / "data" / "meshes" / mid / "note.txt").write_text("hello")     # something else in the folder downloads as bytes
        st, h, _ = req(B, "GET", f"/meshes/{mid}/note.txt")
        assert st == 200 and h["Content-Type"] == "application/octet-stream" and "attachment" in h["Content-Disposition"], h
        assert req(B, "GET", f"/meshes/{mid}/note.txt", headers={"If-Modified-Since": h["Last-Modified"]})[0] == 200
        st, h, _ = req(B, "GET", "/static/index.html")
        assert st == 200 and h["Content-Type"].startswith("text/html"), h      # the site's own files, as themselves
        assert req(B, "GET", "/static/../backend/server.py")[0] in (403, 404)
        assert req(B, "DELETE", f"/api/meshes/{mid}", headers=AUTH)[0] == 200
        with sqlite3.connect(tmp / "data" / "bouldermesh.sqlite") as con:
            assert not con.execute("SELECT 1 FROM mesh_ratings WHERE mesh_id=?", (mid,)).fetchall(), "its ratings go with it"
    finally:
        out = srv.stop()
    assert "editing: with the token" in out and out.count("refused ") >= 7, out[-2000:]
    assert "refused PATCH /api/climbs/abc from 203.0.113.7" in out and '"HEAD / HTTP/1.0" 200' in out, out[-2000:]
    print("token site OK")


def read_only(tmp: Path) -> None:
    """READ_ONLY=1: nothing changes, token or not. READ_ONLY=auto without a token: the same."""
    for env in ({"READ_ONLY": "1", "EDIT_TOKEN": TOKEN}, {"READ_ONLY": "auto"}):
        srv = Server(tmp, **env)
        try:
            st, _, s = req(srv.url, "GET", "/api/status", headers=AUTH)
            assert s["editing"] == "none" and s["editor"] is False, s
            st, _, e = req(srv.url, "POST", "/api/projects", {"name": "x"}, headers=AUTH)
            assert st == 403 and "view-only" in e["error"], (st, e)
            assert req(srv.url, "DELETE", "/api/climbs/abc", headers=AUTH)[0] == 403
            assert req(srv.url, "POST", "/api/meshes/0123456789ab/rating", {"browser": "a" * 32, "rating": 1})[0] == 404, \
                "rating isn't changing the site: taken, here as there's no such mesh"
            assert req(srv.url, "GET", "/api/meshes")[0] == 200
            st, _, e = req(f"http://127.0.0.1:{srv.admin_port}", "POST", "/api/admin/actions/edit-pair", {})
            assert st == 400 and "no editing token" in e["error"], (st, e)
            assert req(srv.url, "POST", "/api/pair", {"code": "x" * 22})[0] == 400
        finally:
            out = srv.stop()
        assert "editing: none" in out, out[-1000:]
    srv = Server(tmp, ADMIN_SSH="tom@203.0.113.7", ADMIN_HOST="10.1.2.3")     # as before: open
    try:
        st, _, s = req(srv.url, "GET", "/api/status")
        assert s["editing"] == "open" and s["editor"] is True, s
        p = srv.admin_port
        assert (s["admin"]["url"], s["admin"]["lan"], s["admin"]["ssh"]) == \
            (f"http://10.1.2.3:{p}", True, f"ssh -N -L {p}:10.1.2.3:{p} tom@203.0.113.7"), "a LAN address, forwarded from elsewhere"
        assert req(srv.url, "POST", "/api/projects", {"name": "x"})[0] == 201
        assert req(srv.url, "POST", "/api/projects", {"name": "x"}, headers={"Origin": "https://evil.example"})[0] == 403
    finally:
        out = srv.stop()
    assert "editing: open" in out, out[-1000:]
    print("read-only and open OK")


def build(tmp: Path) -> None:
    """A build from deploy/build.sh says which it is, and remote machines run it unless the admin page names another."""
    own = "ghcr.io/someone/bouldermesh:abc1234"
    srv = Server(tmp, BOULDERMESH_COMMIT="abc1234", BOULDERMESH_IMAGE=own)
    admin = f"http://127.0.0.1:{srv.admin_port}"
    try:
        assert req(srv.url, "GET", "/api/status")[2]["version"] == "abc1234"
        st = req(admin, "GET", "/api/admin/state")[2]
        assert st["version"] == "abc1234" and st["own_image"] == own and st["worker_image"] == own, st
        st = req(admin, "POST", "/api/admin/settings", {"compute.image": "registry.example/other:1"})[2]
        assert st["worker_image"] == "registry.example/other:1" and st["own_image"] == own, st
        st = req(admin, "POST", "/api/admin/settings", {"compute.image": ""})[2]
        assert st["worker_image"] == own, st
    finally:
        out = srv.stop()
    assert "BoulderMesh abc1234 on" in out, out[-1000:]
    # the server's CPU build, whose machines run the same commit's GPU build
    srv = Server(tmp, BOULDERMESH_COMMIT="abc1234", BOULDERMESH_IMAGE=own, BOULDERMESH_WORKER_IMAGE=own + "-gpu")
    try:
        st = req(f"http://127.0.0.1:{srv.admin_port}", "GET", "/api/admin/state")[2]
        assert st["own_image"] == own and st["machines_image"] == st["worker_image"] == own + "-gpu", st
    finally:
        srv.stop()
    srv = Server(tmp)     # any other build
    try:
        st = req(f"http://127.0.0.1:{srv.admin_port}", "GET", "/api/admin/state")[2]
        assert st["version"] is None and st["own_image"] is None and st["worker_image"] == "", st
    finally:
        srv.stop()
    print("build OK")


def in_parts(tmp: Path) -> None:
    """A file too big for one request (Cloudflare's 100 MB) goes in parts, which a request then names: a mesh's, and a
    video's, which becomes a project's photos."""
    srv = Server(tmp, EDIT_TOKEN=TOKEN, READ_ONLY="auto", MAX_UPLOAD_MB="2")
    B = srv.url
    try:
        assert req(B, "POST", "/api/uploads", {"name": "x.ply", "size": 10})[0] == 401, "the token, as for any change"
        assert req(B, "POST", "/api/uploads", {"name": "x.ply", "size": 3 * 2**20}, headers=AUTH)[0] == 400, "over MAX_UPLOAD"
        st, _, up = req(B, "POST", "/api/uploads", {"name": "../big.ply", "size": len(PLY)}, headers=AUTH)
        assert st == 201 and up["part"] == 64 * 2**20, up
        uid = up["id"]
        assert req(B, "POST", f"/api/uploads/{uid}?offset=0", PLY[:50], headers=AUTH)[2]["received"] == 50
        st, _, e = req(B, "POST", f"/api/uploads/{uid}?offset=0", PLY[:50], headers=AUTH)     # sent twice
        assert st == 409 and e["received"] == 50, (st, e)
        assert req(B, "GET", f"/api/uploads/{uid}")[2] == {"name": "big.ply", "size": len(PLY), "received": 50}
        st, _, e = req(B, "POST", "/api/meshes", headers=AUTH, files=[], form={"uploads": uid})
        assert st == 400 and "only in part" in e["error"], (st, e)
        assert req(B, "POST", f"/api/uploads/{uid}?offset=50", PLY[50:] + b"extra", headers=AUTH)[0] == 400, "past its size"
        assert req(B, "POST", f"/api/uploads/{uid}?offset=50", PLY[50:], headers=AUTH)[2]["received"] == len(PLY)
        st, _, m = req(B, "POST", "/api/meshes", headers=AUTH, files=[("files", "tex.png", PNG)], form={"uploads": uid, "name": "parts"})
        assert st == 201 and m["filename"] == "big.ply" and m["name"] == "parts", m
        assert req(B, "GET", f"/meshes/{m['id']}/big.ply")[2] == PLY and req(B, "GET", f"/meshes/{m['id']}/tex.png")[2] == PNG
        assert req(B, "GET", f"/api/uploads/{uid}")[0] == 404, "used up"
        assert req(B, "POST", "/api/meshes", headers=AUTH, files=[], form={"uploads": uid})[0] == 400

        if shutil.which("ffmpeg"):
            video = tmp / "walk.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=4:size=320x240:rate=10",
                            "-pix_fmt", "yuv420p", str(video)], check=True)
            blob = video.read_bytes()
            pid = req(B, "POST", "/api/projects", {"name": "walk-around"}, headers=AUTH)[2]["id"]
            uid = req(B, "POST", "/api/uploads", {"name": "walk.mp4", "size": len(blob)}, headers=AUTH)[2]["id"]
            req(B, "POST", f"/api/uploads/{uid}?offset=0", blob, headers=AUTH)
            st, _, r = req(B, "POST", f"/api/projects/{pid}/photos", headers=AUTH, files=[("photos", "a.png", PNG), ("photos", "notes.txt", b"x")],
                           form={"uploads": uid})
            assert st == 200 and r == {"saved": ["a.png"], "videos": ["walk.mp4"]}, r
            for _ in range(60):
                proj = req(B, "GET", f"/api/projects/{pid}", headers=AUTH)[2]
                if not proj["videos_waiting"]:
                    break
                time.sleep(0.5)
            frames = [f for f in proj["photos"] if f.startswith("vid_")]
            assert not proj["videos_waiting"] and 4 <= len(frames) <= 16 and "a.png" in proj["photos"], proj
            assert "frame(s) added to the photos" in proj["log"], proj["log"][-500:]
        else:
            print("ffmpeg not installed: skipping the video upload")
    finally:
        srv.stop()
    print("uploads in parts OK")


def scene_hidden(tmp: Path) -> None:
    """A scene splat is learnt from all of a mesh's photos, so where textures aren't all shown, neither is it."""
    srv = Server(tmp, SITE_TEXTURES="none")
    try:
        st, _, up = req(srv.url, "POST", "/api/meshes", files=[("files", "cube.ply", PLY)])
        assert st == 201, up
        (tmp / "data" / "meshes" / up["id"] / "scene.splat").write_bytes(b"\0" * 32)
        assert next(m for m in req(srv.url, "GET", "/api/meshes")[2] if m["id"] == up["id"])["splat"] is False
        st, _, e = req(srv.url, "GET", f"/meshes/{up['id']}/scene.splat")
        assert st == 403 and "scene" in e["error"], (st, e)
    finally:
        srv.stop()
    print("hidden scene OK")


def fetcher() -> None:
    """Only http(s), and never a private, loopback or link-local address, however it's written."""
    def refused(url: str) -> bool:
        try:
            common.check_destination(url)
            return False
        except common.HttpError as e:
            assert e.status == 0, e
            return True
    common.ALLOW_PRIVATE = False
    for url in ("file:///etc/passwd", "ftp://example.com/x", "http://127.0.0.1/", "http://localhost:8470/api/status", "http://[::1]/",
                "http://10.0.0.5:36184/", "http://192.168.1.1/", "http://169.254.169.254/latest/meta-data/", "http://0.0.0.0/",
                "http://100.64.0.1/", "http://2130706433/"):
        assert refused(url), url
    assert not refused("https://www.mountainproject.com/route/105835104/midnight-lightning")
    assert not refused("https://no-such-host.invalid/x")      # left for the request to report
    common.ALLOW_PRIVATE = True
    assert not refused("http://127.0.0.1/") and refused("file:///etc/passwd")
    common.ALLOW_PRIVATE = False
    print("fetcher OK")


def links_site(tmp: Path) -> None:
    """Links to climbs, boulders and meshes: /c/<name> and /b/<name> as the server names them, aliases after a rename,
    the page's preview for each, a boulder's meshes to pick from, a deleted mesh's link, and each link's embed."""
    srv = Server(tmp, SITE_URL="https://rocks.example")
    B, port = srv.url, srv.port
    try:
        mids = [req(B, "POST", "/api/meshes", files=[("files", f"m{i}.ply", PLY)])[2]["id"] for i in range(3)]
        mandala, pigsty = '["California", "Bishop", "Buttermilks", "Mandala Boulder"]', '["California", "Joshua Tree", "The Pig Sty"]'
        climbs = [("c1", "The Mandala", "V12", "Mandala Boulder", mandala), ("c2", "Unnamed", "V2", "The Pig Sty", pigsty),
                  ("c3", "Unnamed", "V3", "The Pig Sty", pigsty), ("c4", "Seven Spanish Angels", "V5", "Mandala Boulder", mandala),
                  ("c5", "Mandala Sit", "V12", "Mandala Boulder", mandala)]
        with sqlite3.connect(tmp / "data" / "bouldermesh.sqlite") as con:
            for n, (cid, name, grade, boulder, path) in enumerate(climbs):
                con.execute("INSERT INTO climbs(id,source,source_id,url,name,kind,grade,boulder_name,area_path,data,created) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (cid, "test", cid, None, name, "boulder", grade, boulder, path, "{}", n))
            for mid, cid in zip(mids, ("c1", "c2", "c4")):
                con.execute("INSERT INTO mesh_links VALUES(?,?,NULL,?)", (mid, cid, time.time()))
        listed = lambda: {m["id"]: m for m in req(B, "GET", "/api/meshes")[2]}  # noqa: E731
        soon(lambda: [c["slug"] for c in listed()[mids[0]]["climbs"]] == ["the-mandala"], "its climbs' links")
        listed = listed()
        assert listed[mids[0]]["boulder_link"] == {"slug": "mandala-boulder", "name": "Mandala Boulder", "meshes": 2, "old": 0}, listed[mids[0]]
        assert listed[mids[1]]["boulder_link"]["meshes"] == 1 and listed[mids[1]]["climbs"][0]["slug"] == "unnamed"
        assert req(B, "GET", "/api/links/c/unnamed-the-pig-sty")[2]["id"] == "c3", "the second gets its boulder's name added"
        same = req(B, "GET", "/api/links/c/unnamed")[2]["same"]
        assert same == [{"slug": "unnamed-the-pig-sty", "name": "Unnamed", "grade": "V3", "boulder": "The Pig Sty"}], same

        # each link's page: its title and preview; another spelling redirects; one that's no one's is a 404
        st, h, page = req(B, "GET", "/c/the-mandala")
        assert st == 200 and b'<meta property="og:title" content="The Mandala V12">' in page and \
            b'<link rel="canonical" href="https://rocks.example/c/the-mandala">' in page and b"<title>The Mandala V12 \xc2\xb7 boulderme.sh</title>" in page, page[:1500]
        assert h["Cache-Control"] == "no-cache, no-transform" and "Content-Security-Policy" in h, h
        out = raw_request(port, f"GET /c/The-Mandala HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        assert out.startswith(b"HTTP/1.0 301") and b"Location: /c/the-mandala\r\n" in out, out[:300]
        st, _, page = req(B, "GET", "/c/nobody-at-all")
        assert st == 404 and b'name="robots" content="noindex"' in page, st
        # a climb's id (the page's new tab of its details): on to its link, the query kept
        with sqlite3.connect(tmp / "data" / "bouldermesh.sqlite") as con:
            con.execute("INSERT INTO climbs(id,source,source_id,url,name,kind,grade,boulder_name,area_path,data,created) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?)", ("abcdef012345", "test", "c9", None, "Lone Arete", "boulder", "V1",
                                                          "Lone Boulder", '["Nevada", "Lone Boulder"]', "{}", 9))
        out = raw_request(port, f"GET /c/abcdef012345?details HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        assert out.startswith(b"HTTP/1.0 301") and b"Location: /c/lone-arete?details\r\n" in out, out[:300]
        assert req(B, "GET", "/c/fedcba543210")[0] == 404, "an id that's no climb's"
        st, _, page = req(B, "GET", "/b/mandala-boulder")
        assert st == 200 and b"Mandala Boulder in 3D \xc2\xb7 Buttermilks, Bishop \xc2\xb7 2 meshes." in page, page[:1500]
        assert req(B, "GET", f"/m/{mids[1]}")[0] == 200 and req(B, "GET", "/m/0123456789ab")[0] == 404

        # each link's embed, for another site's page to frame: only it may be framed, by any site; the mesh's picture
        # (none drawn yet) with a button to view it, which loads the page's module script, only named till then; its
        # title and the site's button open the link here; the same preview, but no address of its own, not indexed
        st, h, page = req(B, "GET", "/embed/c/the-mandala")
        csp = h["Content-Security-Policy"]
        assert st == 200 and "frame-ancestors *" in csp and "'none'" not in csp.split("frame-ancestors")[1] and "X-Frame-Options" not in h, (st, h)
        assert page.count(b'<body class="embed">\n<div id="embed"><button id="eplay" type="button" aria-label="View The Mandala V12 in 3D">'
                          b'<span class="go">') == 1 and b"<img" not in page.split(b'id="eplay"')[1].split(b"</button>")[0], page[-3000:]
        assert re.search(rb'<meta name="bm-app" content="/static/app\.[0-9a-f]{16}\.js">', page) and b'<script type="module"' not in page
        assert b'<a id="etitle" href="/c/the-mandala" target="_blank" rel="noopener" title="Open it on boulderme.sh">The Mandala V12' \
            b"<small>Mandala Boulder, Buttermilks, Bishop</small></a>" in page and b'id="esite" href="/c/the-mandala"' in page, page[:3000]
        assert b'<meta property="og:title" content="The Mandala V12">' in page and b"canonical" not in page and b"og:url" not in page \
            and b'name="robots" content="noindex"' in page
        st, h, page = req(B, "GET", "/c/the-mandala")
        assert h["X-Frame-Options"] == "DENY" and "frame-ancestors 'none'" in h["Content-Security-Policy"] and b'class="embed"' not in page
        out = raw_request(port, f"GET /embed/c/The-Mandala?x=1 HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        assert out.startswith(b"HTTP/1.0 301") and b"Location: /embed/c/the-mandala?x=1\r\n" in out, out[:300]
        st, h, page = req(B, "GET", f'/embed/m/{mids[0]}?from=x%22onclick%3D')
        assert st == 200 and f'href="/m/{mids[0]}"'.encode() in page and b"from=x" not in page, "a from that isn't a name: left off"
        assert f'href="/m/{mids[0]}?from=the-mandala"'.encode() in req(B, "GET", f"/embed/m/{mids[0]}?from=the-mandala")[2]
        st, h, page = req(B, "GET", "/embed/c/unnamed-the-pig-sty")
        assert st == 200 and b'<div id="eplay" class="none"><span class="go">No mesh of it yet</span></div>' in page, "a climb with no mesh"
        for bad in ("/embed/c/nobody-at-all", "/embed/m/0123456789ab", f"/embed/m/{mids[1]}+{mids[0]}"):
            st, h, page = req(B, "GET", bad)
            assert st == 404 and "X-Frame-Options" not in h and b'<div id="eplay" class="none"><span class="go">Not on boulderme.sh' in page \
                and b'id="esite" href="/"' in page, (bad, st)
        st, _, page = req(B, "GET", "/embed/b/mandala-boulder")
        assert st == 200 and b"<small>Buttermilks, Bishop</small>" in page and b'href="/b/mandala-boulder"' in page, page[:3000]

        # two compared (an editor's page), and an A/B test's runs for it: only to editors, and only runs that made a mesh
        st, _, page = req(B, "GET", f"/m/{mids[1]}+{mids[2]}")
        assert st == 200 and b"<title>Two meshes compared" in page and b'name="robots" content="noindex"' in page, page[:800]
        ab = tmp / "data" / "abtests" / "20261123-112337-cf58448c395a"
        (ab / "out" / "3.9.1").mkdir(parents=True)
        (ab / "out" / "3.9.1" / "mesh.glb").write_bytes(TRIANGLE_GLB)
        (ab / "request.json").write_text(json.dumps({"project": "cf58448c395a", "why": "x", "order": ["3.9.1", "4.2.1"]}))
        st, _, t = req(B, "GET", f"/api/abtests/{ab.name}", headers=AUTH)
        assert st == 200 and t["made"] == ["3.9.1"] and t["name"] == "cf58448c395a", t
        # each simplified by the server first (here, a triangle: packed as it is), asked again until it's made
        key = f"ab-{ab.name}-3.9.1"
        for _ in range(100):
            st, _, got = req(B, "GET", f"/api/compare/{key}", headers=AUTH)
            if got.get("state") != "making":
                break
            time.sleep(0.2)
        assert st == 200 and got["state"] == "ready" and got["faces"] == got["source_faces"] == 1 and got["error"] == 0, got
        st, h, glb = req(B, "GET", f"/api/compare/{key}.glb", headers=AUTH)
        assert st == 200 and glb[:4] == b"glTF" and h["Cache-Control"] == "private, max-age=3600", (st, h)
        assert (tmp / "data" / "cache" / "compare" / f"{key}.glb").is_file()
        for bad in (f"ab-{ab.name}-4.2.1", "ab-..%2F..%2Fmeshes-3.9.1", mids[1]):    # no such run; no such test; a PLY
            assert req(B, "GET", f"/api/compare/{bad}", headers=AUTH)[0] == 404, bad

        # a boulder's meshes to pick from: most of its climbs first, and its climbs no mesh places
        b = req(B, "GET", "/api/links/b/mandala-boulder")[2]
        assert sorted(m["id"] for m in b["meshes"]) == sorted([mids[0], mids[2]]) and b["missing"] == [{"id": "c5", "why": None}], b
        assert {m["id"]: m["home"] for m in b["meshes"]} == {mids[0]: ["c1"], mids[2]: ["c4"]} and b["area"] == ["Bishop", "Buttermilks"], b

        # a rename: a new name, and the old one an alias of it
        assert req(B, "PATCH", "/api/climbs/c1", {"name": "The Mandala Direct"})[0] == 200
        assert req(B, "GET", "/api/links/c/the-mandala-direct")[2]["id"] == "c1", "a name it hasn't got yet is looked for at once"
        out = raw_request(port, f"GET /c/the-mandala?x=1 HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        assert out.startswith(b"HTTP/1.0 301") and b"Location: /c/the-mandala-direct?x=1\r\n" in out, out[:300]
        assert req(B, "GET", "/api/links/c/the-mandala")[2]["slug"] == "the-mandala-direct"

        # a mesh's picture, where one's been drawn as its texture is shown now: on its links' previews, and served as a
        # texture is; none here to draw more with, so none's asked for
        assert req(B, "GET", "/api/status")[2]["thumbs"] is False
        pic = tmp / "data" / "meshes" / mids[0]
        (pic / "thumb").mkdir()
        (pic / "thumb" / "large.jpg").write_bytes(b"\xff\xd8large")
        (pic / "thumb" / "small.jpg").write_bytes(b"\xff\xd8small")
        (pic / "thumb.json").write_text(json.dumps({"v": "abc123", "mode": "full", "key": "abc123", "pose": None}))
        st, h, body = req(B, "GET", f"/meshes/{mids[0]}/thumb.small.jpg?v=abc123")
        assert st == 200 and body == b"\xff\xd8small" and h["Cache-Control"] == "public, max-age=86400", (st, h)
        assert req(B, "GET", f"/meshes/{mids[0]}/thumb.jpg?v=old")[1]["Cache-Control"] == "no-cache"
        assert req(B, "GET", f"/api/meshes/{mids[0]}/thumb")[2] == {"thumb": {"v": "abc123", "hand": False}, "queued": False, "failed": None}
        soon(lambda: next(m for m in req(B, "GET", "/api/meshes")[2] if m["id"] == mids[0])["thumb"] == {"v": "abc123", "hand": False},
             "its picture listed")
        page = req(B, "GET", "/c/the-mandala-direct")[2]
        assert b'<meta property="og:image" content="https://rocks.example/meshes/' + mids[0].encode() + b'/thumb.jpg?v=abc123">' in page \
            and b'content="summary_large_image"' in page, page[:2000]
        assert f'<img src="/meshes/{mids[0]}/thumb.jpg?v=abc123" alt="">'.encode() in req(B, "GET", "/embed/c/the-mandala-direct")[2], \
            "its picture under the embed's button"
        (pic / "thumb.json").write_text(json.dumps({"v": "abc123", "mode": "hidden", "key": "abc123"}))
        assert req(B, "GET", f"/meshes/{mids[0]}/thumb.jpg")[0] == 404, "drawn when its texture was shown otherwise: not shown"
        assert b"og:image" not in req(B, "GET", "/c/the-mandala-direct")[2]
        assert req(B, "POST", f"/api/meshes/{mids[0]}/thumb", {"pose": None})[2] == {"queued": False}, "kept as where it opens, not drawn"

        # a mesh's link to its newest version (/m/<id>?newest): what rebuilt it, and so on; without ?newest, the one named
        with sqlite3.connect(tmp / "data" / "bouldermesh.sqlite") as con:
            con.execute("UPDATE meshes SET replaced_by=? WHERE id=?", (mids[0], mids[1]))
        assert req(B, "GET", f"/api/links/m/{mids[1]}?newest")[2]["id"] == mids[0]
        assert req(B, "GET", f"/api/links/m/{mids[1]}")[2]["id"] == mids[1] and req(B, "GET", f"/api/links/m/{mids[0]}?newest")[2]["id"] == mids[0]
        page = req(B, "GET", f"/m/{mids[1]}?newest")[2]
        assert f'content="https://rocks.example/m/{mids[1]}?newest"'.encode() in page and b"<title>The Mandala Direct" in page, page[:2000]
        with sqlite3.connect(tmp / "data" / "bouldermesh.sqlite") as con:
            con.execute("UPDATE meshes SET replaced_by=NULL WHERE id=?", (mids[1],))

        # a deleted mesh: what its link opens instead
        assert req(B, "DELETE", f"/api/meshes/{mids[2]}")[0] == 200
        g = req(B, "GET", f"/api/links/m/{mids[2]}")[2]["gone"]
        assert g["climbs"] == ["c4"] and g["boulder_slug"] == "mandala-boulder" and g["successor"] is None, g
        assert req(B, "GET", f"/m/{mids[2]}")[0] == 200 and req(B, "GET", "/api/links/m/0123456789ab")[0] == 404
        assert b'<button id="eplay"' in req(B, "GET", f"/embed/m/{mids[2]}")[2], "its embed opens what its link would"
    finally:
        srv.stop()
    print("links OK")


def soon(ok, what: str) -> None:
    """Wait for ok(): a change in the kept list of meshes, which others than its maker see once it's made again in the
    background (server._mesh_list_for())."""
    for _ in range(100):
        if ok():
            return
        time.sleep(0.1)
    raise AssertionError(what)


def slow_requests(tmp: Path) -> None:
    """The site's slow requests (here, with SLOW_REQUEST_SECONDS 0, every one) are kept for the daily summary: those of
    visitors, by path with ids left out, and how long after the start; editors' apart; not files'."""
    srv = Server(tmp, EDIT_TOKEN=TOKEN, READ_ONLY="auto", SLOW_REQUEST_SECONDS="0")
    B = srv.url
    try:
        req(B, "GET", "/api/meshes")
        req(B, "GET", "/api/jobs", headers=AUTH)
        req(B, "GET", "/meshes/0123456789ab/mesh.glb")
        req(B, "GET", "/m/0123456789ab")
        req(B, "POST", "/api/projects", {"name": "x"})
    finally:
        out = srv.stop()
    kept = [json.loads(x) for x in (tmp / "data" / "slow-requests.jsonl").read_text().splitlines()]
    paths = [(k["method"], k["path"], k["code"]) for k in kept]
    assert ("GET", "/api/meshes", 200) in paths and ("GET", "/m/<id>", 404) in paths and ("POST", "/api/projects", 401) in paths, paths
    assert not any(p.startswith(("/meshes/", "/api/jobs")) for _, p, _ in paths), "not files, nor editors'"
    assert all(isinstance(k["seconds"], float) and isinstance(k["uptime"], int) for k in kept) and "slow: GET /api/meshes took" in out, out[-2000:]
    editing = [json.loads(x) for x in (tmp / "data" / "slow-requests-editing.jsonl").read_text().splitlines()]
    assert [(k["method"], k["path"]) for k in editing] == [("GET", "/api/jobs")] and "slow (editing): GET /api/jobs took" in out, editing
    print("slow requests OK")


def feedback(tmp: Path) -> None:
    """The "?" tab's comments and bug reports, and its Donate button: from a visitor without the token, cleaned to plain
    text, refused when too long or not text, dropped when the hidden field is filled in, limited for one address, told to
    the phone through a stand-in for ntfy, and listed on the admin page; the button's address only an https one."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import feedback as feedback_mod

    assert feedback_mod.clean("a\x00b\x1b[31m\u202ec\u200b\ufeff \u00a0 d\ne\ud800") == "ab[31mc d e", "no controls, bidi or zero-width"
    assert feedback_mod.clean(" a \r\n\n\n\n\tb \u2028c ", lines=True) == "a\n\n b\nc"
    title, text = feedback_mod.note({"kind": "comment", "message": "x" * 4000, "contact": "me@example.org", "page": "/#m"})
    assert title == "BoulderMesh: a comment" and text == "x" * 600 + "…\n\nReach them: me@example.org\nPage: /#m", text

    sent: list[dict] = []

    class Ntfy(BaseHTTPRequestHandler):
        def do_POST(self):
            sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def do_GET(self):       # the reply topic, followed: nothing comes
            time.sleep(120)

        def log_message(self, *a):
            pass

    ntfy = ThreadingHTTPServer(("127.0.0.1", 0), Ntfy)
    ntfy.daemon_threads = True
    threading.Thread(target=ntfy.serve_forever, daemon=True).start()
    srv = Server(tmp, EDIT_TOKEN=TOKEN, READ_ONLY="auto", CLIENT_IP_HEADER="X-Real-IP", DONATE_URL="https://donate.example/tom")
    B, A, kept_in = srv.url, f"http://127.0.0.1:{srv.admin_port}", tmp / "data" / "feedback.jsonl"
    kept = lambda: [json.loads(x) for x in kept_in.read_text().splitlines()] if kept_in.exists() else []  # noqa: E731
    post = lambda body, ip, **h: req(B, "POST", "/api/feedback", body, headers={"X-Real-IP": ip, "User-Agent": "Test\x07Browser/1", **h})  # noqa: E731
    try:
        with sqlite3.connect(tmp / "data" / "bouldermesh.sqlite", timeout=30) as con:    # ntfy here, which the admin page wouldn't take (not https)
            con.executemany("INSERT OR REPLACE INTO settings VALUES(?,?)", [(k, json.dumps(v)) for k, v in {
                "notify.enabled": True, "notify.server": f"http://127.0.0.1:{ntfy.server_port}", "notify.topic": "bm-topic",
                "notify.reply_topic": "bm-replies"}.items()])
        con.close()
        page = req(B, "GET", "/")[2]
        assert b'<button data-tab="help"' in page and b'<form id="fb"' in page and b'id="fb-website"' in page, "the ? tab and its form"
        assert req(B, "GET", "/api/status")[2]["donate_url"] == "https://donate.example/tom", "DONATE_URL starts the button's address"

        mid = req(B, "POST", "/api/meshes", headers=AUTH, files=[("files", "cube.ply", PLY)], form={"name": "A cube"})[2]["id"]
        assert b'id="vreport"' in page and b'id="hdonate"' in page, "the viewer's Report a problem button, and the header's Donate link"

        # from a visitor without the token: kept as plain text, as typed but for what can't be seen
        typed = "It\x00 broke\x07\r\n\r\n\r\n\r\n<script>alert(1)</script>\u202e \u200bend\tx"
        st, _, r = post({"kind": "bug", "message": typed, "contact": "  tom@example.org\nBcc: x ", "page": "/#mesh=abc", "website": "", "mesh": mid}, "198.51.100.40")
        assert st == 202 and r == {"kept": True}, (st, r)
        line = kept()[-1]
        assert line["kind"] == "bug" and line["message"] == "It broke\n\n<script>alert(1)</script> end x", line
        assert line["contact"] == "tom@example.org Bcc: x" and line["page"] == "/#mesh=abc" and line["editor"] is False and line["mesh"] == mid, line
        assert line["browser"] == "TestBrowser/1" and "198.51.100.40" not in kept_in.read_text(), "their browser, not their address"
        for _ in range(50):
            if any(n["title"] == "BoulderMesh: a bug report" for n in sent):
                break
            time.sleep(0.1)
        note = next(n for n in sent if n["title"] == "BoulderMesh: a bug report")
        assert note["topic"] == "bm-topic" and note["message"] == "It broke\n\n<script>alert(1)</script> end x\n\nMesh: A cube (" + mid + ")\nReach them: tom@example.org Bcc: x\nPage: /#mesh=abc", note
        assert "markdown" not in note and "actions" not in note and "click" not in note, "plain text, nothing to tap through to"
        st, _, _ = post({"message": "from an editor", "page": "https://evil.example/", "mesh": "0123456789ab"}, "198.51.100.41", **AUTH)
        line = kept()[-1]
        assert st == 202 and line["kind"] == "comment" and line["editor"] is True and "page" not in line and "contact" not in line, line
        assert "mesh" not in line and post({"message": "x", "mesh": "<b>"}, "198.51.100.41")[0] == 202 and "mesh" not in kept()[-1], "only a mesh there is"

        # refused: too long, empty once cleaned, not text, not the form's, from another site's page
        n = len(kept())
        for bad, code in (({"message": "x" * 4001}, 400), ({"message": "x", "contact": "c" * 201}, 400), ({"message": " \x00\u200b\n"}, 400),
                          ({"message": ["x"]}, 400), ({"message": "x", "kind": "spam"}, 400), ({"message": "x", "contact": 5}, 400), ({"message": "x", "mesh": 7}, 400), ({}, 400),
                          (b"[1]", 400), (b"{", 400), (b"x" * 40000, 413)):
            assert post(bad, "198.51.100.42")[0] == code, bad if isinstance(bad, dict) else bad[:20]
        assert post({"message": "x"}, "198.51.100.42", Origin="https://evil.example")[0] == 403
        assert post({"message": "é" * 4000}, "198.51.100.42")[0] == 202 and len(kept()) == n + 1, "as long as the form allows"

        # the hidden field, which only a bot fills in: answered the same, and dropped
        n = len(kept())
        assert post({"message": "buy things", "website": "https://spam.example"}, "198.51.100.43")[:3:2] == (202, {"kept": True})
        assert len(kept()) == n, "not kept"

        # at most 5 an hour from one address
        codes = [post({"message": f"again {i}"}, "198.51.100.44")[0] for i in range(6)]
        assert codes == [202] * 5 + [429] and len(kept()) == n + 5, codes
        assert post({"message": "someone else"}, "198.51.100.45")[0] == 202, "others still can"

        # the admin page lists them, newest first, and takes the Donate button's address only as https
        st, _, state = req(A, "GET", "/api/admin/state")
        assert state["feedback"]["count"] == len(kept()) and state["feedback"]["recent"][0]["message"] == "someone else", state["feedback"]
        for bad in ("javascript:alert(1)", "http://donate.example", "https://x.example/\"><script>", "https://a b.example"):
            assert req(A, "POST", "/api/admin/settings", {"site.donate_url": bad})[0] == 400, bad
        assert req(B, "GET", "/api/status")[2]["donate_url"] == "https://donate.example/tom"
        assert req(A, "POST", "/api/admin/settings", {"site.donate_url": ""})[0] == 200
        assert req(B, "GET", "/api/status")[2]["donate_url"] is None, "no button while it's empty"
        assert req(A, "POST", "/api/admin/settings", {"notify.feedback": False})[0] == 200
        before = len(sent)
        assert post({"message": "not told"}, "198.51.100.46")[0] == 202
        time.sleep(0.5)
        assert len(sent) == before, "kept, but the phone isn't told with notify.feedback off"
    finally:
        out = srv.stop()
        ntfy.shutdown()
    assert "a visitor's bug report: 'It broke\\n\\n<script>" in out and "hidden field filled in: dropped" in out, out[-2000:]
    print("feedback OK")


def cut_short(tmp: Path) -> None:
    """An upload cut off part-way (cancelled, a tab closed) is refused, not kept as if it were whole."""
    srv = Server(tmp, EDIT_TOKEN=TOKEN, READ_ONLY="auto")
    try:
        bnd = "xyz"
        body = (f'--{bnd}\r\nContent-Disposition: form-data; name="files"; filename="rock.ply"\r\n\r\n').encode() + PLY + f"\r\n--{bnd}--\r\n".encode()
        head = (f"POST /api/meshes HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {TOKEN}\r\n"
                f"Content-Type: multipart/form-data; boundary={bnd}\r\nContent-Length: {len(body) + 500}\r\n\r\n").encode()
        with socket.create_connection(("127.0.0.1", srv.port), timeout=10) as s:
            s.sendall(head + body)
            s.shutdown(socket.SHUT_WR)      # as a browser ends an upload it gave up on
            out = b""
            while chunk := s.recv(65536):
                out += chunk
        assert out.startswith(b"HTTP/1.0 400") or out.startswith(b"HTTP/1.1 400"), out[:200]
        assert b"cut short" in out and req(srv.url, "GET", "/api/meshes")[2] == [], out[-200:]
        assert req(srv.url, "POST", "/api/meshes", headers=AUTH, files=[("files", "rock.ply", PLY)])[0] == 201, "and one that came whole is kept"
    finally:
        srv.stop()
    print("uploads cut short OK")


def main() -> None:
    fetcher()
    with tempfile.TemporaryDirectory(prefix="bouldermesh-public-") as td:
        with_token(Path(td) / "a")
        read_only(Path(td) / "b")
        build(Path(td) / "c")
        in_parts(Path(td) / "d")
        scene_hidden(Path(td) / "e")
        slow_requests(Path(td) / "slow")
        links_site(Path(td) / "f")
        feedback(Path(td) / "g")
        cut_short(Path(td) / "h")
    print("ALL PUBLIC TESTS PASSED")


if __name__ == "__main__":
    main()
