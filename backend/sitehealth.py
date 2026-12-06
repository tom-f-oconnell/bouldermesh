"""What visitors' browsers and the server said of the site over a day, in a few lines: for a daily notification
(server.site_health_loop()) and `python cli.py site-health`.

From the report files server.py keeps in its data folder: mesh-views.jsonl (each mesh shown, given up on while
loading, or turned slowly, and the detail each view came to on what device: devices()), client-errors.jsonl (errors in the page, meshes that wouldn't load, the view's graphics
lost), slow-requests.jsonl (the site's requests that took seconds) and page-views.jsonl (each time the page opened, and
roughly where, for the admin page's map: page_views()). Each line has its time, in UTC.
"""
from __future__ import annotations

import collections
import json
import re
import time
from pathlib import Path

FILES = ("mesh-views.jsonl", "client-errors.jsonl", "slow-requests.jsonl")
PAGE_VIEWS = "page-views.jsonl"
SPANS = {"day": 24, "week": 24 * 7, "month": 24 * 30}     # hours, for the admin page's map
# errors that aren't the page's: browser extensions and in-app browsers' own scripts, and the browser's word for an
# error in a script from elsewhere, which says nothing more
NOISE = re.compile(r"^Script error\.?$|window\.ethereum|__firefox__|WKWebView|ResizeObserver loop")
SLOW_REQUEST = 3.0      # seconds: a request the server took longer over is kept (server.note_slow_request())
SLOW_LOAD = 10          # seconds: a mesh slower than this to show is counted
SLOW_FRAMES_MS = 50     # a view whose median frame took longer (under 20 a second) moved badly


def read(data: Path, name: str) -> list[dict]:
    """A report file and the one before it (<name>.1), oldest first; lines that aren't JSON skipped."""
    out = []
    for f in (data / f"{name}.1", data / name):
        try:
            text = f.read_text()
        except OSError:
            continue
        for line in text.splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def _pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))]


def summary(views: list[dict], errors: list[dict], slow: list[dict], since: str, until: str | None = None) -> dict:
    """Counts of what happened from since to until (UTC times as the files write them, "2026-11-19T16:00:00Z"): views
    by visitors (not editors), how long meshes took, those given up on, views that moved badly, errors by message
    (new: not reported in the files before since), apart from those of pages older than the one served then (old), and
    slow requests by path."""
    within = lambda r: since <= r.get("time", "") and (until is None or r["time"] < until)  # noqa: E731
    vs = [v for v in views if within(v) and not v.get("editor")]
    shown = [v for v in vs if v.get("event", "shown") == "shown"]
    loads = [v["seconds"] for v in shown if isinstance(v.get("seconds"), (int, float))]
    firsts = [v["page_seconds"] for v in shown if isinstance(v.get("page_seconds"), (int, float))]
    lists = [v["list_seconds"] for v in shown if isinstance(v.get("list_seconds"), (int, float))]
    left = [v for v in vs if v.get("event") == "left"]
    frames = [v for v in vs if v.get("event") == "frames" and isinstance(v.get("frames"), dict)]
    jerky = [v for v in frames if (v["frames"].get("median_ms") or 0) > SLOW_FRAMES_MS]
    every = [e for e in errors if within(e) and not (NOISE.search(e.get("message") or "") and not (e.get("app") and "WKWebView" in (e.get("message") or "")))]
    errs = [e for e in every if not e.get("old")]     # from pages older than the one served then: what's live may have fixed it
    old = [e for e in every if e.get("old")]
    before = {(e.get("kind"), e.get("message")) for e in errors if e.get("time", "") < since}
    by_err = collections.Counter((e.get("kind"), e.get("message")) for e in errs)
    gone = [e for e in every if e.get("kind") == "webgl-lost"]
    details = _last_details(views, since, until)
    lost_detail = [v for v in details if v.get("how") in ("lost", "reloaded")]
    sl = [r for r in slow if within(r)]
    by_path = collections.defaultdict(list)
    for r in sl:
        by_path[f"{r.get('method', 'GET')} {r.get('path')}"].append(r.get("seconds") or 0)
    return {
        "views": len(shown), "meshes": len({v["mesh"] for v in shown}),
        "load": {"median": _pct(loads, .5), "p90": _pct(loads, .9), "slow": sum(x > SLOW_LOAD for x in loads),
                 "worst": max(((v["seconds"], v.get("name") or v["mesh"]) for v in shown if v.get("seconds") is not None), default=None)} if loads else None,
        "first": {"median": _pct(firsts, .5), "p90": _pct(firsts, .9)} if firsts else None,
        "list": {"median": _pct(lists, .5), "p90": _pct(lists, .9)} if lists else None,
        "left": {"n": len(left), "page": sum(v.get("left") == "page" for v in left),
                 "median": _pct([v.get("seconds") or 0 for v in left], .5)} if left else None,
        "detail": {"n": len(details), **{lod: sum(v.get("lod") == lod for v in details) for lod in ("full", "middle", "preview")},
                   "over": sum(v.get("how") == "over" for v in details), "lost": len(lost_detail),
                   "lost_on": collections.Counter(device_name(v.get("device") or {}) for v in lost_detail).most_common(3)} if details else None,
        "frames": {"n": len(frames), "jerky": len(jerky),
                   "gpus": collections.Counter(v.get("gpu") or "?" for v in jerky).most_common(3)} if frames else None,
        "errors": {"n": len(errs), "editor": sum(bool(e.get("editor")) for e in errs), "lost_view": len(gone),
                   "top": [{"kind": k, "message": m, "n": n, "new": (k, m) not in before} for (k, m), n in by_err.most_common(6)],
                   "old_pages": len(old), "old_top": collections.Counter(e.get("message") for e in old).most_common(2)},
        "slow": {"n": len(sl), "top": sorted(((p, len(xs), max(xs)) for p, xs in by_path.items()), key=lambda t: -t[1])[:5]},
    }


