"""Hold makers' catalogue: each hold or set a maker sells, with its pictures, to tell which a gym's library hold is.

No maker publishes 3D models of its holds, so the catalogue is what their shops show: a product's name, maker, how many
holds it is, its weight, and its studio photos (a hold, or a set laid out, on white). Kept in <data>/holdmakers/
(catalog.json, images/, pieces.npz): the makers' own pictures and words, for editors only, never on public pages.

    crawl()     a shop's products (SOURCES), a pause between requests to it; products fetched within REFETCH_DAYS
                aren't fetched again. Three kinds of shop: Shopify's (its public products.json: a page lists 250 with
                their pictures and weights), Holdsmarket's PrestaShop (a Czech shop selling some 30 makers' holds, one
                product a hold or a set: its pages' own record of the product), and others' plain pages (schema.org's
                Product, or og: tags, or a picture's address by pattern). Metolius's and Element's shops answer scripts
                with a browser check, Atomik's lists its holds only by script: none of the three is fetched
    pieces()    each product photo cut into its holds (what isn't the studio's white, in blobs), each embedded by
                DINOv2 (model()) in grey (a shape comes in many colours), kept in pieces.npz
    crops()     a library hold's pictures: its photos' rings (server.py's hold_photos()), cut square round it, what's
                outside the ring made white like a studio's, in grey
    match()     the products a library hold may be: each crop against every product's pieces (cosine), a product's
                score the mean over the crops of its best piece's. A product far lighter than the hold's model weighs
                as polyurethane, or a single hold far heavier (WEIGHT_TIMES), is left out. Guesses for an editor to confirm:
                how well it tells real gym holds apart is untested

Nothing here is a hold's name until an editor says so (holdshapes.py keeps what they said, shared by a shape's holds
in every gym).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.request
from pathlib import Path

VERSION = 1
FILE = "catalog.json"
HEALTH = "health.json"  # how each shop's last fetch went (health())
PIECES = "pieces.npz"
AGENT = "BoulderMesh-hold-catalogue/1 (+https://boulderme.sh)"
PAUSE_S = 2.0           # between two requests to a shop's own server
CDN_PAUSE_S = 0.3       # and to a picture on a content network's (Shopify's, BigCommerce's)
CDNS = ("cdn.shopify.com", "cdn11.bigcommerce.com")
REFETCH_DAYS = 60       # a product fetched this recently isn't fetched again
IMAGES_MOST = 3         # pictures kept of a product
IMAGE_SIZE = "medium_default"   # Holdsmarket's 370 x 423 pictures
IMAGE_WIDTH = 400       # Shopify's, asked for at this width
NOT_MAKER = re.compile(r"ships|multi|brand|lead time|made in|\bweeks?\b|\bdays?\b", re.I)    # a Shopify vendor that isn't whose holds
HOLDS = re.compile(r"hold|volume|macro|jib|grip|foot|crimp|jug|sloper|pinch|edge|pocket|dual.?tex|set\b", re.I)
NOT_HOLDS = re.compile(r"shoe|hardware|screw|bolt|t-?nut|brush|chalk|book|shirt|tee\b|hoodie|hat\b|beanie|gift|guide|apparel|sticker|bag\b|"
                       r"tape|hangboard|hang board|wall kit|auto.?belay|mat\b|pad\b|crash|rope|harness|sock|mug|poster|wrench|drill|bit\b|"
                       r"plywood|panel|board kit|led|light|mount|bracket|frame|insurance|shipping|warranty", re.I)
# The shops (the user's list, Dec 3, 2026, and what they found and makers' own that let scripts read them). kind:
# shopify ({base}: every product the shop has, holds by their type, title and tags), prestashop (Holdsmarket's listing
# pages), pages ({start: listing pages, link: a product page's address (a pattern), follow: product pages' own links
# to others found too, sitemap: a list of addresses in XML, image: a pattern for its pictures where it has no
# schema.org or og: ones (the first it matches is the product's own), maker: whose holds they are, where the page doesn't say)
SOURCES = {
    "holdsmarket": {"kind": "prestashop", "name": "Holdsmarket", "list": "https://www.holdsmarket.com/en/70-by-brand?page={page}",
                    "link": r'href="(https://www\.holdsmarket\.com/en/(?:holds|volumes|[a-z-]+)/(\d+)-[^"#]+?\.html)'},
    "soill": {"kind": "shopify", "name": "So iLL", "base": "https://soillholds.com"},
    "kilter": {"kind": "shopify", "name": "Kilter Grips", "base": "https://kiltergrips.com"},
    "tension": {"kind": "shopify", "name": "Tension Climbing", "base": "https://tensionclimbing.com"},
    "egrips": {"kind": "shopify", "name": "e-Grips", "base": "https://e-grips.com"},
    "decoy": {"kind": "shopify", "name": "Decoy", "base": "https://decoy-holds.com"},
    "expression": {"kind": "shopify", "name": "Expression", "base": "https://www.expression-holds.com"},
    "escape": {"kind": "shopify", "name": "Escape Climbing", "base": "https://escapeclimbing.com"},     # Power Company's and Working Class's
    "candyshop": {"kind": "shopify", "name": "Candy Shop", "base": "https://candyshopclimbing.com"},    # Rock Candy's and Entre-Prises'
    "climbingholds": {"kind": "shopify", "name": "Climbing-holds.com", "base": "https://www.climbing-holds.com"},
    "flathold": {"kind": "pages", "name": "Flathold", "maker": "Flathold", "start": ["https://www.flathold.com/catalog-europe/"],
                 "link": r"https://www\.flathold\.com/holds/[a-z0-9-]+/", "follow": True,
                 "image": r"https://www\.flathold\.com/wp-content/uploads/[^\"' ]+?-1024x\d+\.(?:jpe?g|webp|png)"},
    "rockcity": {"kind": "pages", "name": "Rockcity", "maker": "Rockcity", "start": ["https://www.rockcityclimbingholds.com/catalog/"],
                 "link": r"https://www\.rockcityclimbingholds\.com/catalog/[a-z0-9-]+/"},
    "nicros": {"kind": "pages", "name": "Nicros", "maker": "Nicros", "sitemap": "https://shop.nicros.com/xmlsitemap.php?type=products&page=1",
               "link": r"https://shop\.nicros\.com/[a-z0-9-]+/"},
}
WHITE = 225             # a studio photo's background is greyer than this nowhere
PIECE_AREA = 0.004      # a blob of a product photo is a hold if it's at least this share of the photo,
PIECE_OF_BIGGEST = 0.06  # and this share of its biggest blob (dust, shadows and text are smaller)
PIECES_MOST = 12        # blobs kept of a photo, the biggest first
INKED_LEAST = 0.03      # a piece with less than this share of it darker than DARKER isn't a hold: a grey backdrop's
DARKER = 200            # gradient, a shadow (Holdsmarket's grey studio photos gave such pieces, matched by everything)
FLAT_STD = 18.0         # a library hold's crop whose greys vary less than this (0-255) is of bare wall, a blur or a
                        # misplaced ring: it shows nothing of a hold, and is left out
HUB_K = 10              # a product's score is less the mean of its best scores with this many holds (CSLS): one that
                        # scores well with every hold (a plain, centred picture) says nothing of any
CROPS_MOST = 6          # a library hold's crops matched, its best photos'
CROP_SIDE = 224
DENSITY_G_M3 = 1.1e6    # polyurethane, about
WEIGHT_TIMES = 3.0      # a single-hold product weighing more than this many times what the hold's model would, or less
                        # than a third of it, isn't it (hollow backs and the height map's solid undercuts both put it out)
TOP = 6                 # products kept as what a hold may be
REFUSED_CODES = (401, 403, 429, 451, 503)
CHALLENGE = re.compile(r"<title>[^<]*(?:verifying|just a moment|attention required|access denied|are you a robot|captcha|security check)"
                       r"|/cdn-cgi/challenge-platform/|cf-chl-", re.I)       # a browser check's page: its title, or Cloudflare's script
REFUSED_STOP = 5        # refusals in a row that end a shop's fetch (it's asked again in RETRY_REFUSED_DAYS)
RETRY_REFUSED_DAYS = 7
RETRY_429_S = 60        # a "too many requests" is waited out this long, once, before it counts as a refusal
SHRANK = 0.5            # a shop listing fewer than this share of last time's products is said to
# DINOv2's small ViT (timm's copy, 88 MB from Hugging Face) at its own 518 px: on a product's other photo (studio to
# studio, 383 products of Kilter, So iLL and Tension; 200 of Holdsmarket's) the right product was first 33% / 60% of
# the time and in the top six 58% / 81%; CLIP ViT-B-32 (the image's, for the off-topic filter) 27% / 40% and 48% / 54%;
# DINOv2 at 224 px between the two. 0.7 s a picture on a CPU.
MODEL, MODEL_SIDE = "vit_small_patch14_dinov2.lvd142m", 518
PIECES_V = 2            # how pictures are cut into pieces: 2, pieces off a photo's edge white, not black, and no blank ones
TAG = f"{MODEL} pieces {PIECES_V}"     # what pieces.npz's embeddings are of: any other's are embedded again
BATCH = 4               # pictures through the model at once
GPU_BATCH = 32          # on a GPU (a machine's job): ~1.5 GB of its memory
CHUNK = 64              # crops held at once while embedding the catalogue
SAVE_EVERY = 1000       # crops embedded between saves of pieces.npz


def folder(data: Path) -> Path:
    return Path(data) / "holdmakers"


def load(root: Path) -> dict:
    """catalog.json: {v, fetched: {source: time}, products: {id: {id, source, url, maker, name, category, pieces (holds
    it is, if said), weight_g, grip, size, images: [file], fetched}}}."""
    try:
        rec = json.loads((Path(root) / FILE).read_text())
        if isinstance(rec.get("products"), dict):
            for p in rec["products"].values():     # fetched before NOT_MAKER: Escape's "vendor" is its lead time
                if NOT_MAKER.search(str(p.get("maker") or "")) and p.get("source") in SOURCES:
                    p["maker"] = SOURCES[p["source"]]["name"]
            return rec
    except (OSError, ValueError, AttributeError):
        pass
    return {"v": VERSION, "fetched": {}, "products": {}}


def save(root: Path, rec: dict) -> None:
    Path(root).mkdir(parents=True, exist_ok=True)
    tmp = Path(root) / (FILE + ".tmp")
    tmp.write_text(json.dumps(rec))
    tmp.replace(Path(root) / FILE)


class Refused(OSError):
    """A shop said no: an HTTP status of REFUSED_CODES, or a page that's a browser check (CHALLENGE)."""

    def __init__(self, url: str, why: str):
        super().__init__(f"refused ({why}): {url}")
        self.why = why


