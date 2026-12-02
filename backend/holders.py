"""Who holds the copyright in the photos placed in the site's meshes, and which of them to ask for permission first.

Nearly every placed photo is a YouTube frame under YouTube's standard licence, or a web image, so a mesh's texture
is clearly free to show only once every holder of its photos allows it (policy.py). rank() lists the holders by what
asking each would free: holders are taken one at a time, each the one whose permission would make the most meshes
wholly permitted given those taken before it, or failing any, the one nearest to freeing most (a greedy set cover).
Holders whose meshes are free already, or wait on one who declined, come last, by how many meshes they supply half or
more of the photos of (which retexture.py's permitted-only colouring would then mostly cover), then by photos.

A YouTube channel's permission, once given, is a licence on its frames and thumbnails (grant_licence()): "ongoing"
covers its uploads from any date, "uploads so far" those uploaded by the day it was given.
"""
from __future__ import annotations

import collections
import time
from typing import Callable
from urllib.parse import urlparse

from provenance import thumbnail_video

STATES = ("to ask", "asked", "granted: ongoing", "granted: uploads so far", "declined", "leave")   # "leave": not to be asked
GRANTED = ("granted: ongoing", "granted: uploads so far")
NOT_ASKABLE = {
    "mountainproject": "each photo is its own Mountain Project user's, who isn't recorded, and Mountain Project's terms forbid "
                       "derivative works whatever they say",
    "web": "a web image's holder is whoever took it, not the site it was found on (Kaya's and reddit's are their users')",
}
def grant_covers(grant: dict, upload_date: str | None) -> bool:
    """Whether a channel's grant ({status, granted}) covers a video uploaded on upload_date (YYYYMMDD, None unknown)."""
    if grant.get("status") == "granted: ongoing":
        return True
    if grant.get("status") != "granted: uploads so far" or not upload_date:
        return False
    return upload_date <= time.strftime("%Y%m%d", time.localtime(grant.get("granted") or 0))


def grant_licence(grant: dict) -> str:
    """The licence a grant puts on a channel's frames (policy.permitted() takes "permission from" as permitted)."""
    return f"permission from {grant.get('name') or 'the channel'} ({time.strftime('%Y-%m-%d', time.localtime(grant.get('granted') or 0))})"


def holder(entry: dict, videos: Callable[[str], dict | None]) -> dict:
    """Who holds a photo's copyright, as far as can be told: {key, name, source, link, video}. A YouTube frame's or
    thumbnail's is its video's channel (by id where the video's details are known, else by the uploader's name)."""
    src, url = entry.get("source"), entry.get("url")
    video = url if src == "youtube" else thumbnail_video(entry)
    if video:
        info = videos(video) or {}
        name = info.get("uploader") or (entry.get("credit") if src == "youtube" else None)
        cid = info.get("channel_id")
        key = f"yt:{cid}" if cid else f"yt-name:{name}" if name else "yt-unknown"
        link = f"https://www.youtube.com/channel/{cid}" if cid else info.get("channel_url")
        return {"key": key, "name": name or "uploader not known yet", "source": "youtube", "link": link, "video": video}
    if src == "mountainproject":
        return {"key": "mountainproject", "name": "Mountain Project users", "source": "mountainproject", "link": None, "video": None}
    if src == "ddg":
        site = urlparse(entry.get("page") or url or "").netloc.removeprefix("www.") or "an unknown site"
        return {"key": f"web:{site}", "name": site, "source": "web", "link": None, "video": None}
    who = entry.get("credit") or "not recorded"
    return {"key": f"{src}:{who}", "name": who, "source": src or "other", "link": None, "video": None}


def rank(records: dict[str, dict], videos: Callable[[str], dict | None], permitted: Callable[[dict], bool],
         given: dict[str, str] | None = None) -> dict:
    """The holders of what the meshes' photos need permission for, those to ask first first.

    Args:
        records: provenance.load()'s record of each mesh, by its id, with grants applied (a photo permitted by
            one is marked "granted").
        videos: what's known of a video by its address (as for provenance.load).
        permitted: policy.permitted.
        given: each holder's status by key (STATES), where it isn't "to ask": granted ones count as freed from the
            start, declined or left ones are never taken.

    Returns:
        {meshes, free: meshes needing no permission, freed: meshes freed by grants so far, holders: [{key, name,
        source, link, photos, meshes, videos, majority, alone, gain, total, mesh_ids: those it supplies most of
        first}]}, gain the meshes taking it would free in the greedy order and total the meshes free then.
    """
    given = given or {}
    by: dict[str, dict] = {}
    left: dict[str, set] = {}       # by mesh: the holders whose photos in it are still to be permitted
    free = freed = 0
    for mid, rec in records.items():
        photos = (rec or {}).get("photos") or []
        counts: collections.Counter = collections.Counter()
        need = set()
        for p in photos:
            if permitted(p) and not p.get("granted"):
                continue
            h = holder(p, videos)
            row = by.setdefault(h["key"], {**{k: h[k] for k in ("key", "name", "source", "link")}, "photos": 0, "_meshes": collections.Counter(),
                                           "_videos": set()})
            row["photos"] += 1
            row["_meshes"][mid] += 1
            if h["video"]:
                row["_videos"].add(h["video"])
            counts[h["key"]] += 1
            if not p.get("granted"):    # a channel's uploads since it gave "uploads so far" still need it
                need.add(h["key"])
        for k, n in counts.items():
            if n * 2 >= len(photos):
                by[k]["majority"] = by[k].get("majority", 0) + 1
        if need:
            left[mid] = need
        elif counts:
            freed += 1
        else:
            free += 1
    never = {k for k, st in given.items() if st in ("declined", "leave")}
    for k, row in by.items():
        row["alone"] = sum(1 for s in left.values() if s == {k})
    order, total = [], free + freed
    left = {m: s for m, s in left.items() if not s & never}
    while left:     # the next holder: the one that alone stands between the most meshes and being free, or else the
        #             one nearest to freeing most (each mesh it's in counting as one over how many it waits on)
        sole = collections.Counter(next(iter(s)) for s in left.values() if len(s) == 1)
        if sole:
            best = max(sole, key=lambda k: (sole[k], by[k]["photos"]))
        else:
            near: collections.Counter = collections.Counter()
            for s in left.values():
                for k in s:
                    near[k] += 1 / len(s)
            best = max(near, key=lambda k: (near[k], by[k]["photos"]))
        total += sole[best]
        by[best].update(gain=sole[best], total=total)
        order.append(best)
        left = {m: s - {best} for m, s in left.items() if s - {best}}
    rest = sorted((k for k in by if k not in order), key=lambda k: (-by[k].get("majority", 0), -by[k]["photos"]))
    out = []
    for k in order + rest:
        row = by[k]
        ms = row.pop("_meshes")
        out.append({**row, "meshes": len(ms), "videos": len(row.pop("_videos")), "majority": row.get("majority", 0),
                    "gain": row.get("gain", 0), "total": row.get("total"), "status": given.get(k, "to ask"),
                    "mesh_ids": [m for m, _ in sorted(ms.items(), key=lambda x: -x[1] / max(1, len(records[x[0]]["photos"])))]})
    return {"meshes": len(records), "free": free, "freed": freed, "holders": out}