def page_views(opened: list[dict], since: str, until: str | None = None) -> dict:
    """Where the page was opened from, since until (UTC times, as summary()), by visitors (not editors, nor browsers
    calling themselves bots): how many times (n), in browsers that hadn't opened it before (new), places as Cloudflare
    placed them ({lat, lng, place, n}, most first), countries [code, n], sites that linked there [host, n], and the
    count each UTC day [day, n]; with editors' own opening (editor). Not counting embeds (/embed/...: a mesh's picture
    shown in another site's page, whether or not it's then viewed), which are counted apart, with the sites showing
    them: embedded {n, sites [host, n]}."""
    within = [v for v in opened if since <= v.get("time", "") and (until is None or v["time"] < until) and not v.get("bot")]
    embeds = [v for v in within if str(v.get("path") or "").startswith("/embed/") and not v.get("editor")]
    vs = [v for v in within if not v.get("editor") and not str(v.get("path") or "").startswith("/embed/")]
    places: dict[tuple, dict] = {}
    for v in vs:
        if isinstance(v.get("lat"), (int, float)) and isinstance(v.get("lng"), (int, float)):
            p = places.setdefault((v["lat"], v["lng"]), {"lat": v["lat"], "lng": v["lng"], "n": 0, "place": None})
            p["n"] += 1
            p["place"] = p["place"] or ", ".join(x for x in (v.get("city"), v.get("region"), v.get("country")) if x) or None
    return {
        "n": len(vs), "new": sum(bool(v.get("new")) for v in vs), "editor": len(within) - len(vs),
        "app": sum(bool(v.get("app")) for v in vs),
        "places": sorted(places.values(), key=lambda p: -p["n"]),
        "unplaced": sum(not isinstance(v.get("lat"), (int, float)) for v in vs),
        "countries": collections.Counter(v.get("country") or "?" for v in vs).most_common(),
        "referrers": collections.Counter(v["ref"] for v in vs if v.get("ref")).most_common(10),
        "days": sorted(collections.Counter(v["time"][:10] for v in vs).items()),
        "embedded": {"n": len(embeds), "sites": collections.Counter(v.get("ref") or "?" for v in embeds).most_common(10)},
    }


def _last_details(views: list[dict], since: str, until: str | None = None) -> list[dict]:
    """Visitors' (not editors') "detail" reports from since to until, each view's last (what it came to)."""
    last: dict = {}
    for v in views:
        if v.get("event") == "detail" and not v.get("editor") and since <= v.get("time", "") and (until is None or v["time"] < until):
            last[v.get("view") or id(v)] = v
    return list(last.values())


def device_name(dev: dict) -> str:
    """A device as its reports name it: system, browser (and the phone apps), graphics."""
    gpu = re.sub(r"^ANGLE \((.*)\)$", r"\1", dev.get("gpu") or "graphics unknown")
    return f"{dev.get('os') or '?'} {'app' if dev.get('app') else dev.get('browser') or '?'}, {gpu}"