def _fetch(get, url: str, page: bool, wait=time.sleep) -> bytes:
    """get(url), with refusals raised as Refused: a 429 waited out once (RETRY_429_S); a page (not a picture) that's a
    browser check rather than the shop's."""
    import urllib.error
    for attempt in (0, 1):
        try:
            body = get(url)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 0:
                wait(RETRY_429_S)
                continue
            if e.code in REFUSED_CODES:
                raise Refused(url, f"HTTP {e.code}") from e
            raise
        if page and CHALLENGE.search(body[:30_000].decode("utf-8", "replace")) and b"data-product=" not in body and b'"products"' not in body[:200]:
            raise Refused(url, "a browser check")
        return body
    raise Refused(url, "HTTP 429")


def health(root: Path) -> dict:
    """How each shop's last fetch went: {source: {name, at, listed, fetched, failed, refused, why ({reason: count}),
    stopped (ended by refusals), note (what's wrong, if anything), ok_at (the last fetch with nothing wrong)}}."""
    try:
        got = json.loads((Path(root) / HEALTH).read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _num(s: str | None) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", s.replace(",", ".")) if s else None
    return float(m.group()) if m else None


WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20}


def holds_in(text: str) -> int | None:
    """How many holds a product is, as its words say ("Holds: 2", "set of 5", "10 holds", "8 pcs"), or None."""
    t = html.unescape(re.sub(r"<[^>]+>", " ", text or "")).lower()
    for pat in (r"(?:number of holds|holds|pieces|pcs)\s*:\s*(\d+)", r"set of (\d+|[a-z]+)\b", r"\b(\d+|[a-z]+)[ -](?:holds?|pieces?|pcs?|grips?)\b"):
        for m in re.finditer(pat, t):
            n = int(m.group(1)) if m.group(1).isdigit() else WORDS.get(m.group(1), 1 if m.group(1) in ("one", "single") else None)
            if n and 0 < n <= 100:
                return n
    return None


