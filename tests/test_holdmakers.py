#!/usr/bin/env python3
"""Hold makers' catalogue (holdmakers.py) and holds of one shape across gyms (holdshapes.py), with no network and no
CLIP: shops' pages and listings made up in their formats, a stand-in for CLIP's image model, made-up gym walls
(gym_fixture.py)."""
from __future__ import annotations

import html
import json
import shutil
import math
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import gymwall  # noqa: E402
import holdlib  # noqa: E402
import holdmakers  # noqa: E402
import holdshapes  # noqa: E402
from gym_fixture import front, wall  # noqa: E402

tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-holdmakers-"))

# ---- what a product is, from each kind of shop's page -----------------------------------------------------------------
assert holdmakers.holds_in("Holds: 2 Size: XL") == 2 and holdmakers.holds_in("<p>A set of five crimps</p>") == 5
assert holdmakers.holds_in("Contains 10 holds for steep walls") == 10 and holdmakers.holds_in("The Khan macro") is None
data = {"name": "Monkeys 360-1042", "manufacturer_name": "360HOLDS", "category": "holds",
        "features": [{"name": "Weight [g]:", "value": "1250"}, {"name": "Number of holds:", "value": "1 pc"}, {"name": "Grip:", "value": "for children"}],
        "images": [{"bySize": {"medium_default": {"url": "https://shop.example/1-medium_default/m.jpg"}}}]}
got = holdmakers.parse_product(f'<div data-product="{html.escape(json.dumps(data))}">')
assert got == {"name": "Monkeys 360-1042", "maker": "360HOLDS", "category": "holds", "pieces": 1, "weight_g": 1250.0, "grip": "for children", "size": None,
               "image_urls": ["https://shop.example/1-medium_default/m.jpg"]}, got
page = ('<html><head><title>Ignored</title><script type="application/ld+json">{"@type": "Product", "name": "Fats - Jug XL", "image": "https://x.example/a.jpg",'
        ' "brand": {"@type": "Brand", "name": "Rockcity"}}</script></head><body>Weight: 1.2 kg. A set of 3 jugs</body></html>')
got = holdmakers.parse_page(page, {"maker": None})
assert got["name"] == "Fats - Jug XL" and got["maker"] == "Rockcity" and got["image_urls"] == ["https://x.example/a.jpg"] and got["weight_g"] == 1200 and got["pieces"] == 3, got
# a turntable's photos (Flathold's): a few from all round it, not the next ones of the same side
spin = "".join(f'<img src="https://f.example/wp-content/uploads/030_01_{3193 + k}-1024x683.jpg">' for k in range(70))
got = holdmakers.parse_page(f"<title>030.01 Ravage XL</title>{spin}", {"maker": "Flathold", "image": r"https://f\.example/wp-content/uploads/[^\"' ]+?-1024x\d+\.jpg"})
assert got["name"] == "030.01 Ravage XL" and [u.split("_")[-1][:4] for u in got["image_urls"]] == ["3193", "3216", "3240"], got["image_urls"]
assert holdmakers.parse_page("<p>no product</p>", {}) is None
listing = {"products": [
    {"id": 1, "title": "Khan Macro 1.6 | ABS", "handle": "khan-16", "product_type": "Holds", "vendor": "Trango Holds", "tags": [], "body_html": "<p>1 hold, ABS</p>",
     "variants": [{"grams": 2996}], "images": [{"src": "https://cdn.shopify.com/a.jpg?v=1"}]},
    {"id": 2, "title": "Lever", "handle": "lever", "product_type": "Climbing Shoes", "vendor": "So iLL", "tags": ["grip"], "variants": [], "images": [{"src": "https://cdn.shopify.com/s.jpg"}]},
    {"id": 3, "title": "T25 screws - 5 x 120mm", "handle": "t25", "product_type": "Hardware", "vendor": "MULTI-BRAND", "tags": ["holds"], "variants": [], "images": [{"src": "x"}]},
    {"id": 4, "title": "VTF Molar Full Set", "handle": "molar", "product_type": "", "vendor": "", "tags": "macros", "body_html": "<p>The full set of 10 Molars.</p>",
     "variants": [], "images": [{"src": "https://cdn.shopify.com/m.png"}]},
    {"id": 5, "title": "Pinch with no picture", "handle": "p", "product_type": "Holds", "vendor": "X", "tags": [], "variants": [], "images": []}]}
