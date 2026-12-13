#!/usr/bin/env python3
"""A climb's holds as a kit to print or machine, as the server does it (want_kit(), make_kit(), /api/meshes/<mesh>/holdkit,
/api/holdkits/<key>, /holdkits/<key>/<file>): a made-up rock with a set of beta, a check of how well the mesh shows its
holds, a kit of some of them made, read and downloaded, the same ask finding the same kit, a kit sent to be printed (the
printing service stood in for), and old kits deleted. No meshing. Under a minute."""
from __future__ import annotations

import io
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-holdkit-"))
os.environ["DATA_DIR"] = str(tmp)
for name in ("EDIT_TOKEN", "READ_ONLY", "SITE_URL", "SITE_HOST"):
    os.environ.pop(name, None)

import beta  # noqa: E402
import holdkit  # noqa: E402
import holdsolid  # noqa: E402
import server  # noqa: E402
from gym_fixture import wall, write_mesh  # noqa: E402

server.init_db()
ROCK = "cccc00000001"
spots = [{"seed": s, "at": at, "turn_deg": 40.0 * s} for s, at in zip(range(3), ((0.5, 0.5), (1.0, 0.9), (1.5, 1.4)))]
r = wall(spots, size=(2.0, 1.9), seed=7, noise_m=0.0005, step=0.004, overhang_deg=15.0, yaw_deg=-70.0, metres_per_unit=0.61, floor=False)
write_mesh(server.MESHES / ROCK, r)
server.q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", ROCK, "a rock", "mesh.glb", "test", 2.0, write=True)
fr = r["frame"]
holds = [{"id": f"h{i}", "p": [float(x) for x in (fr["o"] + h["at"][0] * fr["u"] + h["at"][1] * fr["v"] + 0.01 * fr["n"]) / 0.61], "role": role}
         for i, (h, role) in enumerate(zip(spots, ("start", "hand", "finish")))]
beta.save_sets(server.MESHES / ROCK, [{"id": "set1", "name": "The Made-up Traverse", "climb": None, "author": None, "created": 1.0, "updated": 1.0, "from": None, "holds": holds}])

# ---- nothing without the mesh's size, a set, or with what isn't an option ------------------------------------------------
try:
    server.want_kit(ROCK, {"set": "set1"}, None)
    raise AssertionError("a kit of a mesh whose size isn't known")
except ValueError as e:
    assert "size isn't known" in str(e)
(server.MESHES / ROCK / "scale.json").write_text(json.dumps({"status": "done", "metres_per_unit": 0.61, "low": 0.58, "high": 0.64, "method": "phone"}))
for bad in ({}, {"set": "nope"}, {"set": "set1", "video": "abcd1234"}, {"set": "set1", "holds": ["h9"]}, {"set": "set1", "holds": []},
            {"set": "set1", "options": {"how": "cast"}}, {"set": "set1", "options": {"smooth_mm": 400}}):
    try:
        server.want_kit(ROCK, bad, None)
        raise AssertionError(bad)
    except ValueError:
        pass
assert server._kits_wanted.empty() and not list(server.HOLDKITS.glob("*")) if server.HOLDKITS.is_dir() else True

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{httpd.server_address[1]}"


def get(path: str, raw: bool = False):
    with urllib.request.urlopen(B + path) as resp:
        return (resp.read(), resp.headers) if raw else json.loads(resp.read())