def parse_product(page: str) -> dict | None:
    """A Holdsmarket product page's own record of it (PrestaShop's data-product), as the catalogue keeps it, with
    `image_urls`; None if the page has none."""
    m = re.search(r'data-product="([^"]+)"', page)
    if not m:
        return None
    try:
        d = json.loads(html.unescape(m.group(1)))
    except ValueError:
        return None
    feats = {str(f.get("name", "")).rstrip(":").strip().lower(): str(f.get("value", "")).strip() for f in d.get("features") or [] if isinstance(f, dict)}
    pieces = _num(feats.get("number of holds"))
    urls = []
    for im in d.get("images") or []:
        by = (im or {}).get("bySize") or {}
        got = by.get(IMAGE_SIZE) or by.get("home_default") or next(iter(by.values()), None)
        if got and got.get("url"):
            urls.append(got["url"])
    return {"name": html.unescape(str(d.get("name") or "")).strip(), "maker": html.unescape(str(d.get("manufacturer_name") or "")).strip() or None,
            "category": str(d.get("category") or "") or None, "pieces": int(pieces) if pieces else None, "weight_g": _num(feats.get("weight [g]")),
            "grip": feats.get("grip"), "size": feats.get("size"), "image_urls": urls}


def parse_page(page: str, src: dict) -> dict | None:
    """Any shop's product page: schema.org's Product if it has one, else its og: tags, else its <title> and the source's
    picture pattern. None if no name or no picture is found."""
    name, maker, urls = None, src.get("maker"), []
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S):
        try:
            d = json.loads(block)
        except ValueError:
            continue
        for x in d if isinstance(d, list) else d.get("@graph") or [d]:
            if isinstance(x, dict) and x.get("@type") == "Product":
                name = name or x.get("name")
                brand = x.get("brand")
                maker = (brand.get("name") if isinstance(brand, dict) else brand) or maker
                im = x.get("image")
                urls += [i if isinstance(i, str) else (i or {}).get("url") for i in (im if isinstance(im, list) else [im]) if i]
    meta = lambda k: re.findall(r'<meta[^>]+property="og:' + k + r'"[^>]+content="([^"]+)"', page)   # noqa: E731
    name = name or next(iter(meta("title")), None) or next(iter(re.findall(r"<title>(.*?)</title>", page, re.S)), None) \
        or next(iter(re.findall(r"<h1[^>]*>(.*?)</h1>", page, re.S)), None)
    urls += meta("image")
    if src.get("image"):
        urls += re.findall(src["image"], page)
    urls = list(dict.fromkeys(html.unescape(u) for u in urls if u))
    stem = lambda u: re.sub(r"[_-]\d+(?:-\d+x\d+)?\.[a-z]+(?:\?.*)?$", "", u)    # noqa: E731
    spin = [u for u in urls if stem(u) == stem(urls[0])] if urls else []
    if len(spin) > IMAGES_MOST:     # a turntable's photos (Flathold's): a few from all round it
        urls = [spin[round(k * len(spin) / IMAGES_MOST)] for k in range(IMAGES_MOST)]
    name = html.unescape(re.sub(r"<[^>]+>|\s+", " ", name or "")).strip()
    if not name or not urls:
        return None
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S)
    w = re.search(r"weight\s*(?:\[g\])?\s*:?\s*([\d.,]+)\s*(kg|g|lbs?|oz)\b", re.sub(r"<[^>]+>", " ", text), re.I)
    grams = None
    if w:
        v = _num(w.group(1))
        grams = v * {"kg": 1000, "g": 1, "lb": 453.6, "lbs": 453.6, "oz": 28.35}[w.group(2).lower()] if v else None
    return {"name": name, "maker": maker, "category": None, "pieces": holds_in(text), "weight_g": round(grams) if grams else None, "image_urls": urls}


