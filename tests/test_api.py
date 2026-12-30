"""End-to-end API test: starts the server on a free port with a temporary DATA_DIR, then exercises
climb import/manual/export, project -> reconstruct (demo mode) -> mesh auto-link, mesh links,
geojson, and a harvest job whose "web photos" are served by the server itself (no internet needed).

    python3 tests/test_api.py

Needs Pillow; uses OpenCV+numpy when present (realistic multi-view synthetic photos and the
view-graph verdict), otherwise falls back to simple images and the count-based verdict.
"""
from __future__ import annotations

import base64
import gzip
import io
import json
import os
import re
import socket
import sqlite3
import struct
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import glbpack  # noqa: E402
import pipeline  # noqa: E402

try:
    import cv2
    import numpy as np
    HAVE_CV = True
except ImportError:  # pragma: no cover
    HAVE_CV = False
from PIL import Image, ImageDraw  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


ADMIN = None    # the admin page's address


def admin_set(changes: dict) -> None:
    urllib.request.urlopen(urllib.request.Request(ADMIN + "/api/admin/settings", data=json.dumps(changes).encode(),
                                                  headers={"Content-Type": "application/json"}, method="POST")).read()


def status_of(url: str) -> int:
    try:
        with urllib.request.urlopen(url) as r:
            r.read()    # all of it: closing early breaks the server's pipe
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def cache_of(url: str) -> str:
    """The Cache-Control a file is sent with."""
    with urllib.request.urlopen(url) as r:
        r.read()
        return r.headers["Cache-Control"]



def thread_dump(srv, tmp) -> None:
    """SIGUSR1: what each of the server's threads is doing, written down in data/diagnostics, with py-spy's native frames
    where it's installed (it can attach, as the server allows it)."""
    import signal
    srv.send_signal(signal.SIGUSR1)
    diag, dumps = tmp / "data" / "diagnostics", []
    for _ in range(300):
        dumps = sorted(diag.glob("threads-*.txt")) if diag.is_dir() else []
        if dumps and "--- py-spy dump --native:" in dumps[-1].read_text():
            break
        time.sleep(0.2)
    assert dumps, "no thread dump"
    text = dumps[-1].read_text()
    assert "asked for (SIGUSR1)" in text and "--- python thread MainThread" in text, text[:600]
    native = text.split("--- py-spy dump --native:")[1]
    assert "isn't installed" in native or "Thread " in native, native[:400]
    print("thread dump on SIGUSR1 OK" + ("" if "isn't installed" in native else ", with native frames"))