got = holdmakers.shopify_products(listing, {"name": "Decoy", "base": "https://decoy.example"})
assert [(p["pid"], p["maker"], p["pieces"], p["weight_g"]) for p in got] == [("1", "Trango Holds", 1, 2996), ("4", "Decoy", 10, None)], got
assert got[0]["url"] == "https://decoy.example/products/khan-16" and got[0]["image_urls"] == ["https://cdn.shopify.com/a.jpg?v=1&width=400"]

# ---- a shop fetched: its listing, then its products' pictures; nothing fetched again while it's fresh -----------------


def picture(blobs_at: list[tuple[int, int, int]], size=(370, 420)) -> bytes:
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    for x, y, r in blobs_at:
        d.ellipse((x - r, y - r, x + r, y + r), fill=(200, 40, 40))
    out = tempfile.SpooledTemporaryFile()
    im.save(out, "JPEG")
    out.seek(0)
    return out.read()


asked: list[str] = []
pics = {"https://cdn.shopify.com/a.jpg?v=1&width=400": picture([(185, 210, 90)]), "https://cdn.shopify.com/m.png?width=400": picture([(90, 100, 40), (270, 100, 50), (180, 300, 60)])}


def fake_get(url: str) -> bytes:
    asked.append(url)
    if "products.json" in url:
        return json.dumps(listing if url.endswith("page=1") else {"products": []}).encode()
    return pics[url]


cat = tmp / "holdmakers"
was = holdmakers.SOURCES.get("test")
holdmakers.SOURCES["test"] = {"kind": "shopify", "name": "Test", "base": "https://decoy.example"}
got = holdmakers.crawl(cat, "test", log=lambda s: None, pause=0, get=fake_get, now=1000.0)
assert {k: got[k] for k in ("listed", "fetched", "failed", "refused", "stopped")} == {"listed": 2, "fetched": 2, "failed": 0, "refused": 0, "stopped": False}, got
rec = holdmakers.load(cat)
assert sorted(rec["products"]) == ["test-1", "test-4"] and rec["products"]["test-1"]["images"] == ["test-1_0.jpg"] and (cat / "images" / "test-4_0.jpg").is_file()
asked.clear()
assert holdmakers.crawl(cat, "test", log=lambda s: None, pause=0, get=fake_get, now=2000.0)["fetched"] == 0 and all("products.json" in u for u in asked)

h = holdmakers.health(cat)["test"]
assert h["listed"] == 2 and h["refused"] == 0 and not h["stopped"] and "note" not in h and h["ok_at"] == 2000.0, h

# links to products written relative to the page (Rockcity's), a colour's or size's of one product once
src = {"link": r"https://r\.example/catalog/[a-z0-9-]+/"}
assert holdmakers._links('<a href="/catalog/jug-a/"><a href="/catalog/jug-a/?sku=1&amp;color=Red"><a href="https://r.example/catalog/edge-b/">'
                         '<a href="/catalog/">', src, "https://r.example/catalog/") == ["https://r.example/catalog/edge-b/", "https://r.example/catalog/jug-a/"]

# ---- a shop that refuses us: said so (health(), for the admin page and a notification), and left alone a while -----------
import urllib.error  # noqa: E402


def refusing(code: int | None = None, challenge: bool = False, after: int = 0):
    n = [0]

    def get(url: str) -> bytes:
        n[0] += 1
        if "products.json" in url and url.endswith("page=1") and n[0] <= after + 1:
            return json.dumps(listing).encode()
        if "products.json" in url and not url.endswith("page=1"):
            return json.dumps({"products": []}).encode()
        if challenge:
            return b"<html><head><title>Verifying your connection...</title></head></html>"
        raise urllib.error.HTTPError(url, code, "no", {}, None)
    return get


waits: list[float] = []
for f in (cat / "images").glob("test-*"):
    f.unlink()