def devices(views: list[dict], since: str, until: str | None = None) -> list[dict]:
    """Which devices visitors viewed meshes on, and the detail those views came to (server.record_mesh_view()'s
    "detail", each view's last), most views first: views (n), how many showed every face (full), a phone's middle copy
    (middle) or only the preview (preview); had more on a button as too much for the device (over); lost the view or the
    page as more came (lost); the least graphics memory budget they had (budget_mb, and whether learnt from a view lost),
    the most graphics memory shown (gpu_mb), their screens and memory as most often said, and the meshes they got stuck on
    (over, lost or failed) [name, n]."""
    rows: dict[str, dict] = {}
    for v in _last_details(views, since, until):
        dev = v.get("device") or {}
        r = rows.setdefault(device_name(dev), {"device": device_name(dev), "n": 0, "full": 0, "middle": 0, "preview": 0, "over": 0,
                                               "lost": 0, "failed": 0, "budget_mb": None, "learnt": False, "gpu_mb": None,
                                               "_screens": collections.Counter(), "_memory": collections.Counter(), "_stuck": collections.Counter()})
        r["n"] += 1
        if v.get("lod") in ("full", "middle", "preview"):
            r[v["lod"]] += 1
        how = v.get("how")
        r["over"] += how == "over"
        r["lost"] += how in ("lost", "reloaded")
        r["failed"] += how == "failed"
        if how in ("over", "lost", "reloaded", "failed"):
            r["_stuck"][v.get("name") or v["mesh"]] += 1
        if isinstance(v.get("budget_mb"), (int, float)) and (r["budget_mb"] is None or v["budget_mb"] < r["budget_mb"]):
            r["budget_mb"], r["learnt"] = v["budget_mb"], bool(v.get("learnt"))
        if isinstance(v.get("gpu_mb"), (int, float)) and how not in ("lost", "reloaded"):
            r["gpu_mb"] = max(r["gpu_mb"] or 0, v["gpu_mb"])
        sc = dev.get("screen")
        if isinstance(sc, list) and len(sc) == 3 and all(isinstance(x, (int, float)) for x in sc):
            r["_screens"][f"{sc[0]:g}x{sc[1]:g} @{sc[2]:g}"] += 1
        if isinstance(dev.get("memory_gb"), (int, float)):
            r["_memory"][dev["memory_gb"]] += 1
    out = []
    for r in sorted(rows.values(), key=lambda r: (-r["n"], r["device"])):
        r["screens"] = [k for k, _ in r.pop("_screens").most_common(3)]
        r["memory_gb"] = (r.pop("_memory").most_common(1) or [(None, 0)])[0][0]
        r["stuck"] = r.pop("_stuck").most_common(5)
        out.append(r)
    return out


PREFETCHING = ("always", "ok", "computer-unknown")     # server.PREFETCH_WHYS that fetch a mesh's tiles ahead
LAGGY_SHARE = 0.2       # a device whose views waited over 2 s this often, on the network, and didn't fetch ahead: told so