def shopify_products(d: dict, src: dict) -> list[dict]:
    """The holds among a page of a Shopify shop's products.json, as the catalogue keeps them, each with its `url`,
    `pid` and `image_urls`."""
    out = []
    for p in d.get("products") or []:
        what = " ".join([str(p.get("product_type") or ""), str(p.get("title") or ""), " ".join(p.get("tags") or [] if isinstance(p.get("tags"), list) else [str(p.get("tags") or "")])])
        kind = f"{p.get('product_type') or ''} {p.get('title') or ''}"
        if not HOLDS.search(what) or NOT_HOLDS.search(kind) or not p.get("images"):
            continue
        grams = [v.get("grams") for v in p.get("variants") or [] if v.get("grams")]
        urls = [im["src"] + ("&" if "?" in im["src"] else "?") + f"width={IMAGE_WIDTH}" for im in p["images"] if im.get("src")]
        vendor = str(p.get("vendor") or "").strip()
        out.append({"pid": str(p["id"]), "url": f"{src['base']}/products/{p.get('handle')}", "name": html.unescape(str(p.get("title") or "")).strip(),
                    "maker": vendor if vendor and not NOT_MAKER.search(vendor) else src["name"],
                    "category": p.get("product_type") or None, "pieces": holds_in(f"{p.get('title') or ''} {p.get('body_html') or ''}"),
                    "weight_g": min(grams) if grams else None, "image_urls": urls})
    return out


def _pause(url: str, pause: float) -> None:
    time.sleep(CDN_PAUSE_S * pause / PAUSE_S if any(c in url for c in CDNS) else pause)


def _links(text: str, src: dict, base: str) -> list[str]:
    """A page's links to products (src's "link", which a whole address must match): written out whole, or as a link
    relative to the page (Rockcity's), without what's after a "?" or "#" (a colour or size of the same product)."""
    from urllib.parse import urljoin
    found = re.findall(src["link"], text)
    for h in re.findall(r'href="([^"#?]+)', text):
        u = urljoin(base, html.unescape(h))
        if re.fullmatch(src["link"], u):
            found.append(u)
    return list(dict.fromkeys(found))