def post(path: str, body: dict):
    req = urllib.request.Request(B + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def refused(fn, code: int) -> str:
    try:
        fn()
    except urllib.error.HTTPError as e:
        assert e.code == code, e.code
        return json.loads(e.read()).get("error", "")
    raise AssertionError("not refused")


# ---- the owner's alone for now: not among what accounts may do
import re  # noqa: E402
for path in (f"/api/meshes/{ROCK}/holdkit", "/api/holdkits/" + "0" * 24 + "/order"):
    assert any(m == "POST" and re.fullmatch(r, path) for m, r in server.OWNER_ONLY) and not any(m == "POST" and re.fullmatch(r, path) for m, r in server.USER_MAY), path

# ---- a check: how well the mesh shows each hold, no files ---------------------------------------------------------------
K = f"/api/meshes/{ROCK}/holdkit"
stub = post(K, {"set": "set1", "check": True})
assert stub["status"] == "queued" and len(stub["id"]) == 24 and stub["check"] and "by" not in stub, stub
assert get(f"/api/holdkits/{stub['id']}")["status"] == "queued"
done = server.make_kit(server._kits_wanted.get_nowait())          # as kit_worker() would
look = get(f"/api/holdkits/{stub['id']}")
assert look["status"] == "done" and "zip_url" not in look and len(look["holds"]) == 3 and len(look["walls"]) == 1, look
assert abs(look["walls"][0]["overhang_deg"] - 15) < 2 and all(h["look"]["grade"] in ("fine", "soft") and "file" not in h for h in look["holds"])
assert look["scale_pct"] == round(50 * 0.06 / 0.61, 1) and look["name"] == "The Made-up Traverse"

# ---- a kit of two of its holds in wood: made, read, downloaded -------------------------------------------------------------
stub = post(K, {"set": "set1", "holds": ["h2", "h0"], "options": {"how": "wood", "smooth_mm": 8}})
key = stub["id"]
assert stub["status"] == "queued" and stub["how"] == "wood" and key != look["id"]
assert post(K, {"set": "set1", "holds": ["h0", "h2"], "options": {"how": "wood", "smooth_mm": 8.0}})["id"] == key and server._kits_wanted.qsize() == 1, "asked again: the same kit"
assert server.make_kit(server._kits_wanted.get_nowait())["status"] == "done"
kit = get(f"/api/holdkits/{key}")
assert kit["status"] == "done" and kit["options"]["smooth_mm"] == 8 and kit["zip_url"] == f"/holdkits/{key}/the-made-up-traverse-holds-wood.zip", kit
assert [(h["n"], h["role"], h["file"]) for h in kit["holds"]] == [(1, "start", "01-start.stl"), (3, "finish", "03-finish.stl")], kit["holds"]
assert all(h["watertight"] and h["fix"]["kind"] == "bolt" and h["url"] == f"/holdkits/{key}/{h['file']}" and "open" not in h and "V" not in h for h in kit["holds"])
assert kit["services"] == [], "no printing service without a public address to fetch from"
raw, headers = get(kit["zip_url"], raw=True)
assert "attachment" in headers["Content-Disposition"]
z = zipfile.ZipFile(io.BytesIO(raw))
assert sorted(z.namelist()) == ["01-start.stl", "03-finish.stl", "README.txt", "holds.json", "layout.svg"], z.namelist()
text = z.read("README.txt").decode()
assert "to machine in wood" in text and "HOW TO MACHINE THEM" in text and "01 start" in text and "Wall 1: 15 degrees overhanging" in text and "5% either way" in text, text
assert json.loads(z.read("holds.json"))["options"]["how"] == "wood" and z.read("layout.svg").startswith(b"<svg")
stl, _ = get(kit["holds"][0]["url"], raw=True)
(tmp / "one.stl").write_bytes(stl)
V, F = holdsolid.read_stl(tmp / "one.stl")
assert holdsolid.closed(F) and abs(holdsolid.volume_mm3(V, F) / 1000 - kit["holds"][0]["volume_cm3"]) < 0.5
assert post(K, {"set": "set1", "holds": ["h0", "h2"], "options": {"how": "wood", "smooth_mm": 8}})["status"] == "done" and server._kits_wanted.empty(), "asked again: there already"
for path in (f"/holdkits/{key}/status.json", f"/holdkits/{key}/ask.json", f"/holdkits/{key}/nope.stl", "/holdkits/" + "0" * 24 + "/01-start.stl", "/api/holdkits/" + "0" * 24):
    assert refused(lambda: get(path), 404) == "not found", path
assert "set" in refused(lambda: post(K, {}), 400) and refused(lambda: post(f"/api/meshes/{'0' * 12}/holdkit", {"set": "set1"}), 404)

# ---- a print: its settings file in the kit; a hold's beta moved makes another kit ------------------------------------------
stub = post(K, {"set": "set1", "holds": ["h1"]})
assert server.make_kit(server._kits_wanted.get_nowait())["status"] == "done"
printed = get(f"/api/holdkits/{stub['id']}")
z = zipfile.ZipFile(io.BytesIO(get(printed["zip_url"], raw=True)[0]))
assert "print-settings.ini" in z.namelist() and b"fill_density = 100%" in z.read("print-settings.ini") and "PETG" in z.read("README.txt").decode()
moved = [dict(h, p=[h["p"][0], h["p"][1] + 0.01, h["p"][2]]) if h["id"] == "h1" else h for h in holds]
beta.save_sets(server.MESHES / ROCK, [{"id": "set1", "name": "The Made-up Traverse", "climb": None, "author": None, "created": 1.0, "updated": 2.0, "from": None, "holds": moved}])
again = post(K, {"set": "set1", "holds": ["h1"]})
assert again["id"] != stub["id"] and again["status"] == "queued"
server._kits_wanted.get_nowait()

# ---- sent to be printed: the files' links given to the service, where the site has an address it can fetch them from --------
assert "public address" in refused(lambda: post(f"/api/holdkits/{printed['id']}/order", {"service": "craftcloud"}), 400)
server.SITE_URL = "https://rocks.example"
sent = []
holdkit.craftcloud = lambda urls: sent.append(urls) or "https://craftcloud3d.com/configuration/abc"
got = get(f"/api/holdkits/{printed['id']}")
assert [s["id"] for s in got["services"]] == ["craftcloud"] and got["holds"][0]["open"][0] == {"name": "OrcaSlicer", "url": f"orcaslicer://open?file=https://rocks.example/holdkits/{printed['id']}/02-hand.stl"}, got
assert post(f"/api/holdkits/{printed['id']}/order", {"service": "craftcloud"}) == {"url": "https://craftcloud3d.com/configuration/abc"}
assert sent == [[f"https://rocks.example/holdkits/{printed['id']}/02-hand.stl"]], sent
assert post(f"/api/holdkits/{key}/order", {"service": "craftcloud", "holds": [3]}) and sent[-1] == [f"https://rocks.example/holdkits/{key}/03-finish.stl"]
assert "service" in refused(lambda: post(f"/api/holdkits/{key}/order", {"service": "other"}), 400)
assert "no such kit" in refused(lambda: post(f"/api/holdkits/{look['id']}/order", {"service": "craftcloud"}), 400), "a check has nothing to send"
assert get(f"/api/holdkits/{key}")["services"] == [], "a wooden kit has no printing service"
server.SITE_URL = None

# ---- a kit that fails says why; kits nobody has read in a month are deleted -------------------------------------------------
(server.MESHES / ROCK / "scale.json").rename(server.MESHES / ROCK / "scale.json.away")
server._kits_wanted.put(again["id"])
assert "size isn't known" in server.make_kit(server._kits_wanted.get_nowait())["error"] and get(f"/api/holdkits/{again['id']}")["status"] == "failed"
(server.MESHES / ROCK / "scale.json.away").rename(server.MESHES / ROCK / "scale.json")
assert server.prune_kits() == 0
server._kit_say(key, read=time.time() - 31 * 86400, asked=time.time() - 40 * 86400)
assert server.prune_kits() == 1 and not (server.HOLDKITS / key).exists() and (server.HOLDKITS / printed["id"]).is_dir()
assert refused(lambda: get(f"/api/holdkits/{key}"), 404) == "not found"

print("ok")