def tile_lag(views: list[dict], since: str, until: str | None = None) -> list[dict]:
    """How long big meshes' tiles kept visitors waiting as they moved round, by browser (system and browser, not
    graphics) and whether the tree was fetched ahead (server.record_mesh_view()'s "tiles", each view's last; and its
    "prefetch", for the reasons and how often a connection switched it): views (n), views that settled (steady), of
    them those that waited on the network (net) or had all they wanted here (kept), the median of views' median waits
    each way (net_ms, kept_ms, and the 90th percentile's median net_p90_ms), how many waited over 2 s (slow), MB fetched,
    read back from the device and fetched ahead, the median of views' median leaf texture's time (tex_ms) and of their
    main thread held up in their first 30 s (long_first_ms: Chrome's), of a tile's file read back from the device
    (get_kept_ms) and downloaded (get_net_ms), the reasons given [why, n], switches mid-view, and laggy: slow often
    (LAGGY_SHARE of settled), on waits for the network, while not fetching ahead (so that fetching ahead may help).
    Reports from before Dec 6 have no reason, and count as fetching "unknown"."""
    within = lambda r: since <= r.get("time", "") and (until is None or r["time"] < until)  # noqa: E731
    last: dict = {}
    whys: dict = collections.defaultdict(collections.Counter)
    switches: collections.Counter = collections.Counter()
    for v in views:
        if v.get("editor") or not within(v):
            continue
        if v.get("event") == "tiles":
            last[v.get("view") or id(v)] = v
        elif v.get("event") == "prefetch" and v.get("view"):
            if v.get("how") == "start":
                whys[v["view"]][v.get("why") or "?"] += 1
            elif v.get("how") == "change":
                switches[v["view"]] += 1
    med = lambda xs: _pct(xs, .5) if xs else None  # noqa: E731
    rows: dict = {}
    for v in last.values():
        dev = v.get("device") or {}
        why = v.get("prefetch_why")
        fetching = "unknown" if why is None else "yes" if why in PREFETCHING else "no"
        browser = f"{dev.get('os') or '?'} {'app' if dev.get('app') else dev.get('browser') or '?'}"
        r = rows.setdefault((browser, fetching), {"browser": browser, "fetching": fetching, "n": 0, "steady": 0, "net": 0, "kept": 0,
                                                  "slow": 0, "fetched_mb": 0, "stored_mb": 0, "prefetched_mb": 0, "switches": 0,
                                                  "_net": [], "_net90": [], "_kept": [], "_tex": [], "_long1": [], "_getk": [], "_getn": [], "_why": collections.Counter()})
        num = lambda k: v[k] if isinstance(v.get(k), (int, float)) else 0  # noqa: E731
        r["n"] += 1
        for k in ("steady", "slow"):
            r[k] += num("settle_slow" if k == "slow" else k)
        r["net"] += num("settles_net"); r["kept"] += num("settles_kept")  # noqa: E702
        for k in ("fetched_mb", "stored_mb", "prefetched_mb"):
            r[k] += num(k)
        for k, into in (("settle_net_ms", "_net"), ("settle_net_p90_ms", "_net90"), ("settle_kept_ms", "_kept"), ("tex_ms", "_tex"),
                        ("long_first_ms", "_long1"), ("get_kept_ms", "_getk"), ("get_net_ms", "_getn")):
            if isinstance(v.get(k), (int, float)):
                r[into].append(v[k])
        r["_why"].update(whys.get(v.get("view")) or {why or "?": 1})
        r["switches"] += switches.get(v.get("view"), 0)
    out = []
    for r in sorted(rows.values(), key=lambda r: (-r["n"], r["browser"], r["fetching"])):
        r["net_ms"], r["net_p90_ms"], r["kept_ms"] = med(r.pop("_net")), med(r.pop("_net90")), med(r.pop("_kept"))
        r["tex_ms"], r["long_first_ms"] = med(r.pop("_tex")), med(r.pop("_long1"))
        r["get_kept_ms"], r["get_net_ms"] = med(r.pop("_getk")), med(r.pop("_getn"))
        r["why"] = r.pop("_why").most_common()
        r["laggy"] = bool(r["fetching"] != "yes" and r["steady"] >= 5 and r["slow"] >= LAGGY_SHARE * r["steady"] and r["net"] > r["kept"])
        out.append(r)
    return out


def page_views_for_data(data: Path, now: float | None = None) -> dict:
    """page_views() over each of SPANS, from a data folder's page-views.jsonl, each with the devices() meshes were viewed
    on then and the tile_lag() of big meshes' views, from its mesh-views.jsonl."""
    opened, views = read(data, PAGE_VIEWS), read(data, FILES[0])
    return {name: {**page_views(opened, since_iso(hours, now)), "devices": devices(views, since_iso(hours, now)),
                   "tile_lag": tile_lag(views, since_iso(hours, now))}
            for name, hours in SPANS.items()}