got = holdmakers.crawl(cat, "test", log=lambda s: None, pause=0, get=refusing(403), now=3000.0, wait=waits.append)
assert got["refused"] == 2 and got["why"] == {"HTTP 403": 2} and not got["stopped"] and "refused 2 request(s) (2 x HTTP 403)" in got["note"], got
assert holdmakers.health(cat)["test"]["ok_at"] == 2000.0 and not waits, "the last fetch with nothing wrong is kept"
got = holdmakers.crawl(cat, "test", log=lambda s: None, pause=0, get=refusing(429), now=4000.0, wait=waits.append)
assert got["why"] == {"HTTP 429": 2} and waits == [holdmakers.RETRY_429_S] * 2, (got, waits)
# a listing that's a browser check, five times over: stopped, asked again in a week not a month
cat2 = tmp / "holdmakers2"
holdmakers.SOURCES["test2"] = {"kind": "pages", "name": "Test2", "maker": "T", "start": [f"https://t.example/{i}" for i in range(9)], "link": r"https://t\.example/p/\d+"}
asked.clear()


def challenged(url: str) -> bytes:
    asked.append(url)
    return b'<html><head><title>Just a moment...</title><script src="/cdn-cgi/challenge-platform/x.js"></script></head></html>'


got = holdmakers.crawl(cat2, "test2", log=lambda s: None, pause=0, get=challenged, now=10_000.0)
assert got["stopped"] and got["refused"] == 5 and len(asked) == 5 and "refused us 5 times in a row (5 x a browser check)" in got["note"], (got, asked)
assert holdmakers.load(cat2)["fetched"]["test2"] == 10_000.0 - (holdmakers.REFETCH_DAYS / 2 - holdmakers.RETRY_REFUSED_DAYS) * 86400
# a shop listing far fewer than last time is said to (it may be hiding them)
holdmakers.SOURCES["test2"]["start"] = ["https://t.example/list"]
pages = {"https://t.example/list": "".join(f'<a href="https://t.example/p/{i}">' for i in range(10)).encode()}
pages.update({f"https://t.example/p/{i}": f'<title>Hold {i}</title><meta property="og:image" content="https://t.example/i{i}.jpg">'.encode() for i in range(10)})
pages.update({f"https://t.example/i{i}.jpg": picture([(185, 210, 90)]) for i in range(10)})
assert "note" not in holdmakers.crawl(cat2, "test2", log=lambda s: None, pause=0, get=pages.__getitem__, now=11_000.0)
pages["https://t.example/list"] = b'<a href="https://t.example/p/1">'
got = holdmakers.crawl(cat2, "test2", log=lambda s: None, pause=0, get=pages.__getitem__, now=12_000.0)
assert "lists only 1 products, 10 last time" in got["note"] and not got["refused"], got
holdmakers.SOURCES.pop("test2")
got = holdmakers.crawl(cat, "test", log=lambda s: None, pause=0, get=fake_get, now=5000.0)
assert "note" not in got and got["ok_at"] == 5000.0 and got["fetched"] == 2, got

# a studio photo's holds, one blob each; specks left out
im = Image.open(cat / "images" / "test-4_0.jpg")
boxes = holdmakers.blobs(im.convert("RGB"))
assert len(boxes) == 3 and all(abs((b[2] - b[0]) - 2 * r) < 8 for b, r in zip(boxes, (60, 50, 40))), boxes
assert len(holdmakers.blobs(Image.open(__import__("io").BytesIO(picture([(100, 100, 60), (300, 380, 3)]))))) == 1


# ---- matched, with a stand-in for CLIP: an image's "embedding" is its grey picture, small -----------------------------
class Model:
    def encode_image(self, x):
        return x


def prep(im):
    import torch
    return torch.tensor(np.asarray(im.convert("L").resize((16, 16)), np.float32).ravel() / 255.0 - 0.5)