def crawl(root: Path, source: str = "holdsmarket", log=print, pages_most: int | None = None, pause: float = PAUSE_S, now: float | None = None,
          get=_get, wait=time.sleep) -> dict:
    """Fetch a shop's products into the catalogue (see the module's doc): what it lists, then each product not fetched
    in REFETCH_DAYS, with its pictures. Saved as it goes. A shop that refuses REFUSED_STOP requests in a row (Refused)
    isn't asked anything more this time, and is asked again in RETRY_REFUSED_DAYS.

    Returns:
        its health() record: {listed, fetched, failed, refused, why, stopped, note, ...}.
    """
    src, root = SOURCES[source], Path(root)
    rec = load(root)
    (root / "images").mkdir(parents=True, exist_ok=True)
    now = now or time.time()
    listed: dict[str, str] = {}           # id: its page (prestashop, pages)
    known: dict[str, dict] = {}           # id: what the listing said already (shopify)

    refused, in_row, why = 0, 0, {}

    def no(e: Refused) -> None:
        nonlocal refused, in_row
        refused += 1
        in_row += 1
        why[e.why] = why.get(e.why, 0) + 1
        log(f"hold makers: {src['name']}: {e}")

    def stopped() -> bool:
        return in_row >= REFUSED_STOP

    def page_text(url: str) -> str | None:
        nonlocal in_row
        if stopped():
            return None
        try:
            text = _fetch(get, url, True, wait).decode("utf-8", "replace")
        except Refused as e:
            no(e)
            _pause(url, pause)
            return None
        except OSError as e:
            log(f"hold makers: {src['name']}: {url}: {e}")
            return None
        in_row = 0
        _pause(url, pause)
        return text
    if src["kind"] == "shopify":
        page = 1
        while pages_most is None or page <= pages_most:
            text = page_text(f"{src['base']}/products.json?limit=250&page={page}")
            try:
                got = json.loads(text) if text else {}
            except ValueError:
                got = {}
            if not got.get("products"):
                break
            for p in shopify_products(got, src):
                known[f"{source}-{p.pop('pid')}"] = p
            page += 1
    elif src["kind"] == "prestashop":
        page = 1
        while pages_most is None or page <= pages_most:
            text = page_text(src["list"].format(page=page))
            new = {f"{source}-{pid}": url for url, pid in re.findall(src["link"], text or "") if f"{source}-{pid}" not in listed}
            if not new:
                break
            listed.update(new)
            page += 1
    else:
        starts = list(src.get("start") or [])
        if src.get("sitemap"):
            starts += [html.unescape(u) for u in re.findall(r"<loc>([^<]+)</loc>", page_text(src["sitemap"]) or "")]
        for url in starts if not src.get("sitemap") else []:
            for u in _links(page_text(url) or "", src, url):
                listed.setdefault(f"{source}-{hashlib.sha1(u.encode()).hexdigest()[:10]}", u)
        for u in starts if src.get("sitemap") else []:
            if re.fullmatch(src["link"], u):
                listed.setdefault(f"{source}-{hashlib.sha1(u.encode()).hexdigest()[:10]}", u)
    log(f"hold makers: {src['name']} lists {len(listed) + len(known)} products")
    fetched = failed = 0
    todo = sorted(set(listed) | set(known))
    k = 0
    while k < len(todo) and not stopped():
        pid = todo[k]
        k += 1
        url = listed.get(pid) or known[pid]["url"]
        old = rec["products"].get(pid)
        if old and now - float(old.get("fetched") or 0) < REFETCH_DAYS * 86400 and all((root / "images" / f).is_file() for f in old.get("images") or []):
            continue
        try:
            if pid in known:
                got = dict(known[pid])
                got.pop("url")
            else:
                text = page_text(url)
                if text is None:
                    failed += 1
                    continue
                got = parse_product(text) if src["kind"] == "prestashop" else parse_page(text, src)
                if src.get("follow"):
                    for u in _links(text, src, url):
                        q = f"{source}-{hashlib.sha1(u.encode()).hexdigest()[:10]}"
                        if q not in listed:
                            listed[q] = u
                            todo.append(q)
                if not got:
                    failed += 1
                    continue
            files = []
            for i, u in enumerate(got.pop("image_urls")[:IMAGES_MOST]):
                f = f"{pid}_{i}.jpg"
                if not (root / "images" / f).is_file():
                    (root / "images" / f).write_bytes(_fetch(get, u, False, wait))
                    in_row = 0
                    _pause(u, pause)
                files.append(f)
            rec["products"][pid] = {"id": pid, "source": source, "url": url, **got, "images": files, "fetched": now}
            fetched += 1
        except Refused as e:
            failed += 1
            no(e)
        except OSError as e:
            failed += 1
            log(f"hold makers: {url}: {e}")
        if fetched and fetched % 50 == 0:
            save(root, rec)
            log(f"hold makers: {src['name']}: {fetched} products fetched, {k} of {len(todo)} looked at")
    was = health(root).get(source) or {}
    out = {"name": src["name"], "at": now, "listed": len(todo), "fetched": fetched, "failed": failed, "refused": refused, "why": why,
           "stopped": stopped(), "ok_at": was.get("ok_at")}
    reasons = ", ".join(f"{n} x {w}" for w, n in why.items())
    if out["stopped"]:
        out["note"] = f"{src['name']} refused us {REFUSED_STOP} times in a row ({reasons}): stopped, to be asked again in {RETRY_REFUSED_DAYS} days"
    elif refused:
        out["note"] = f"{src['name']} refused {refused} request(s) ({reasons})"
    elif not todo:
        out["note"] = f"{src['name']} lists no products: its pages may have changed (asked again daily till it does)"
    elif was.get("listed") and len(todo) < SHRANK * was["listed"]:
        out["note"] = f"{src['name']} lists only {len(todo)} products, {was['listed']} last time: its pages may have changed, or it's hiding them from us"
    else:
        out["ok_at"] = now
    # a shop that stopped us is asked again sooner than a month on, to see if it's still so
    rec["fetched"][source] = now - (REFETCH_DAYS / 2 - RETRY_REFUSED_DAYS) * 86400 if out["stopped"] else now
    save(root, rec)
    all_health = {**health(root), source: out}
    tmp = root / (HEALTH + ".tmp")
    tmp.write_text(json.dumps(all_health))
    tmp.replace(root / HEALTH)
    return out