def note(s: dict, hours: float = 24, opened: dict | None = None, lag: list[dict] | None = None) -> tuple[str, str, bool] | None:
    """The summary as a notification: (title, text, whether anything in it wants looking at), or None if nothing at
    all happened. Kept under ntfy's 2000 characters. With opened (page_views()), how often the page was opened too; with
    lag (tile_lag()), the browsers whose big meshes kept them waiting on the network without fetching ahead."""
    errs, slow = s["errors"], s["slow"]
    embedded = (opened or {}).get("embedded") or {"n": 0}
    if not s["views"] and not errs["n"] and not errs["old_pages"] and not slow["n"] and not s["left"] and not (opened and opened["n"]) \
            and not embedded["n"]:
        return None
    lines = [f"{s['views']} view(s) of {s['meshes']} mesh(es) in {hours:g} h."]
    if opened and opened["n"]:
        lines.insert(0, f"The page opened {opened['n']} time(s) ({opened['new']} in new browsers), from "
                     + ", ".join(f"{c} {n}" for c, n in opened["countries"][:6]) + (", ..." if len(opened["countries"]) > 6 else "") + ".")
    if embedded["n"]:
        lines.insert(1 if opened and opened["n"] else 0, f"Embeds shown in other sites' pages: {embedded['n']} ("
                     + ", ".join(f"{h} {n}" for h, n in embedded["sites"][:4]) + (", ..." if len(embedded["sites"]) > 4 else "") + ").")
    if s["load"]:
        ld = s["load"]
        lines.append(f"Loading a mesh: median {ld['median']:g} s, 90% under {ld['p90']:g} s; {ld['slow']} over {SLOW_LOAD} s"
                     + (f", slowest {ld['worst'][1]} at {ld['worst'][0]:g} s." if ld["worst"] and ld["slow"] else "."))
    if s["first"]:
        lines.append(f"Page open to first mesh: median {s['first']['median']:g} s, 90% under {s['first']['p90']:g} s"
                     + (f" (the list of meshes: median {s['list']['median']:g} s)." if s["list"] else "."))
    if s["left"]:
        lf = s["left"]
        lines.append(f"Given up on while loading: {lf['n']} ({lf['page']} by leaving or hiding the page), median after {lf['median']:g} s.")
    if s["frames"] and s["frames"]["jerky"]:
        fr = s["frames"]
        lines.append(f"Moved badly (under {1000 // SLOW_FRAMES_MS} frames a second): {fr['jerky']} of {fr['n']} views; "
                     + ", ".join(f"{g[:50]} {n}" for g, n in fr["gpus"]) + ".")
    if errs["lost_view"]:
        lines.append(f"The 3D view lost to the graphics card (out of memory): {errs['lost_view']}.")
    if s.get("detail"):
        dt = s["detail"]
        lines.append(f"Detail views came to: {dt['full']} every face, {dt['middle']} a phone's copy, {dt['preview']} only the preview; "
                     f"{dt['over']} with more on the button as too much for the device"
                     + (f"; {dt['lost']} lost as more came, on " + ", ".join(f"{d[:50]} {n}" for d, n in dt["lost_on"]) if dt["lost"] else "") + ".")
    laggy = [r for r in lag or [] if r["laggy"]]
    if laggy:
        lines.append("Big meshes' tiles laggy without fetching ahead: " + "; ".join(
            f"{r['browser']} {r['slow']} of {r['steady']} stops over 2 s (network median {r['net_ms']:g} ms)" for r in laggy[:4]) + ".")
    if errs["n"]:
        lines.append(f"Errors: {errs['n']}" + (f" ({errs['editor']} editors')" if errs["editor"] else "") + ":")
        lines += [f"  {e['n']}x {'NEW ' if e['new'] else ''}{e['kind']}: {(e['message'] or '')[:110]}" for e in errs["top"]]
    if errs["old_pages"]:
        lines.append(f"Errors from pages older than the one served (tabs left open across a deploy): {errs['old_pages']}, as "
                     + "; ".join(f"{n}x {(m or '')[:60]}" for m, n in errs["old_top"]) + ".")
    if slow["n"]:
        lines.append(f"Requests over {SLOW_REQUEST:g} s: {slow['n']}: " + "; ".join(f"{p} {n}x (up to {m:g} s)" for p, n, m in slow["top"]))
    look = bool(any(e["new"] for e in errs["top"]) or slow["n"] or errs["lost_view"] or (s["load"] and s["load"]["slow"])
                or (s.get("detail") and s["detail"]["lost"])
                or (s["frames"] and s["frames"]["jerky"]))
    title = f"BoulderMesh's {'day' if hours == 24 else f'last {hours:g} h'}: {s['views']} views, {errs['n']} errors" + (f", {slow['n']} slow requests" if slow["n"] else "")
    return title, "\n".join(lines)[:1990], look


def since_iso(hours: float, now: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((now or time.time()) - hours * 3600))


def for_data(data: Path, hours: float = 24, now: float | None = None) -> tuple[str, str, bool] | None:
    """note() of the last `hours` from a data folder's report files."""
    views, errors, slow = (read(data, f) for f in FILES)
    since = since_iso(hours, now)
    return note(summary(views, errors, slow, since), hours, page_views(read(data, PAGE_VIEWS), since), tile_lag(views, since))