clip = (Model(), prep, None, "cpu")
assert holdmakers.pieces(cat, clip, log=lambda s: None) == 2
P = holdmakers._load_pieces(cat)
assert sorted(P["product"].tolist()) == ["test-1", "test-4", "test-4", "test-4"] and P["E"].shape == (4, 256)
assert holdmakers.pieces(cat, clip, log=lambda s: None) == 2 and len(holdmakers._load_pieces(cat)["E"]) == 4, "photos embedded once"
assert holdmakers.to_embed(cat) == []
# the same on a machine (remote_job.py --task makers: the server's embed_makers()), in parts, a few crops a save
import contextlib  # noqa: E402
import io  # noqa: E402
import remote_job  # noqa: E402
cat3 = tmp / "holdmakers3"
(cat3 / "images").mkdir(parents=True)
shutil.copy(cat / holdmakers.FILE, cat3 / holdmakers.FILE)
todo = holdmakers.to_embed(cat3)
assert len(todo) == 2, todo
job = tmp / "makersjob"
(job / "photos").mkdir(parents=True)
for _, f in todo:
    shutil.copy(cat / "images" / f, job / "photos" / f)
(job / "task.json").write_text(json.dumps({"todo": todo}))
was = holdmakers.model, holdmakers.SAVE_EVERY, holdmakers.CHUNK
holdmakers.model, holdmakers.SAVE_EVERY, holdmakers.CHUNK = (lambda cache, log, device: clip), 1, 1
try:
    with contextlib.redirect_stdout(io.StringIO()) as said:
        assert remote_job.makers_task(job, False, lambda s: None) == 0
finally:
    holdmakers.model, holdmakers.SAVE_EVERY, holdmakers.CHUNK = was
result = json.loads(next(x for x in said.getvalue().splitlines() if x.startswith("@@result "))[9:])
assert result["pieces"] == 4 and result["photos"] == 2 and result["device"] == "cpu", result
with np.load(job / "out" / "pieces.npz") as z:
    holdmakers.add_pieces(cat3, z["E"][:1], list(z["product"][:1]), list(z["image"][:1]))     # one job's part back, then all
    holdmakers.add_pieces(cat3, z["E"], list(z["product"]), list(z["image"]))
P3 = holdmakers._load_pieces(cat3)
order = lambda P: sorted(zip(P["image"].tolist(), map(tuple, P["E"].round(5).tolist())))     # noqa: E731
assert order(P3) == order(holdmakers._load_pieces(cat)) and holdmakers.to_embed(cat3) == [], "a photo's pieces replace what it had"
# a gym photo of one big round hold, the ring round it: the big single hold first, then the set's round ones
photo = tmp / "photo.jpg"
Image.open(__import__("io").BytesIO(picture([(600, 400, 150)], size=(1200, 800)))).save(photo)
crops = holdmakers.crops([(photo, 0.5, 0.5, 160 / 1200)])
assert len(crops) == 1 and crops[0].size == (holdmakers.CROP_SIDE, holdmakers.CROP_SIDE) and crops[0].getpixel((0, 0)) == (255, 255, 255)
top = holdmakers.match(cat, clip, crops)
assert [t["product"] for t in top] == ["test-1", "test-4"] and top[0]["score"] > top[1]["score"] > 0.5, top
# a single hold far heavier than the hold's model would be isn't it (Khan: 3 kg; a hold of 0.1 litres: 110 g)
assert [t["product"] for t in holdmakers.match(cat, clip, crops, volume_m3=1e-4)] == ["test-4"]
assert [t["product"] for t in holdmakers.match(cat, clip, crops, volume_m3=2e-3)] == ["test-1", "test-4"]
assert [t["product"] for t in holdmakers.match(cat, clip, crops, volume_m3=0.01)] == ["test-4"], "nor one far lighter (its set's weight isn't known)"
assert holdmakers.match(cat, clip, []) == []
# a product that scores well with every hold is put behind one that scores well with this hold alone (CSLS)
Pr = {"E": np.eye(3, dtype=np.float32), "product": np.array(["hub", "a", "b"])}
cat_r = {"products": {k: {"id": k} for k in ("hub", "a", "b")}}
q = lambda *v: np.array([v], np.float32) / np.linalg.norm(v)    # noqa: E731
got = holdmakers.rank({"x": (q(0.8, 0.6, 0), None), "y": (q(0.8, 0, 0.6), None), "z": (q(0.9, 0.1, 0.1), None), "none": (np.zeros((0, 3)), None)}, Pr, cat_r)
assert got["x"][0]["product"] == "a" and got["y"][0]["product"] == "b" and got["x"][0]["score"] == 0.6 and got["none"] == [], got
# what's off a picture is white, not black; a blank piece (a grey backdrop) isn't one; a crop of bare wall is left out
sq = holdmakers._square(Image.new("RGB", (100, 100), (90, 90, 90)), (60, 60, 140, 140), 0)
assert sq.getpixel((5, 5)) == (90, 90, 90) and sq.getpixel((holdmakers.CROP_SIDE - 3,) * 2) == (255, 255, 255)
assert not holdmakers.inked(Image.new("RGB", (50, 50), (230, 230, 230))) and holdmakers.inked(sq)
Image.new("RGB", (400, 400), (120, 120, 120)).save(tmp / "bare.jpg")
assert holdmakers.crops([(tmp / "bare.jpg", 0.5, 0.5, 0.2), (photo, 0.5, 0.5, 160 / 1200)]) and len(holdmakers.crops([(tmp / "bare.jpg", 0.5, 0.5, 0.2)])) == 0
# a gym's holds' crops embedded on a machine as they are (remote_job.py --task makers, whole)
job2 = tmp / "makersjob2"
(job2 / "photos").mkdir(parents=True)
crops[0].save(job2 / "photos" / "g_h_0.png")
(job2 / "task.json").write_text(json.dumps({"todo": [["g:h", "g_h_0.png"]], "whole": True}))
was_model = holdmakers.model
holdmakers.model = lambda cache, log, device: clip
try:
    with contextlib.redirect_stdout(io.StringIO()):
        assert remote_job.makers_task(job2, False, lambda s: None) == 0