# ---------------------------------------------------------------------------------------------------- pictures

def blobs(rgb) -> list[tuple[int, int, int, int]]:
    """The holds in a studio photo: boxes (x0, y0, x1, y1) of what isn't its white background, the biggest first."""
    import cv2
    import numpy as np
    a = cv2.erode(np.asarray(rgb.convert("L")), np.ones((3, 3), np.uint8))      # specks of grey in the white go
    n, _, stats, _ = cv2.connectedComponentsWithStats((a < WHITE).astype(np.uint8), connectivity=4)
    boxes = sorted(((int(s[4]), (int(s[0]), int(s[1]), int(s[0] + s[2]), int(s[1] + s[3]))) for s in stats[1:]), key=lambda b: -b[0])
    if not boxes:
        return []
    h, w = a.shape
    least = max(PIECE_AREA * h * w, PIECE_OF_BIGGEST * boxes[0][0])
    return [b for area, b in boxes if area >= least][:PIECES_MOST]


def _square(im, box, pad: float = 0.08):
    """A box of a picture, made square about its middle with a margin, as a grey CROP_SIDE square."""
    from PIL import Image
    x0, y0, x1, y1 = box
    side = max(x1 - x0, y1 - y0) * (1 + 2 * pad)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    out = Image.new("L", (int(side) + 1, int(side) + 1), 255)
    g = im.convert("L")
    x0, y0 = int(cx - side / 2), int(cy - side / 2)
    inside = (max(0, x0), max(0, y0), min(g.width, int(cx + side / 2)), min(g.height, int(cy + side / 2)))
    if inside[2] > inside[0] and inside[3] > inside[1]:     # what's off the picture stays white (PIL's crop makes it black)
        out.paste(g.crop(inside), (inside[0] - x0, inside[1] - y0))
    return out.resize((CROP_SIDE, CROP_SIDE)).convert("RGB")


def inked(crop) -> bool:
    """Whether a catalogue piece has a hold in it: enough of it darker than its white (INKED_LEAST)."""
    import numpy as np
    return float((np.asarray(crop.convert("L")) < DARKER).mean()) >= INKED_LEAST


def model(cache: Path, log=print, device: str = "cpu"):
    """The image model pictures are embedded by, as _embed() takes it: (model, its transform, None, device). Its
    weights are kept in `cache` (a Hugging Face cache folder). On a GPU (device "cuda", a machine's job) for speed."""
    import timm
    import torch
    from huggingface_hub import hf_hub_download
    log(f"hold makers: loading {MODEL} (an 88 MB download the first time, kept in {cache})")
    path = hf_hub_download(f"timm/{MODEL}", "model.safetensors", cache_dir=str(cache))
    net = timm.create_model(MODEL, pretrained=True, num_classes=0, pretrained_cfg_overlay={"file": path}).eval().to(device)
    cfg = timm.data.resolve_data_config({"input_size": (3, MODEL_SIDE, MODEL_SIDE), "crop_pct": 1.0}, model=net)

    class Images:
        def encode_image(self, x):
            return net(x)
    torch.set_num_threads(max(1, min(4, torch.get_num_threads())))
    return Images(), timm.data.create_transform(**cfg), None, device