def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="bouldermesh-test-"))
    passed = False
    port = free_port()
    B = f"http://127.0.0.1:{port}"
    global ADMIN
    admin_port = free_port()
    ADMIN = f"http://127.0.0.1:{admin_port}"
    env = dict(os.environ, DATA_DIR=str(tmp / "data"), PORT=str(port), HOST="127.0.0.1", HTTP_MIN_INTERVAL="0", ADMIN_PORT=str(admin_port),
               STOP_WAIT_MINUTES="0.2", HTTP_ALLOW_PRIVATE="1", TERRAIN_OFFLINE="1",
               YOUTUBE_OFFLINE="1", DOWNLOAD_AHEAD="0", RELEVANCE_SKIP="boulder")      # nothing asked of YouTube from here (hal's address is refused, and shouldn't ask)     # the "web photos" are fetched from this server itself; synthetic, so not judged by CLIP
    env.pop("HARVEST_DDG", None)
    srv =subprocess.Popen([sys.executable, str(ROOT / "backend" / "server.py")], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = None
    try:
        for _ in range(50):
            try:
                assert json.loads(urllib.request.urlopen(B + "/api/status", timeout=1).read())["started"]
                break
            except Exception:
                time.sleep(0.2)
        run(B, tmp)
        thread_dump(srv, tmp)
        srv.terminate()     # a stop, as Docker sends it: it says what it waited for, and exits cleanly
        out = srv.communicate(timeout=30)[0]
        assert srv.returncode == 0 and "stopping: " in out, (srv.returncode, out[-3000:])
        print("stopped:", [line for line in out.splitlines() if line.startswith("stopping: ")])
        passed = True
    finally:
        if srv.poll() is None:
            srv.terminate()
            try:
                out = srv.communicate(timeout=5)[0]
            except subprocess.TimeoutExpired:
                srv.kill()
        if "Traceback" in (out or ""):
            print("SERVER OUTPUT:\n", out)
        if passed:      # its data is half a GB, in /tmp (memory, on hal): kept only when it failed, to look at
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print(f"its data is kept in {tmp}")


def req(B, method, path, json_body=None, files=None, fields=None):
    data, headers = None, {}
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    if files is not None:
        bnd = uuid.uuid4().hex
        body = io.BytesIO()
        for k, v in (fields or {}).items():
            body.write(f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
        for name, fname, blob in files:
            body.write(f"--{bnd}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{fname}\"\r\n"
                       f"Content-Type: application/octet-stream\r\n\r\n".encode())
            body.write(blob)
            body.write(b"\r\n")
        body.write(f"--{bnd}--\r\n".encode())
        data = body.getvalue()
        headers["Content-Type"] = f"multipart/form-data; boundary={bnd}"
    r = urllib.request.Request(B + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def simple_img(seed, w=800, h=600) -> bytes:
    # textured like a photo: flat images are rejected as title cards
    im = Image.merge("RGB", [Image.effect_noise((w, h), 40 + seed % 7)] * 3)
    d = ImageDraw.Draw(im)
    for i in range(40):
        x = (seed * 37 + i * 53) % w
        y = (seed * 91 + i * 29) % h
        d.ellipse((x, y, x + 60, y + 40), fill=((i * 40) % 255, (seed * 20) % 255, 120))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return b.getvalue()


def synthetic_photo_set():
    """14 views of one textured surface (+1 re-encoded duplicate, +1 too-small image)."""
    if not HAVE_CV:
        views = [simple_img(i + 10) for i in range(14)]
        # re-encode, so harvest's content-hash filenames don't collapse it into views[0]
        b = io.BytesIO()
        Image.open(io.BytesIO(views[0])).save(b, "JPEG", quality=55)
        dup = b.getvalue()
        small = simple_img(99, 300, 225)
        return views, dup, small
    rng = np.random.default_rng(1)
    base = cv2.normalize(cv2.GaussianBlur((rng.random((1400, 1800)) * 255).astype(np.uint8), (0, 0), 2.5),
                         None, 0, 255, cv2.NORM_MINMAX)

    def view():
        ang = np.deg2rad(rng.uniform(-25, 25))
        sc = rng.uniform(0.6, 1.0)
        M = np.array([[sc * np.cos(ang), -sc * np.sin(ang), rng.uniform(0, 300)],
                      [sc * np.sin(ang), sc * np.cos(ang), rng.uniform(0, 200)],
                      [rng.uniform(-2e-4, 2e-4), rng.uniform(-2e-4, 2e-4), 1]])
        return cv2.imencode(".jpg", cv2.warpPerspective(base, M, (1200, 900), borderValue=128),
                            [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()
    views = [view() for _ in range(14)]
    dup = cv2.imencode(".jpg", cv2.imdecode(np.frombuffer(views[0], np.uint8), 0), [cv2.IMWRITE_JPEG_QUALITY, 55])[1].tobytes()
    small = cv2.imencode(".png", (rng.random((225, 300)) * 255).astype(np.uint8))[1].tobytes()
    return views, dup, small


def run(B: str, tmp: Path) -> None:
    st, s = req(B, "GET", "/api/status")
    assert st == 200
    print("status:", {k: s[k] for k in ("real_pipeline", "opencv", "pillow", "ytdlp")})
    assert s["env"]["HARVEST_DDG"] is True and "ddg" in s["harvest_sources"], s
    assert s["gpu"] in (True, False) and s["gpu_why"], s
    page = urllib.request.urlopen(B + "/", timeout=10).read().decode()     # the owner's Reload checks its build against this
    assert req(B, "GET", "/api/page-build")[1]["build"] == re.search(r"/static/app\.([0-9a-f]{16})\.js", page)[1]

    # --- manual climb (kaya link) ------------------------------------------------------------
    st, c = req(B, "POST", "/api/climbs/manual", {"name": "Test Problem", "grade": "V5", "boulder_name": "Test Boulder",
                                                   "lat": 37.74172, "lng": -119.60355,
                                                   "url": "https://kaya-app.kayaclimb.com/climb/test",
                                                   "video": "https://youtu.be/H2EeJEvxpJI"})
    assert st == 201, c
    cid = c["id"]
    assert c["source"] == "kaya" and c["coord_source"] == "manual", c

    st, e = req(B, "POST", "/api/climbs/import", {"url": "https://example.com/x"})
    assert st == 400 and "unsupported" in e["error"], e

    # --- project linked to climb -> upload -> reconstruct -> mesh auto-linked --------------
    st, p = req(B, "POST", "/api/projects", {"name": "test boulder photos", "climb_id": cid})
    pid = p["id"]
    st, r = req(B, "POST", f"/api/projects/{pid}/photos", files=[("photos", f"p{i}.jpg", simple_img(i)) for i in range(3)])
    assert len(r["saved"]) == 3
    st, r = req(B, "POST", f"/api/projects/{pid}/reconstruct")
    assert st == 202, r
    pr = wait_project(B, pid)
    assert pr["status"] == "done", pr["log"]
    assert pr["log"].rstrip().endswith("done") and (tmp / "data" / "projects" / pid / "job.log").exists(), pr["log"]
    st, meshes = req(B, "GET", "/api/meshes")
    m = meshes[0]
    assert m["lat"] == 37.74172 and m["climbs"][0]["id"] == cid, m
    assert abs(time.time() - m["created"]) < 600, m
    print("reconstructed mesh auto-linked:", m["name"], m["lat"], m["lng"])
    frame = {"id": 1, "jpeg_b64": base64.b64encode(simple_img(5, 640, 480)).decode(), "lens": {"fx": 500, "fy": 500, "cx": 320, "cy": 240, "w": 640, "h": 480}}
    st, r = req(B, "POST", f"/api/capture/locate/{m['id']}", {"frames": [frame]})     # lining up with no taps (locateapi.py)
    assert st == 409 and "no reconstruction" in r["error"], (st, r)     # a demo mesh keeps none
    assert req(B, "POST", "/api/capture/locate/abcdef123456", {"frames": [frame]})[0] == 404
    assert req(B, "POST", f"/api/capture/locate/{m['id']}", {"frames": []})[0] == 400
    print("locate: answers without a reconstruction OK")
    assert req(B, "GET", f"/api/capture/locate-pack/{m['id']}.bin")[0] == 409
    real = Path("/data/tom/bouldermesh-backups/current/data")       # hal's copy of the server's: a real reconstruction, if here
    if (real / "meshes/102cf17adbd0/reconstruction.tar.gz").is_file() and HAVE_CV:
        md, pdir = tmp / "data" / "meshes" / m["id"], tmp / "data" / "projects" / pid / "photos"
        rec_from = real / "projects" / json.loads((real / "meshes/102cf17adbd0/inputs.json").read_text())["project"] / "photos"
        shutil.copy(real / "meshes/102cf17adbd0/reconstruction.tar.gz", md)
        for f in rec_from.iterdir():
            shutil.copy(f, pdir)
        st, r = req(B, "GET", f"/api/capture/locate-pack/{m['id']}.bin")
        assert st == 503 and r["retry_s"] >= 5, (st, r)
        for _ in range(240):
            with urllib.request.urlopen(B + f"/api/capture/plan/{m['id']}") as resp:
                url = json.loads(resp.read())["locate_url"]
            if "?v=" in url:
                break
            time.sleep(0.5)
        with urllib.request.urlopen(B + url) as resp:
            assert resp.read(4) == b"BMLP" and "immutable" in resp.headers["Cache-Control"], resp.headers
        img = cv2.imread(str(rec_from / "yt_fcb9cabe_023.jpg"), cv2.IMREAD_GRAYSCALE)     # one of its own photos
        k = 1280 / max(img.shape)
        img = cv2.resize(img, None, fx=k, fy=k) if k < 1 else img
        lens = {"fx": 0.8 * img.shape[1], "fy": 0.8 * img.shape[1], "cx": img.shape[1] / 2, "cy": img.shape[0] / 2, "w": img.shape[1], "h": img.shape[0]}
        frame = {"id": 5, "jpeg_b64": base64.b64encode(cv2.imencode(".jpg", img)[1].tobytes()).decode(), "lens": lens}
        st, r = req(B, "POST", f"/api/capture/locate/{m['id']}", {"frames": [frame]})
        assert st == 200 and [a["id"] for a in r["located"]] == [5] and r["located"][0]["inliers"] > 50, (st, r)
        print(f"locate: a real reconstruction's pack made and fetched, a photo placed ({r['located'][0]['inliers']} inliers, {r['ms']} ms) OK")
        (md / "scale.json").write_text(json.dumps({"status": "done", "metres_per_unit": 0.7, "sd": 0.031, "method": "phone"}))
        with urllib.request.urlopen(B + f"/api/capture/plan/{m['id']}") as resp:
            fr = json.loads(resp.read())["frame"]
        assert (fr["metres_per_unit"], fr["scale_guessed"], fr["scale_sd"]) == (0.7, False, 0.031), fr     # how far off its size likely is
        for f in rec_from.iterdir():    # the project as it was, for what follows
            (pdir / f.name).unlink()
        for f in ("reconstruction.tar.gz", "locate.bin", "locate.json", "scale.json"):
            (md / f).unlink()
    t = m["timings"]      # how long it took, and where, kept with it
    assert t["where"] == "this server" and not t["remote"] and 0 <= t["wall"] < 600 and not t["from_log"], t
    assert (tmp / "data" / "meshes" / m["id"] / "timings.json").exists()
    assert m["sources"]["total"] == 3 and [s["source"] for s in m["sources"]["sources"]] == ["upload"], m["sources"]
    st, rec = req(B, "GET", f"/api/meshes/{m['id']}/sources")
    assert st == 200 and {p["file"] for p in rec["photos"]} == {f"p{i}.jpg" for i in range(3)}, rec
    assert m["replaced_by"] is None and req(B, "POST", f"/api/meshes/{m['id']}/make-current")[0] == 409, "not an older version"
    st, vids = req(B, "GET", "/api/videos")
    assert st == 200 and vids == [], vids
    assert req(B, "POST", "/api/campaigns/abcdef123456/harvest-again", {})[0] == 404
    assert req(B, "POST", "/api/campaigns/abcdef123456/rebuild", {"changed_only": True})[0] == 404
    assert req(B, "GET", f"/api/climbs/{cid}")[1]["videos_found"] == []
    st, b = req(B, "GET", f"/api/meshes/{m['id']}/beta")
    assert st == 200 and b["found"] is None and b["marked"] == {"holds": []} and m["beta"] is None, (b, m["beta"])
    assert m["marked"] == 0, m["marked"]
    st, jb = req(B, "GET", "/api/jobs")
    assert st == 200 and set(jb) == {"running", "queued", "area_climbs", "beta", "stopping"} and jb["stopping"] is None, jb
    assert jb["beta"] == {"running": None, "queued": 0, "youtube": None, "at": None, "mid": None, "runs": []}, jb["beta"]
    st, r = req(B, "POST", "/api/meshes/beta-all")
    assert (st, r) == (202, {"queued": 0}) or st == 501, (st, r)   # a demo mesh keeps no cameras; 501 without the pose model
    assert req(B, "POST", "/api/meshes/beta-stop") == (200, {"unqueued": 0})
    cli = subprocess.run([sys.executable, str(ROOT / "cli.py"), "jobs", "--server", B], capture_output=True, text=True, timeout=60)
    assert cli.returncode in (0, 1) and "restart" in cli.stdout, cli    # 1 if a job is still going
    # deploy.sh's questions: what a restart would cost, taking no new work meanwhile, and carrying on (from here only)
    run_cli = lambda *args: subprocess.run([sys.executable, str(ROOT / "cli.py"), *args, "--server", B], capture_output=True,  # noqa: E731
                                           text=True, timeout=120)
    chk = run_cli("deploy-check")
    assert chk.returncode in (0, 3) and ("restart" in chk.stdout), chk
    st, dep = req(B, "GET", "/api/deploy")
    assert st == 200 and dep["draining"] is False and isinstance(dep["items"], list), dep
    assert run_cli("deploy-drain").returncode == 0 and req(B, "GET", "/api/deploy")[1]["draining"] is True
    brief = run_cli("deploy-check", "--brief")
    assert (brief.returncode, brief.stdout) == (0, "nothing a restart would lose is in progress\n") or \
        (brief.returncode == 3 and brief.stdout.startswith("waiting for: ") and brief.stdout.count("\n") == 1), brief
    assert run_cli("deploy-drain", "--off").returncode == 0 and req(B, "GET", "/api/deploy")[1]["draining"] is False
    st, work = req(B, "GET", "/api/background")     # the owner's Jobs > Server: the admin page's Status bars
    assert st == 200 and isinstance(work["rows"], list) and isinstance(work["finished"], list) and work["at"], work
    st, bst = req(B, "POST", "/api/owner/beta", {})     # and its finding beta and bodies, with their settings
    assert st == 200 and "counts" in bst and "queued" in bst and "bodies.paused" in bst, bst
    assert req(B, "POST", "/api/owner/bodies", {"bodies.paused": True})[1]["bodies.paused"] is True
    assert req(B, "POST", "/api/owner/bodies", {"bodies.paused": False})[1]["bodies.paused"] is False
    assert req(B, "POST", "/api/owner/beta-stop", {})[1]["result"].startswith("stopped finding beta")
    st, fresh = req(B, "GET", f"/api/meshes/{m['id']}/fresh")      # the owner's viewer's Reload: what it shows, out of date
    assert st == 200 and fresh["v"] == m["v"] and fresh["replaced_by"] is None and fresh["beta"] == b["fresh"], (fresh, b)
    st, saved = req(B, "POST", f"/api/meshes/{m['id']}/holds", {"holds": [{"p": [0.1, 0.2, 0.3], "role": "start"}]})
    assert st == 200 and req(B, "GET", f"/api/meshes/{m['id']}/beta")[1]["marked"]["holds"] == saved["holds"], saved
    st, marked = req(B, "GET", f"/api/meshes/{m['id']}/fresh")
    assert st == 200 and marked["sets"] != fresh["sets"] and marked["beta"] == fresh["beta"], "holds marked since: told by their set's time"
    (one,) = req(B, "GET", f"/api/meshes/{m['id']}/beta")[1]["sets"]
    assert marked["sets"] == {one["id"]: one["updated"]}, ("its time as the page has it", marked, one)
    st, named = req(B, "PATCH", f"/api/meshes/{m['id']}/beta/sets/{one['id']}", {"name": "Another name"})
    assert st == 200 and named["updated"] > one["updated"], named
    now = req(B, "GET", f"/api/meshes/{m['id']}/fresh")[1]
    assert now["sets"] == {one["id"]: named["updated"]} and [now[k] for k in ("files", "cleanup", "beta")] == \
        [marked[k] for k in ("files", "cleanup", "beta")], (now, marked)
    again = [f for f in (tmp / "data" / "meshes" / m["id"]).glob("*.json") if f.name in ("holds.json", "betasets.json", "beta.json", "body.json")]
    assert again, "a beta file to write again"
    for f in again:      # written again as it was (a body tried again, failing)
        f.write_bytes(f.read_bytes()); os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 10**9))
    assert req(B, "GET", f"/api/meshes/{m['id']}/fresh")[1]["beta"] == marked["beta"], "the same bytes: its beta unchanged"
    assert req(B, "GET", "/api/meshes/abcdef123456/fresh")[0] == 404
    assert next(x for x in req(B, "GET", "/api/meshes")[1] if x["id"] == m["id"])["marked"] == 1, "counted in the list"
    assert req(B, "POST", f"/api/meshes/{m['id']}/holds", {"holds": [{"p": [0, 0, 0], "role": "jug"}]})[0] == 400
    assert req(B, "GET", "/api/meshes/abcdef123456/beta")[0] == 404
    assert m["scale"] is None, "a demo mesh keeps no cameras, so isn't sized"
    assert req(B, "POST", f"/api/meshes/{m['id']}/scale")[0] == 409 and req(B, "POST", "/api/meshes/abcdef123456/scale")[0] == 404
    assert req(B, "POST", "/api/meshes/scale-all", {}) == (202, {"queued": 0}), "nothing with cameras to size"
    assert req(B, "POST", f"/api/projects/{pid}/known-object", {"kind": "anvil"})[0] == 400
    assert req(B, "POST", f"/api/projects/{pid}/known-object", [1])[0] == 400
    st, r = req(B, "POST", f"/api/projects/{pid}/known-object", {"kind": "nalgene_wide_32"})
    assert st == 200 and r == {"known_object": {"kind": "nalgene_wide_32"}, "sizing": False}, r   # a demo mesh isn't sized
    assert req(B, "GET", f"/api/projects/{pid}")[1]["known_object"] == {"kind": "nalgene_wide_32"}
    assert req(B, "POST", f"/api/projects/{pid}/known-object", {})[1]["known_object"] is None
    assert req(B, "GET", f"/api/projects/{pid}")[1]["known_object"] is None
    assert "nalgene_wide_32" in req(B, "GET", "/api/status")[1]["known_objects"]

    st, cd = req(B, "GET", f"/api/climbs/{cid}")
    assert cd["meshes"][0]["id"] == m["id"] and cd["projects"][0]["id"] == pid
    assert cd["data"]["videos"][0]["url"].endswith("H2EeJEvxpJI")

    # --- upload mesh + links + patches + geojson ---------------------------------------------
    ply = tmp / "cube.ply"
    pipeline.write_ply(ply, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(255, 0, 0)] * 3, [(0, 1, 2)])
    atlas = io.BytesIO()
    Image.new("RGB", (3000, 1000), (200, 40, 40)).save(atlas, "PNG")
    mark_before = req(B, "GET", "/api/meshes/mark")[1]["mark"]
    st, up = req(B, "POST", "/api/meshes", files=[("files", "cube.ply", ply.read_bytes()), ("files", "atlas.png", atlas.getvalue())],
                 fields={"name": "uploaded", "climb_id": cid})
    assert req(B, "GET", "/api/meshes/mark")[1]["mark"] != mark_before, "a new mesh changes the mark the page checks for one"
    for ask, want, fmt in (("", (3000, 1000), "PNG"), ("?max=2048", (2048, 683), "JPEG"), ("?max=2048", (2048, 683), "JPEG"),   # again: from its copy
                           ("?max=4096", (3000, 1000), "JPEG"), ("?max=8192", (3000, 1000), "JPEG"),     # as a JPEG, however large
                           ("?max=7", (3000, 1000), "PNG"), ("?max=x", (3000, 1000), "PNG")):
        with urllib.request.urlopen(f"{B}/meshes/{up['id']}/atlas.png{ask}") as r:
            im = Image.open(io.BytesIO(r.read()))
        assert im.size == want and im.format == fmt, (ask, im.size, im.format)
    smaller = tmp / "data" / "meshes" / up["id"] / "smaller"
    assert sorted(f.name for f in smaller.iterdir()) == ["atlas-2048.jpg", "atlas-4096.jpg"], "the copy at its own size made once"
    assert cache_of(f"{B}/meshes/{up['id']}/atlas.png?max=2048") == cache_of(f"{B}/meshes/{up['id']}/atlas.png") == "public, max-age=86400"
    with urllib.request.urlopen(f"{B}/meshes/{up['id']}/cube.ply?max=2048") as r:
        assert r.read() == ply.read_bytes(), "only images get shrunk"
    assert st == 201, up
    st, meshes = req(B, "GET", "/api/meshes")
    um = next(x for x in meshes if x["id"] == up["id"])
    assert um["lat"] == 37.74172 and um["climbs"][0]["id"] == cid, um
    assert um["sources"] is None and req(B, "GET", f"/api/meshes/{up['id']}/sources")[0] == 404, "an upload's photos aren't known"
    assert req(B, "POST", f"/api/meshes/{up['id']}/scale")[0] == 409, "nor can it be sized from them"

    # --- what the admin page lets the site show ------------------------------------------------------
    assert um["texture"] == "full" and req(B, "GET", "/api/status")[1]["policy"] == {"textures": "all", "sources": "all"}
    admin_set({"site.textures": "none"})
    assert status_of(f"{B}/meshes/{up['id']}/atlas.png") == 403 and status_of(f"{B}/meshes/{up['id']}/atlas.png?max=2048") == 403
    assert next(x for x in req(B, "GET", "/api/meshes")[1] if x["id"] == up["id"])["texture"] == "hidden"
    admin_set({"site.textures": "permitted", "site.sources": "permitted"})
    assert status_of(f"{B}/meshes/{up['id']}/atlas.png") == 200, "an upload is the user's own"
    assert status_of(f"{B}/photos/{pid}/p0.jpg") == 200, "and so are their photos"
    assert req(B, "GET", f"/api/projects/{pid}")[1]["access"]["p0.jpg"]["show"] == "show"
    assert status_of(f"{B}/photos/{pid}/p0.jpg?thumb") == 200 and status_of(f"{B}/photos/{pid}/nope.jpg?thumb") == 404
    st, pg = req(B, "GET", f"/api/projects/{pid}/photo-groups")
    assert st == 200 and [g["source"] for g in pg["groups"]] == ["upload"] and len(pg["groups"][0]["photos"]) == 3, pg
    admin_set({"site.textures": "all", "site.sources": "all"})
    st, _ = req(B, "DELETE", f"/api/meshes/{up['id']}/links/{cid}")
    st, _ = req(B, "POST", f"/api/meshes/{up['id']}/links", {"climb_id": cid, "note": "west face"})
    assert st == 201
    st, pm = req(B, "PATCH", f"/api/meshes/{up['id']}", {"lat": 1.0, "lng": 2.0})
    assert pm["lat"] == 1.0
    st, pc = req(B, "PATCH", f"/api/climbs/{cid}", {"lat": 37.7, "lng": -119.6})
    assert pc["coord_source"] == "manual" and pc["lat"] == 37.7
    st, gj = req(B, "GET", "/api/geojson")
    layers = sorted(f["properties"]["layer"] for f in gj["features"])
    assert layers == ["climb", "mesh", "mesh"], layers

    # --- hiding a mesh's stray pieces: a main piece of 400 faces and a stray one of 2, in a GLB
    if HAVE_CV:
        def sheet(nx, ny, x0):
            P = [(x0 + i, float(j), 0.0) for i in range(nx + 1) for j in range(ny + 1)]
            corner = lambda i, j: i * (ny + 1) + j  # noqa: E731
            I = [v for i in range(nx) for j in range(ny) for v in (corner(i, j), corner(i + 1, j), corner(i, j + 1), corner(i + 1, j), corner(i + 1, j + 1), corner(i, j + 1))]
            return P, I
        P, I = sheet(20, 10, 0.0)
        P2, I2 = sheet(1, 1, 50.0)
        I = I + [v + len(P) for v in I2]
        P = P + P2
        pos, idx = np.array(P, "<f4"), np.array(I, "<u4")
        blob = pos.tobytes() + idx.tobytes()
        gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}], "buffers": [{"byteLength": len(blob)}],
                "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": pos.nbytes}, {"buffer": 0, "byteOffset": pos.nbytes, "byteLength": idx.nbytes}],
                "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3", "min": [0, 0, 0], "max": [51, 10, 0]},
                              {"bufferView": 1, "componentType": 5125, "count": idx.size, "type": "SCALAR"}],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}]}
        text = json.dumps(gltf).encode()
        text += b" " * (-len(text) % 4)
        pad = blob + b"\0" * (-len(blob) % 4)
        glb = struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(pad)) + struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(pad), 0x004E4942) + pad
        st, up = req(B, "POST", "/api/meshes", files=[("files", "my-rock.glb", glb)], fields={"name": "with a stray piece"})
        assert st == 201, up
        mid = up["id"]
        st, none = req(B, "GET", f"/api/meshes/{mid}/cleanup")
        assert st == 404, "uploads aren't cleaned up unless asked"
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup", {})
        assert st == 200 and [p["faces"] for p in rec["pieces"]] == [400, 2] and rec["removed"] == [1], rec
        st, listed = req(B, "GET", "/api/meshes")
        c = [m for m in listed if m["id"] == mid][0]["cleanup"]
        assert (c["pieces"], c["hidden"], c["hidden_faces"], c["faces"], c["edited"]) == (2, 1, 2, 402, False), c
        with urllib.request.urlopen(f"{B}/meshes/{mid}/cleanup_faces.bin") as r:
            assert len(r.read()) == 2 * 402
        assert status_of(f"{B}/meshes/{mid}/my-rock.glb?download=1&cleaned=1") == 403, "only by a link from /download"
        link = req(B, "GET", f"/api/meshes/{mid}/download?cleaned=1")[1]["url"]
        with urllib.request.urlopen(B + link) as r:
            cleaned = r.read()
            assert "mesh.cleaned.glb" in r.headers["Content-Disposition"] and r.headers["Cache-Control"] == "private, no-store", r.headers
        assert struct.unpack("<I", cleaned[8:12])[0] == len(cleaned), "its length, as its header says, with the copyright added"
        asset = json.loads(cleaned[20:20 + struct.unpack("<I", cleaned[12:16])[0]])["asset"]
        assert asset["copyright"].startswith(glbpack.COPYRIGHT), asset
        assert len(cleaned) - len(json.dumps(asset)) < len(glb), "the hidden piece left out"
        with urllib.request.urlopen(B + req(B, "GET", f"/api/meshes/{mid}/download")[1]["url"]) as r:
            whole = r.read()
        assert whole[-1000:] == glb[-1000:] and len(whole) > len(glb), "the mesh's binary as it is, after the new JSON"
        with urllib.request.urlopen(f"{B}/meshes/{mid}/my-rock.glb") as r:
            assert r.read() == glb, "the mesh's own file doesn't change"
        if glbpack.available():     # its packed copy, which the list says it has once it's made
            for _ in range(100):
                packed = next(m for m in req(B, "GET", "/api/meshes")[1] if m["id"] == mid)["pack"]
                if packed:
                    break
                time.sleep(0.1)
            assert packed and packed["full"] and packed["preview"] is None and packed["texture"] is None, packed
            with urllib.request.urlopen(f"{B}/meshes/{mid}/my-rock.glb?lod=full") as r:
                small = r.read()
            assert len(small) == packed["full"] and b"EXT_meshopt_compression" in small[:2000]
            with urllib.request.urlopen(f"{B}/meshes/{mid}/cleanup_faces.bin?lod=full") as r:
                order = np.frombuffer(r.read(), "<u2")
            with urllib.request.urlopen(f"{B}/meshes/{mid}/cleanup_faces.bin") as r:
                own = np.frombuffer(r.read(), "<u2")
            assert len(order) == 402 and (order == 1).sum() == 2 and np.array_equal(np.sort(order), np.sort(own)), "its pieces, in its order"
            assert status_of(f"{B}/meshes/{mid}/my-rock.glb?lod=preview") == 404, "too small for a preview"
            assert status_of(f"{B}/meshes/{mid}/my-rock.glb?lod=huge") == 400

            def packed_again(test):     # the admin page's preview size changed: made again, and shown as before meanwhile
                for _ in range(100):
                    now = next(m for m in req(B, "GET", "/api/meshes")[1] if m["id"] == mid)
                    assert now["pack"], "still shown packed while it's made again"
                    if test(now["pack"]):
                        return now
                    time.sleep(0.1)
                raise AssertionError(now)
            before = next(m for m in req(B, "GET", "/api/meshes")[1] if m["id"] == mid)["v"]
            admin_set({"viewer.preview_faces": 100})
            again = packed_again(lambda now: now["preview"])
            assert again["v"] != before and again["pack"]["full"] == packed["full"], (again, packed)
            assert cache_of(f"{B}/meshes/{mid}/cleanup_faces.bin?lod=preview&v={before}") == "no-cache", "not this version's"
            with urllib.request.urlopen(f"{B}/meshes/{mid}/cleanup_faces.bin?lod=preview&v={again['v']}") as r:
                preview = np.frombuffer(r.read(), "<u2")
                assert r.headers["Cache-Control"] == "public, max-age=31536000, immutable", r.headers["Cache-Control"]
            assert 50 <= len(preview) < 402 and set(preview.tolist()) <= {0, 1}, len(preview)
            assert status_of(f"{B}/meshes/{mid}/my-rock.glb?lod=preview&v={again['v']}") == 200
            admin_set({"viewer.preview_faces": 0})
            set_at = time.time()
            packed_again(lambda now: now["preview"] is None)
            assert status_of(f"{B}/meshes/{mid}/my-rock.glb?lod=preview") == 404, "no previews at all"
            for _ in range(200):        # counted in the background, again soon after a settings change or a pack
                with urllib.request.urlopen(ADMIN + "/api/admin/state") as r:
                    progress = json.load(r)["packing"]
                if progress["preview_faces"] == 0 and progress["counted_at"] > set_at and progress["done"] == progress["total"] >= 1:
                    break
                time.sleep(0.3)
            assert progress["available"] and progress["total"] == progress["done"] >= 1 and progress["preview_faces"] == 0, progress
            assert progress["left"] == 0 and progress["eta_seconds"] is None, progress
            print("packed copies OK")
        # --- a mesh's version: its files kept a year at an address with it, until anything it's sent changes
        version = lambda: next(m for m in req(B, "GET", "/api/meshes")[1] if m["id"] == mid)["v"]  # noqa: E731
        v1 = version()
        assert cache_of(f"{B}/meshes/{mid}/my-rock.glb?v={v1}") == "public, max-age=31536000, immutable"
        assert cache_of(f"{B}/meshes/{mid}/cleanup_faces.bin?v={v1}") == "public, max-age=31536000, immutable"
        assert cache_of(f"{B}/meshes/{mid}/my-rock.glb") == "public, max-age=3600", "without it, an hour"
        assert cache_of(f"{B}/meshes/{mid}/my-rock.glb?v=0123456789ab") == "no-cache", "another version's: not kept"
        st, _ = req(B, "PATCH", f"/api/meshes/{mid}/cleanup", {"removed": []})
        assert version() == v1, "which pieces are hidden comes from the API: its files stay as they were"
        st, _ = req(B, "DELETE", f"/api/meshes/{mid}/cleanup")
        v2 = version()
        assert v2 != v1 and cache_of(f"{B}/meshes/{mid}/my-rock.glb?v={v1}") == "no-cache", "its cleanup went"
        st, _ = req(B, "POST", f"/api/meshes/{mid}/cleanup", {})
        assert version() not in (v1, v2), "its pieces found again"
        # each change to it noted, and one put back from the admin page: the cleanup as it was then, itself noted
        def admin_call(name, body):
            r = urllib.request.Request(f"{ADMIN}/api/admin/actions/{name}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(r) as resp:
                return json.loads(resp.read())
        log = [c for c in admin_call("changes", {"mesh": mid})["changes"] if c["kind"] == "cleanup"]
        assert [c["what"].split(":")[0] for c in log][:3] == ["cleanup made again from the rule", "cleanup removed", "cleanup"], log
        admin_call("change-revert", {"id": log[1]["id"]})
        st, back = req(B, "GET", f"/api/meshes/{mid}/cleanup")
        assert st == 200 and not back.get("deleted") and back["removed"] == [], back
        assert admin_call("changes", {"mesh": mid})["changes"][0]["who"] == "the owner (admin page)"
        print("cleanup changes put back OK")
        print("mesh versions OK")
        # --- the meshes around one: this one 20 m north and 10 m east of the uploaded PLY's point
        assert req(B, "PATCH", f"/api/meshes/{um['id']}", {"lat": 34.0, "lng": -116.0})[0] == 200
        assert req(B, "PATCH", f"/api/meshes/{mid}", {"lat": 34.0 + 20 / 110574, "lng": -116.0 + 10 / (111320 * 0.8290376)})[0] == 200
        st, near = req(B, "GET", f"/api/meshes/{um['id']}/nearby?radius=50")
        assert st == 200 and [n["id"] for n in near["meshes"]] == [mid] and near["self"]["heading"] is None, near
        n = near["meshes"][0]
        assert abs(n["north_m"] - 20) < .1 and abs(n["east_m"] - 10) < .1 and abs(n["distance_m"] - 22.4) < .1 and n["v"], n
        assert req(B, "GET", f"/api/meshes/{um['id']}/nearby?radius=15")[1]["meshes"] == []
        for bad in ("2", "5000", "far"):
            assert req(B, "GET", f"/api/meshes/{um['id']}/nearby?radius={bad}")[0] == 400, bad
        assert req(B, "GET", "/api/meshes/000000000000/nearby")[0] == 404
        # which way it faces: turned by hand, and back
        st, h = req(B, "PATCH", f"/api/meshes/{mid}/heading", {"deg": 400})
        assert st == 200 and h["heading"] == {"deg": 40.0, "source": "edited", "detail": "turned by hand"}, h
        assert req(B, "GET", f"/api/meshes/{um['id']}/nearby?radius=50")[1]["meshes"][0]["heading"]["deg"] == 40.0
        assert req(B, "PATCH", f"/api/meshes/{mid}/heading", {"deg": "east"})[0] == 400
        st, h = req(B, "PATCH", f"/api/meshes/{mid}/heading", {"deg": None})
        assert st == 200 and h["heading"] is None and req(B, "GET", f"/api/meshes/{mid}/heading")[1]["heading"] is None, h
        st, ground = req(B, "GET", f"/api/meshes/{um['id']}/terrain?radius=50")
        assert st == 200 and ground["source"] is None and "no free elevation data" in ground["why"], ground   # TERRAIN_OFFLINE
        assert req(B, "GET", f"/api/meshes/{um['id']}/terrain?radius=far")[0] == 400 and req(B, "GET", "/api/meshes/000000000000/terrain")[0] == 404
        assert status_of(f"{B}/terrain/0123456789abcdef.bin") == 404
        with urllib.request.urlopen(ADMIN + "/api/admin/state") as r:
            state = json.load(r)
        sky = state["skyline"]
        assert state["settings"]["facing.skyline"] is True and sky["on"] and sky["found"] == 0 and sky["total"] >= 0, sky
        print("nearby and facing OK")
        st, bad = req(B, "PATCH", f"/api/meshes/{mid}/cleanup", {"removed": [0, 1]})
        assert st == 400 and "at least one" in bad["error"], bad
        st, rec = req(B, "PATCH", f"/api/meshes/{mid}/cleanup", {"removed": []})
        assert st == 200 and rec["removed"] == [], rec
        with urllib.request.urlopen(B + req(B, "GET", f"/api/meshes/{mid}/download?cleaned=1")[1]["url"]) as r:
            assert r.read() == whole, "nothing hidden: the original, marked"
        st, _ = req(B, "DELETE", f"/api/meshes/{mid}/cleanup")
        st, rec = req(B, "GET", f"/api/meshes/{mid}/cleanup")
        assert st == 200 and rec["deleted"], rec
        st, _ = req(B, "PATCH", f"/api/meshes/{mid}/cleanup", {"removed": [1]})
        assert st == 400
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup", {})
        assert st == 200 and rec["removed"] == [1] and rec["undo"] >= 1 and rec["v"], rec

        # --- edits by hand, with faces chosen in the viewer: a bit for each face of its copy, gzipped, in base64
        def bits(mask):
            return base64.b64encode(gzip.compress(np.packbits(np.asarray(mask, bool), bitorder="little").tobytes())).decode()
        steps = rec["undo"]
        fresh = lambda: req(B, "GET", f"/api/meshes/{mid}/fresh")[1]  # noqa: E731
        before = fresh()
        assert before["cleanup"] == rec["stamp"], "the owner's viewer's Reload: its cleanup as the page has it"
        cut = np.zeros(402, bool)
        cut[[(5 * 10 + j) * 2 + k for j in range(10) for k in (0, 1)]] = True     # down the sheet's sixth column
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup/edit", {"op": "cut", "faces": bits(cut), "count": 402})
        assert st == 200 and rec["made"] == 1 and [p["faces"] for p in rec["pieces"]] == [300, 2, 100] and rec["undo"] == steps + 1, rec
        assert rec["v"] == version(), "its version, for its files' new addresses"
        after = fresh()
        assert after["cleanup"] == rec["stamp"] != before["cleanup"] and after["files"] == before["files"], "a cut: told by its stamp alone"
        # with the side of its line the faces near it were on: the column it crossed goes with its side, not the bigger
        left = np.zeros(402, bool)
        left[:(6 * 10) * 2] = True
        assert req(B, "POST", f"/api/meshes/{mid}/cleanup/undo", {})[0] == 200
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup/edit", {"op": "cut", "faces": bits(cut), "count": 402,
                                                                    "left": bits(left), "right": bits(~left & (np.arange(402) < 400))})
        assert st == 200 and [p["faces"] for p in rec["pieces"]] == [280, 2, 120], rec["pieces"]
        assert req(B, "POST", f"/api/meshes/{mid}/cleanup/undo", {})[0] == 200
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup/edit", {"op": "cut", "faces": bits(cut), "count": 402})
        assert st == 200 and [p["faces"] for p in rec["pieces"]] == [300, 2, 100] and rec["undo"] == steps + 1, rec
        if glbpack.available():   # chosen in the order of the packed copy's faces: the piece just cut off, hidden
            for _ in range(100):
                if next(m for m in req(B, "GET", "/api/meshes")[1] if m["id"] == mid)["pack"]:
                    break
                time.sleep(0.1)
            with urllib.request.urlopen(f"{B}/meshes/{mid}/cleanup_faces.bin?lod=full&v={version()}") as r:
                order = np.frombuffer(r.read(), "<u2")
            assert len(order) == 402 and (order == 2).sum() == 100
            st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup/edit", {"op": "hide", "lod": "full", "faces": bits(order == 2), "count": 402})
            assert st == 200 and rec["made"] == 0 and rec["removed"] == [1, 2], rec
            st, bad = req(B, "POST", f"/api/meshes/{mid}/cleanup/edit", {"op": "hide", "lod": "preview", "faces": bits(order == 2), "count": 402})
            assert st == 400 and "full detail" in bad["error"], bad
            st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup/undo", {})
            assert st == 200 and rec["removed"] == [1], rec
        for body, why in (({"op": "cut", "faces": bits(cut), "count": 401}, "match"), ({"op": "cut", "faces": "%%", "count": 402}, "base64"),
                          ({"op": "slice", "faces": bits(cut), "count": 402}, "op"), ({"op": "hide", "faces": bits(np.ones(402)), "count": 402}, "at least one")):
            st, bad = req(B, "POST", f"/api/meshes/{mid}/cleanup/edit", body)
            assert st == 400 and why in bad["error"], (body, bad)
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup/undo", {})
        assert st == 200 and [p["faces"] for p in rec["pieces"]] == [400, 2] and rec["undo"] == steps, rec
        # or, drawn on a simplified copy, the stroke itself and the view, the faces chosen here from the mesh's own
        f = 1 / np.tan(np.radians(30))     # a camera 30 above (10, 5), looking down, at 200 x 200
        mat = np.array([[f, 0, 0, -10 * f], [0, f, 0, -5 * f], [0, 0, -1.0002, -30 * -1.0002 - 0.20002], [0, 0, -1, 30]])
        px = lambda x, y: [(f * (x - 10) / 30 + 1) * 100, (1 - f * (y - 5) / 30) * 100]  # noqa: E731
        drawn = {"points": [px(-1, -1), px(4, -1), px(4, 11), px(-1, 11)], "width": 200, "height": 200, "near": 0.1, "matrix": list(mat.T.ravel())}
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup/edit", {"op": "hide", "stroke": drawn, "behind": True})
        assert st == 200 and rec["chosen"] == 80 and rec["made"] == 1 and [p["faces"] for p in rec["pieces"]] == [320, 2, 80], rec
        st, bad = req(B, "POST", f"/api/meshes/{mid}/cleanup/edit", {"op": "hide", "behind": True, "stroke": {**drawn, "points": [px(-9, -9), px(-8, -9)]}})
        assert st == 400 and "No shown faces" in bad["error"], bad
        assert req(B, "POST", f"/api/meshes/{mid}/cleanup/undo", {})[0] == 200
        st, _ = req(B, "DELETE", f"/api/meshes/{mid}/cleanup")
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup/undo", {})
        assert st == 200 and rec["removed"] == [1] and not rec.get("deleted"), "removing it can be undone"
        assert req(B, "POST", "/api/meshes/000000000000/cleanup/undo", {})[0] == 404
        print("cleanup edits OK")

        # --- who is editing: a tab's first change claims the cleanup; another tab's changes are refused, saying so, until
        # it's let go; a change made on an old copy is refused; Undo takes back only one's own changes
        def tabbed(method, path, body, tab, base=None):
            headers = {"Content-Type": "application/json", "X-Edit-Tab": tab, **({"X-Cleanup-Base": base} if base is not None else {})}
            r = urllib.request.Request(B + path, data=json.dumps(body).encode(), headers=headers, method=method)
            try:
                with urllib.request.urlopen(r) as resp:
                    return resp.status, json.loads(resp.read() or b"{}")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")
        claim = f"/api/meshes/{mid}/cleanup/claim"
        st, rec = req(B, "POST", f"/api/meshes/{mid}/cleanup", {})
        assert st == 200 and rec["stamp"], rec
        stamp = rec["stamp"]
        assert tabbed("POST", claim, {"release": True}, "")[1]["claim"] is None, "the changes above, let go"
        assert tabbed("GET", claim, None, "a")[1]["claim"] is None, "opening the editor claims nothing"
        st, got = tabbed("PATCH", f"/api/meshes/{mid}/cleanup", {"removed": []}, "a", stamp)
        assert st == 200 and got["stamp"] != stamp, got
        st, seen = tabbed("GET", claim, None, "b")
        assert seen["claim"]["yours"] and not seen["claim"]["you"] and seen["stamp"] == got["stamp"], seen
        assert tabbed("GET", claim, None, "a")[1]["claim"]["you"]
        st, bad = tabbed("PATCH", f"/api/meshes/{mid}/cleanup", {"removed": [1]}, "b", got["stamp"])
        assert st == 409 and "another tab" in bad["error"] and bad["claim"]["yours"], bad
        assert tabbed("POST", f"/api/meshes/{mid}/cleanup/edit", {"op": "cut", "faces": bits(cut), "count": 402}, "b")[0] == 409
        assert tabbed("POST", claim, {"release": True}, "b")[1]["claim"]["name"], "only the claim's own tab lets it go"
        assert tabbed("POST", claim, {"release": True}, "a")[1]["claim"] is None
        st, bad = tabbed("PATCH", f"/api/meshes/{mid}/cleanup", {"removed": [1]}, "b", stamp)
        assert st == 409 and bad.get("stale"), "made on a copy older than the one here"
        st, rec = tabbed("PATCH", f"/api/meshes/{mid}/cleanup", {"removed": [1]}, "b", got["stamp"])
        assert st == 200 and rec["undo_by"] == "the owner" and rec["undo_mine"], rec
        assert tabbed("POST", claim, {"take": True}, "c")[1]["claim"]["you"], "the owner takes it over"
        assert tabbed("PATCH", f"/api/meshes/{mid}/cleanup", {"removed": []}, "b")[0] == 409
        tabbed("POST", claim, {"release": True}, "c")
        server_side = tmp / "data" / "meshes" / mid / "cleanup.undo"
        steps = sorted(server_side.glob("*.by"), key=lambda f: int(f.name[:-3]))
        steps[-1].write_text(json.dumps({"key": "account:someone", "name": "Alex"}))
        st, rec = req(B, "GET", f"/api/meshes/{mid}/cleanup")
        assert rec["undo_by"] == "Alex" and not rec["undo_mine"], rec
        st, bad = req(B, "POST", f"/api/meshes/{mid}/cleanup/undo", {})
        assert st == 409 and "Alex's" in bad["error"], bad
        steps[-1].unlink()
        assert req(B, "POST", f"/api/meshes/{mid}/cleanup/undo", {})[0] == 200, "who made it not known: anyone may"
        print("who is editing OK")
        st, _ = req(B, "DELETE", f"/api/meshes/{mid}")
        print("mesh cleanup routes OK")
    st, nomesh = req(B, "POST", "/api/meshes/000000000000/cleanup", {})
    assert st == 404, nomesh

    # --- mesh a whole area: the routes only, as starting one would read Mountain Project ------
    export = ('Route,Location,URL,"Avg Stars","Your Stars","Route Type",Rating,Pitches,Length,"Area Latitude","Area Longitude"\n'
              'One,"Rock > * Bouldering > Park",https://www.mountainproject.com/route/1/one,3.5,-1,Boulder,V1,,,34.0,-116.0\n'
              'Two,"Other > * Bouldering > Park",https://www.mountainproject.com/route/2/two,3.9,-1,Boulder,V2,,,34.0,-116.0\n')
    st, bad = req(B, "POST", "/api/campaigns", {"area": "Joshua Tree"})
    assert st == 400 and "Mountain Project area URL" in bad["error"], bad
    st, ca = req(B, "POST", "/api/campaigns", {"csv": export, "order": "rating", "start": False})
    assert st == 201 and ca["name"] == "Bouldering" and ca["status"] == "stopped" and ca["counts"] == {"pending": 2}, ca
    assert [i["name"] for i in ca["next"]] == ["Two", "One"], ca["next"]
    st, lst = req(B, "GET", "/api/campaigns")
    assert st == 200 and [c["id"] for c in lst] == [ca["id"]], lst
    st, stopped = req(B, "POST", f"/api/campaigns/{ca['id']}/stop", {"now": True})
    assert st == 200 and stopped["status"] == "stopped", stopped
    st, _ = req(B, "POST", "/api/campaigns/nothere0/start", {})
    assert st == 404, st
    st, none = req(B, "POST", f"/api/campaigns/{ca['id']}/retry", {})
    assert st == 200 and none["queued"] == 0 and none["status"] == "stopped", none
    st, _ = req(B, "POST", "/api/campaigns/nothere0/retry", {})
    assert st == 404, st
    st, _ = req(B, "POST", "/api/projects/0123456789ab/retry", {})
    assert st == 404, st
    st, _ = req(B, "DELETE", f"/api/campaigns/{ca['id']}")
    st, lst = req(B, "GET", "/api/campaigns")
    assert st == 200 and lst == [], lst

    # --- kaya export -------------------------------------------------------------------------
    csv_blob = b"Climb,Grade,Area,Latitude,Longitude,Beta\nThe Egg,V11,Index,47.82,-121.55,https://youtu.be/abcdefghijk\nNo Coords,V2,Index,,,\n"
    st, ke = req(B, "POST", "/api/climbs/kaya-export", files=[("file", "kaya.csv", csv_blob)])
    assert st == 201 and len(ke["imported"]) == 2, ke
    st, lst = req(B, "GET", "/api/climbs?q=egg")
    assert len(lst) == 1 and lst[0]["name"] == "The Egg"
    assert lst[0]["slug"] == "the-egg", "its link's name, for its card's Share, even just added"
    assert [c["name"] for c in req(B, "GET", "/api/climbs?q=" + urllib.parse.quote("index egg"))[1]] == ["The Egg"], "each word, anywhere"
    assert [c["name"] for c in req(B, "GET", "/api/climbs?q=" + urllib.parse.quote("problem test"))[1]] == ["Test Problem"]
    assert req(B, "GET", "/api/climbs?q=" + urllib.parse.quote("egg nowhere"))[1] == [], "every word has to match"
    assert [c["name"] for c in req(B, "GET", "/api/climbs?q=v11")[1]] == ["The Egg"], "grades too"
    every = [c["id"] for c in req(B, "GET", "/api/climbs")[1]]      # a page at a time, as the list is scrolled
    assert len(every) > 1 and [c["id"] for c in req(B, "GET", "/api/climbs?limit=1")[1]] == every[:1]
    assert [c["id"] for c in req(B, "GET", "/api/climbs?limit=1&offset=1")[1]] == every[1:2]
    assert req(B, "GET", "/api/climbs?limit=many")[0] == 400, "whole numbers only"
    made = lambda query: [(c["name"], c["kind"]) for c in req(B, "GET", f"/api/climbs?{query}")[1]]  # noqa: E731
    assert [n for n, _ in made("sort=grade")][:2] == ["The Egg", "Test Problem"], "hardest first"
    assert [n for n, _ in made("sort=grade&asc=1")][0] == "No Coords", made("sort=grade&asc=1")
    assert made("")[0][0] == "Test Problem", "the newest mesh first, those without one last"
    assert req(B, "GET", "/api/climbs?sort=height")[0] == 400
    n = req(B, "GET", "/api/climbs/count")[1]
    assert n["climbs"] == len(req(B, "GET", "/api/climbs")[1]) >= 3 and n["doubtful"] == 0, n
    many = [c for c in req(B, "GET", "/api/climbs")[1] if c["n_links"] + c["n_boulder"] > 1]
    assert n["multi"] == len(many) >= 1, (n, many)     # the reconstructed mesh, and the upload linked to it after
    first = req(B, "GET", "/api/climbs?multi=1")[1]
    assert {c["id"] for c in first[:len(many)]} == {c["id"] for c in many} and len(first) == n["climbs"], "picked out, not filtered"
    assert req(B, "GET", "/api/climbs?doubtful=1")[1] == [] and all(c["coords_doubt"] is None for c in req(B, "GET", "/api/climbs")[1])
    st, only = req(B, "GET", "/api/climbs?meshed=1")
    st, every = req(B, "GET", "/api/climbs")
    assert st == 200 and [c["id"] for c in only] == [cid] and len(every) > 1 and all(c["n_links"] for c in only), (only, len(every))
    # unmeshed=1: the rest (the Meshes tab's search lists them under its meshes), but no area's own row
    st, rest = req(B, "GET", "/api/climbs?unmeshed=1")
    assert st == 200 and {c["id"] for c in rest} == {c["id"] for c in every if c["kind"] != "area"} - {cid} and rest, (rest, len(every))
    assert [c["id"] for c in req(B, "GET", "/api/climbs?unmeshed=1&q=Test+Problem")[1]] == [], "the meshed one isn't found among them"

    # --- harvest: climb photos served by this very server stand in for web photos ------------
    views, dup, small = synthetic_photo_set()
    photos = [("photos", f"h{i}.jpg", v) for i, v in enumerate(views)] + [("photos", "dup.jpg", dup), ("photos", "tiny.png", small)]
    st, hp = req(B, "POST", "/api/projects", {"name": "photo host"})
    st, _ = req(B, "POST", f"/api/projects/{hp['id']}/photos", files=photos)
    con = sqlite3.connect(tmp / "data" / "bouldermesh.sqlite")
    data = json.loads(con.execute("SELECT data FROM climbs WHERE id=?", (cid,)).fetchone()[0])
    data["images"] = [{"url": f"{B}/photos/{hp['id']}/{f}", "kind": "image", "page": None, "title": f, "credit": None,
                       "license": "test", "width": None, "height": None, "source": "test"} for _, f, _ in photos]
    con.execute("UPDATE climbs SET data=? WHERE id=?", (json.dumps(data), cid))
    con.commit()
    con.close()
    st, hv = req(B, "POST", f"/api/climbs/{cid}/harvest", {"sources": ["climb", "google", "youtube"], "reconstruct": True})
    assert st == 202, hv
    pr = wait_project(B, hv["project_id"], timeout=300, until=("done", "failed"))     # "harvested" for a moment, before it's meshed
    assert pr["status"] == "done", pr["status"] + "\n" + pr["log"]
    assert "youtube search: skipped (YOUTUBE_OFFLINE is set)" in pr["log"], "nothing asked of YouTube from here"
    h = pr["harvest"]
    print("harvest:", h["images"], "images; verdict", h["diversity"]["verdict"], "unique", h["diversity"]["unique_images"])
    assert pr["progress"]["overall"] == 100 and {s["state"] for s in pr["progress"]["steps"]} == {"done"}, pr["progress"]
    assert [s["key"] for s in pr["progress"]["steps"]][:3] == ["find", "download", "video"], pr["progress"]
    assert all(s["frac"] == 1 for s in pr["progress"]["steps"]), pr["progress"]
    assert h["diversity"]["unique_images"] == 14, h["diversity"]
    if HAVE_CV:
        assert h["diversity"]["verdict"] == "good" and h["diversity"]["view_graph"]["largest_component"] >= 12, h["diversity"]
    # checking for new photos adds to that harvest, rather than making another
    st, again = req(B, "POST", f"/api/climbs/{cid}/harvest", {"sources": ["climb"], "reconstruct": False, "new_only": True})
    assert st == 202 and again["project_id"] == hv["project_id"], again
    pr2 = wait_project(B, hv["project_id"], timeout=300)
    assert "looking in every source again" in pr2["log"] and "found before: only the rest are downloaded" in pr2["log"], pr2["log"][-1500:]
    rej = sorted(p.name for p in (tmp / "data" / "projects" / hv["project_id"] / "rejected").iterdir())
    assert any(n.startswith("dup_") for n in rej) and any(n.startswith("small_") for n in rej), rej
    st, meshes = req(B, "GET", "/api/meshes")
    hm = [x for x in meshes if x["source"] == f"project:{hv['project_id']}"][0]
    assert hm["climbs"][0]["id"] == cid and hm["lat"] == 37.7, hm

    # --- deleting a mesh: an area's climb done with it is done with that climb's other current mesh, or none -----------
    con = sqlite3.connect(tmp / "data" / "bouldermesh.sqlite")
    leaf = '["Test", "A Boulder"]'
    con.execute("INSERT INTO climbs(id, source, source_id, url, name, area_path) VALUES('onboulder', 'test', 'ob', 'x', 'On it', ?)", (leaf,))
    con.execute("INSERT INTO meshes(id, name, source, boulder, created) VALUES('b0u1de4me5h0', 'A Boulder', 'project:x', ?, 1)", (leaf,))
    con.executemany("INSERT INTO campaign_items(campaign_id, source_id, climb_id, mesh_id, status) VALUES(?,?,?,?,'done')",
                    [("cdel", "1", cid, up["id"]), ("cdel", "2", "nosuchclimb", up["id"]), ("cdel", "3", "onboulder", up["id"])])
    con.commit()
    assert req(B, "DELETE", f"/api/meshes/{up['id']}")[0] == 200
    left = {r[0]: r[1:] for r in con.execute("SELECT source_id, mesh_id, note FROM campaign_items WHERE campaign_id='cdel'")}
    assert left == {"1": (hm["id"], f"its mesh was deleted: done with {hm['name']}"), "2": (None, "its mesh was deleted"),
                    "3": ("b0u1de4me5h0", "its mesh was deleted: done with A Boulder")}, left
    con.close()

    print("ALL API TESTS PASSED")


def wait_project(B, pid, timeout=60, until=("done", "failed", "harvested")):
    for _ in range(int(timeout * 2)):
        time.sleep(0.5)
        st, pr = req(B, "GET", f"/api/projects/{pid}")
        if pr["status"] in until:
            return pr
    raise TimeoutError(pid)


if __name__ == "__main__":
    main()