finally:
    holdmakers.model = was_model
with np.load(job2 / "out" / "pieces.npz") as z:
    assert z["product"].tolist() == ["g:h"] and str(z["model"]) == holdmakers.TAG and np.allclose(z["E"], holdmakers._embed(crops[:1], clip))
about = holdmakers.about(rec, "test-1")
assert about == {"id": "test-1", "maker": "Trango Holds", "name": "Khan Macro 1.6 | ABS", "url": "https://decoy.example/products/khan-16", "pieces": 1, "weight_g": 2996,
                 "image": "test-1_0.jpg"}, about
if was is None:
    holdmakers.SOURCES.pop("test")

# ---- the same holds in two gyms are one shape; what an editor says of one is said of the others ----------------------
rng = np.random.default_rng(3)


def gym_of(gid: str, seeds: list[int], seed: int) -> None:
    placed = [{"seed": s, "at": (0.35 + 0.55 * k, 0.6), "turn_deg": float(rng.uniform(0, 360))} for k, s in enumerate(seeds)]
    w = wall(placed, seed=seed, noise_m=0.0015)
    k = w["metres_per_unit"]
    cs = holdlib.cameras(front(w), k)
    pans, owner = gymwall.panels(w["V"] * k, w["F"], eyes=np.array([c["c"] for c in cs]))
    holds, _ = holdlib.cut(w["V"] * k, w["F"], pans, owner, cs)
    lib = holdlib.Library(tmp / "gyms" / gid)
    fr = w["frame"]
    for h in holds:
        e = lib.take(h, f"m-{gid}", f"p-{gid}")
        d = [float(np.linalg.norm(h.p - (fr["o"] + p["at"][0] * fr["u"] + p["at"][1] * fr["v"]))) for p in placed]
        truth[holdshapes.member(gid, e["lib"])] = placed[int(np.argmin(d))]["seed"]
    lib.save()