def _embed(images, net) -> "np.ndarray":
    """Images embedded, BATCH at a time: at 518 px a ViT's attention is ~45 MB a picture a layer, so a batch of 32
    took 1.4 GB at once (with all the catalogue's crops held as well, the server's 4 GB ran out, Dec 4)."""
    import numpy as np
    import torch
    enc, prep, _, device = net
    out = []
    with torch.inference_mode():
        step = BATCH if device == "cpu" else GPU_BATCH
        for k in range(0, len(images), step):
            batch = torch.stack([prep(im) for im in images[k:k + step]]).to(device)
            f = enc.encode_image(batch).float()
            out.append((f / f.norm(dim=-1, keepdim=True)).cpu().numpy())
    return np.concatenate(out) if out else np.zeros((0, 512), np.float32)


def to_embed(root: Path) -> list[tuple[str, str]]:
    """The catalogue's photos not embedded yet (all, if embedded by another model): [(product, image file)]."""
    old = _load_pieces(root)
    done = set(old["image"].tolist()) if old and old.get("model") == TAG else set()
    return [(p["id"], f) for p in load(root)["products"].values() for f in p.get("images") or [] if f not in done]


def embed_photos(images: Path, todo: list[tuple[str, str]], net, log=print, done=None, whole: bool = False) -> tuple:
    """The pieces of these photos (in folder images), embedded CHUNK crops at a time: what's held at once stays small.

    Args:
        todo: [(product, image file)]; with whole, [(library hold, its crop's file)].
        done: called with (E, product, image) of each SAVE_EVERY crops or so as they're embedded, and those let go of;
            else all are returned.
        whole: each picture embedded as it is (a library hold's crop), not cut into its holds.

    Returns:
        (E [n, d], product [n], image [n]) of what wasn't given to done.
    """
    import numpy as np
    from PIL import Image
    E, prod, img = [], [], []
    crops, cp, ci = [], [], []

    def flush(final: bool) -> None:
        nonlocal E, prod, img, crops, cp, ci
        if crops:
            E.append(_embed(crops, net))
            prod += cp
            img += ci
            crops, cp, ci = [], [], []
        if done and E and (final or sum(len(e) for e in E) >= SAVE_EVERY):
            done(np.concatenate(E), prod, img)
            E, prod, img = [], [], []
    for k, (pid, f) in enumerate(todo):
        try:
            im = Image.open(Path(images) / f)
            im.load()
        except OSError:
            continue
        if whole:       # a library hold's crop (crops()), as it is
            got = [im.convert("RGB")]
        else:
            got = [c for c in (_square(im, box) for box in blobs(im.convert("RGB"))) if inked(c)] or [_square(im, (0, 0, im.width, im.height), 0)]   # none: the whole photo
        crops += got
        cp += [pid] * len(got)
        ci += [f] * len(got)
        if len(crops) >= CHUNK:
            flush(False)
            if not prod:
                log(f"hold makers: {k + 1} of {len(todo)} photos embedded")
    flush(True)
    return (np.concatenate(E) if E else np.zeros((0, 0), np.float32)), prod, img


def add_pieces(root: Path, E, prod: list, img: list, model: str = TAG) -> None:
    """Keep embedded pieces in pieces.npz, with those there (if of the same model), each photo's replacing any it had."""
    import numpy as np
    root = Path(root)
    old = _load_pieces(root)
    if old and old.get("model") == model and len(old["image"]):
        keep = ~np.isin(old["image"], np.array(sorted(set(img)))) if img else np.ones(len(old["image"]), bool)
        E = np.concatenate([old["E"][keep], E]) if len(E) else old["E"][keep]
        prod, img = list(old["product"][keep]) + list(prod), list(old["image"][keep]) + list(img)
    if not len(E):
        return
    tmp = root / "pieces.tmp.npz"
    np.savez(tmp, E=np.asarray(E, np.float32), product=np.array(prod), image=np.array(img), model=np.array(model))
    tmp.replace(root / PIECES)


def pieces(root: Path, net, log=print, todo: list | None = None) -> int:
    """Embed every catalogue photo's pieces not embedded yet (to_embed(), or todo) into pieces.npz (E [n, d],
    product [n], image [n]), here: saved every SAVE_EVERY crops, so a restart carries on from what was saved. Returns how
    many products have pieces."""
    root = Path(root)
    todo = to_embed(root) if todo is None else todo
    if todo:
        log(f"hold makers: embedding the pieces of {len(todo)} photos")
        embed_photos(root / "images", todo, net, log, done=lambda E, p, i: add_pieces(root, E, p, i))
    got = _load_pieces(root)
    return len(set(got["product"].tolist())) if got else 0


def stale(root: Path) -> bool:
    """Whether pieces() has work to do: a catalogue photo not embedded yet, or all embedded by another model."""
    return bool(to_embed(root))


def _load_pieces(root: Path) -> dict | None:
    import numpy as np
    try:
        with np.load(Path(root) / PIECES) as z:
            return {"E": z["E"], "product": z["product"], "image": z["image"], "model": str(z["model"]) if "model" in z else None}
    except (OSError, ValueError, KeyError):
        return None


def crops(photos: list[tuple[Path, float, float, float]]):
    """A library hold's pictures from its photos: [(path, x, y, r)] as hold_photos() gives them (shares of the photo;
    r of its width, the ring round the hold), each cut square round the ring, outside it white, in grey. Those showing
    nothing (FLAT_STD: bare wall, a blur) are left out: CROPS_MOST at most of the rest."""
    import numpy as np
    from PIL import Image, ImageOps
    yy, xx = np.mgrid[:CROP_SIDE, :CROP_SIDE]
    ring = (xx - CROP_SIDE / 2) ** 2 + (yy - CROP_SIDE / 2) ** 2 > (CROP_SIDE / 2) ** 2
    out = []
    for path, x, y, r in photos:
        if len(out) >= CROPS_MOST:
            break
        try:
            im = ImageOps.exif_transpose(Image.open(path))
        except OSError:
            continue
        w, h = im.size
        cx, cy, rad = x * w, y * h, max(4.0, r * w)
        a = np.asarray(_square(im, (cx - rad, cy - rad, cx + rad, cy + rad), 0).convert("L")).copy()
        if float(a[~ring].std()) < FLAT_STD:
            continue
        a[ring] = 255
        out.append(Image.fromarray(a).convert("RGB"))
    return out


def rank(holds: dict, pieces_rec: dict, catalogue: dict) -> dict[str, list[dict]]:
    """The products each library hold may be, best first: {hold: [{product, score}]} (TOP of them), from its crops'
    embeddings. A product that scores well with every hold is put back (HUB_K, CSLS), so the guesses are ranked by how
    much better it scores with this hold than with the others it's most like; score is its own (the mean over crops of
    its best piece's cosine).

    Args:
        holds: {hold: (Q [crops, d] its crops embedded, volume_m3 or None)}; holds with no crops get [].
        pieces_rec: _load_pieces()'s.
        catalogue: load()'s.
    """
    import numpy as np
    out: dict[str, list[dict]] = {k: [] for k in holds}
    some = [k for k, (Q, _) in holds.items() if Q is not None and len(Q)]
    if not some or pieces_rec is None or not len(pieces_rec["E"]):
        return out
    E, prod = pieces_rec["E"], pieces_rec["product"]
    names, inv = np.unique(prod, return_inverse=True)
    order = np.argsort(inv, kind="stable")
    starts = np.searchsorted(inv[order], np.arange(len(names)))
    Et = E[order].T
    H = np.stack([np.maximum.reduceat(np.asarray(holds[k][0], np.float32) @ Et, starts, axis=1).mean(0) for k in some])     # [holds, products]
    hub = np.sort(H, axis=0)[-min(HUB_K, len(some)):].mean(0)
    known = np.array([n in catalogue["products"] for n in names])
    grams = np.array([float(catalogue["products"].get(n, {}).get("weight_g") or 0) for n in names])
    single = np.array([catalogue["products"].get(n, {}).get("pieces") == 1 for n in names])
    for i, k in enumerate(some):
        ok = known.copy()
        vol = holds[k][1]
        if vol:
            ratio = grams / (vol * DENSITY_G_M3)
            ok &= ~((grams > 0) & ((ratio < 1 / WEIGHT_TIMES) | (single & (ratio > WEIGHT_TIMES))))     # lighter than the hold, even a set of it; or one hold, far heavier
        adj = np.where(ok, 2 * H[i] - hub, -np.inf)
        best = np.argsort(-adj)[:TOP]
        out[k] = [{"product": str(names[j]), "score": round(float(H[i, j]), 4)} for j in best if np.isfinite(adj[j])]
    return out


def match(root: Path, net, pictures, volume_m3: float | None = None, catalogue: dict | None = None, pieces_rec: dict | None = None) -> list[dict]:
    """The products a library hold may be, best first: [{product, score}] (TOP of them), from its pictures (crops()),
    embedded here (rank() of the one hold). [] with no pictures or no catalogue."""
    P = pieces_rec or _load_pieces(root)
    if not pictures or P is None or not len(P["E"]):
        return []
    return rank({"": (_embed(pictures, net), volume_m3)}, P, catalogue or load(root))[""]


def about(rec: dict, pid: str) -> dict | None:
    """A product as a page shows it: {id, maker, name, url, pieces, weight_g, image (its first picture's file)}."""
    p = rec["products"].get(pid)
    if not p:
        return None
    return {"id": pid, "maker": p.get("maker"), "name": p.get("name"), "url": p.get("url"), "pieces": p.get("pieces"), "weight_g": p.get("weight_g"),
            "image": (p.get("images") or [None])[0]}