truth: dict[str, int] = {}
gym_of("aaaaaaaa", [1, 2, 3], 1)
gym_of("bbbbbbbb", [2, 3, 4], 2)
gym_of("cccccccc", [3, 5], 3)
gyms_list = [{"id": "aaaaaaaa"}, {"id": "bbbbbbbb"}, {"id": "cccccccc"}, {"id": "dddddddd", "demo": True}]
said: list[str] = []
rec = holdshapes.group(tmp / "gyms", gyms_list, log=said.append)
got = sorted(sorted(truth[m] for m in s) for s in rec["shapes"])
assert got == [[2, 2], [3, 3, 3]], (got, rec["shapes"])
assert all(len({m.split(":")[0] for m in s}) == len(s) for s in rec["shapes"]), "one hold a gym in each"
assert said and "shapes in more than one gym" in said[0], said
tried = len(rec["pairs"])
said.clear()
again = holdshapes.group(tmp / "gyms", gyms_list, log=said.append)
assert again["shapes"] == rec["shapes"] and len(again["pairs"]) == tried and not said, "nothing tried again while no model changed"
# work waiting first: what's tried is kept, the rest left for the next call
(tmp / "gyms" / holdshapes.FILE).unlink()
calls = []
part = holdshapes.group(tmp / "gyms", gyms_list, stop=lambda: calls.append(1) or len(calls) > 2)
assert part["partial"] and len(part["pairs"]) == 2 < tried, len(part["pairs"])
said.clear()
assert holdshapes.group(tmp / "gyms", gyms_list, log=said.append)["shapes"] == rec["shapes"] and f"{tried - 2} pairs" in said[0], said
# a hold known too little isn't matched across gyms until more of it is seen
lib = holdlib.Library(tmp / "gyms" / "cccccccc")
for e in lib.holds:
    e["seen"] = holdshapes.SEEN_LEAST - 0.1
lib.save()
assert sorted(sorted(truth[m] for m in s) for s in holdshapes.group(tmp / "gyms", gyms_list)["shapes"]) == [[2, 2], [3, 3]]
for e in lib.holds:
    e["seen"] = holdshapes.SEEN_LEAST
lib.save()
assert sorted(len(s) for s in holdshapes.group(tmp / "gyms", gyms_list)["shapes"]) == [2, 3]
# an editor's deleted hold is left out
three = next(s for s in rec["shapes"] if len(s) == 3)
gone = three[0].split(":")
fewer = holdshapes.group(tmp / "gyms", gyms_list, skip={gone[0]: {gone[1]}})
assert sorted(len(s) for s in fewer["shapes"]) == [2, 2], fewer["shapes"]
rec = holdshapes.group(tmp / "gyms", gyms_list)

a3, b3, c3 = sorted(three)
holdshapes.set_name(tmp / "gyms", a3, {"product": "test-1"}, "ed1", now=5.0)
rec = holdshapes.load(tmp / "gyms")
assert holdshapes.name_of(rec, a3) == {"product": "test-1", "maker": None, "name": None, "by": "ed1", "at": 5.0, "here": True}
assert holdshapes.name_of(rec, c3)["product"] == "test-1" and not holdshapes.name_of(rec, c3).get("here"), "said of its shape in other gyms too"
holdshapes.set_name(tmp / "gyms", c3, {"maker": "Flathold", "name": "Ravage 030.01"}, "ed2", now=6.0)
rec = holdshapes.load(tmp / "gyms")
assert holdshapes.name_of(rec, b3)["name"] == "Ravage 030.01", "the latest said of its shape"
assert holdshapes.name_of(rec, a3)["product"] == "test-1", "but a hold's own is its own"
holdshapes.set_name(tmp / "gyms", a3, None, "ed1")
assert holdshapes.name_of(holdshapes.load(tmp / "gyms"), a3)["name"] == "Ravage 030.01"
lone = next(m for m in truth if truth[m] == 1)
assert holdshapes.shape_of(rec, lone) == [lone] and holdshapes.name_of(rec, lone) is None
holdshapes.set_maybe(tmp / "gyms", {lone: {"model_v": 1, "catalogue": 1.0, "top": [{"product": "test-1", "score": 0.5}]}})
assert holdshapes.load(tmp / "gyms")["maybe"][lone]["top"][0]["product"] == "test-1"
assert holdshapes.group(tmp / "gyms", gyms_list)["maybe"][lone], "grouping again keeps the guesses"
print("ok")
