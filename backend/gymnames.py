"""What a gym is called, from OpenStreetMap: the climbing gym mapped nearest where a gym's captures were taken.

Asked of an Overpass server (OVERPASS: the public one, a few requests a day at most from here), for the named places of
climbing in a box of about ten kilometres that the gym is somewhere in the middle of (box()): the server asked isn't
told where the gym is any nearer than that, as a wall at someone's home is a gym too. The nearest that's a building's
sort of place (indoor(): not a crag) within MATCH_M is the gym. OpenStreetMap's data is under the ODbL: a name taken
from it is said to be, on the gym's page.

The public Overpass servers are often full: on Dec 1, 2026 none of the three answered from hal or from the site's
server in most tries (one did, in 43 s). So when none answers, OpenStreetMap's own search (Nominatim, NOMINATIM) is
asked for places named for climbing in the same box: it finds a gym only if its name says so ("… Climbing Gym", not
"Mission Cliffs"), so its finding none settles nothing, and Overpass is asked again another time. Its reverse lookup
is no use here: it gives the nearest place of any kind (a car park, the shop next door).
"""
from __future__ import annotations

import json
import math
import time
import urllib.parse
import urllib.request

# asked in turn until one answers: the public servers are often full (all three were on Dec 1, 2026), and nothing here is in a hurry
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
NOMINATIM = "https://nominatim.openstreetmap.org/search"
NOMINATIM_WORDS = ("climbing", "bouldering", "boulders")       # what its search is asked for, a second apart (its limit)
GRID_DEG = 0.05         # the box asked about is centred on the nearest point of a grid this fine, and reaches this far
MATCH_M = 150.0         # a gym is the mapped one nearest it within this: a phone's fix indoors, and a big building's middle
AGAIN_S = 30 * 86400    # a gym nothing was found for is asked about again after this long (it may be mapped by then)
OUTDOORS = {"crag", "boulder", "area", "route", "route_bottom", "route_top", "site"}


def box(lat: float, lng: float) -> tuple[float, float, float, float]:
    """(south, west, north, east) of the box asked about for a place: the same for every place within GRID_DEG / 2 of
    one grid point, with the place at least that far inside it."""
    la, lo = round(lat / GRID_DEG) * GRID_DEG, round(lng / GRID_DEG) * GRID_DEG
    return (round(la - GRID_DEG, 4), round(lo - GRID_DEG, 4), round(la + GRID_DEG, 4), round(lo + GRID_DEG, 4))


def query(lat: float, lng: float) -> str:
    s, w, n, e = box(lat, lng)
    return f'[out:json][timeout:25];nwr["sport"~"climbing|bouldering"]["name"]({s},{w},{n},{e});out center tags 200;'


def indoor(tags: dict) -> bool:
    """Whether a place of climbing is a gym's sort: a sports centre or a building, not a crag or a boulder outdoors."""
    if tags.get("natural") or tags.get("climbing") in OUTDOORS or tags.get("indoor") == "no":
        return False
    return (tags.get("leisure") in ("sports_centre", "fitness_centre", "sports_hall", "fitness_station") or bool(tags.get("building"))
            or tags.get("indoor") == "yes" or bool(tags.get("amenity")) or bool(tags.get("shop")))


def nearest(elements: list[dict], lat: float, lng: float, within_m: float = MATCH_M) -> dict | None:
    """The gym among Overpass's elements nearest a place: {name, osm: "way/123", m: how far, lat, lng}; None if none
    is within within_m."""
    best = None
    for el in elements or []:
        tags = el.get("tags") or {}
        at = el.get("center") or el
        name = " ".join(str(tags.get("name") or "").split())[:80]
        if not name or not indoor(tags) or at.get("lat") is None or at.get("lon") is None:
            continue
        m = _metres(lat, lng, float(at["lat"]), float(at["lon"]))
        if m <= within_m and (best is None or m < best["m"]):
            best = {"name": name, "osm": f"{el.get('type')}/{el.get('id')}", "m": round(m), "lat": float(at["lat"]), "lng": float(at["lon"])}
    return best


def _metres(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    k = math.pi / 180
    x = (lng2 - lng1) * k * math.cos((lat1 + lat2) / 2 * k)
    return 6371000.0 * math.hypot(x, (lat2 - lat1) * k)


def by_name(lat: float, lng: float, agent: str = "BoulderMesh", timeout: float = 30.0, url: str = NOMINATIM, apart_s: float = 1.1) -> dict | None:
    """The gym at a place among those Nominatim's search finds by their names (NOMINATIM_WORDS) in the place's box;
    None if none is: which doesn't say there's none mapped. Raises OSError or ValueError as lookup() does."""
    s, w, n, e = box(lat, lng)
    found = []
    for i, word in enumerate(NOMINATIM_WORDS):
        if i:
            time.sleep(apart_s)
        ask = urllib.parse.urlencode({"q": word, "viewbox": f"{w},{n},{e},{s}", "bounded": 1, "format": "jsonv2", "extratags": 1, "limit": 40})
        with urllib.request.urlopen(urllib.request.Request(f"{url}?{ask}", headers={"User-Agent": agent}), timeout=timeout) as r:
            got = json.loads(r.read())
        if not isinstance(got, list):
            raise ValueError("not Nominatim's answer")
        for x in got:       # as Overpass would give it
            tags = {**(x.get("extratags") or {}), "name": x.get("name"), str(x.get("category")): x.get("type")}
            if "climbing" in str(tags.get("sport") or "") or "bouldering" in str(tags.get("sport") or ""):
                found.append({"type": x.get("osm_type"), "id": x.get("osm_id"), "lat": x.get("lat"), "lon": x.get("lon"), "tags": tags})
    return nearest(found, lat, lng)


def lookup(lat: float, lng: float, agent: str = "BoulderMesh", timeout: float = 60.0, urls: tuple[str, ...] = OVERPASS, named=by_name) -> dict | None:
    """Ask for the gym at a place (nearest()), of each Overpass server in turn until one answers; if none does, the
    one Nominatim finds by its name (named: by_name()). Raises OSError (urllib's) or ValueError if nothing could be
    asked, or only Nominatim and it found none: nothing is known then, which isn't that there's none."""
    last: Exception = OSError("no server to ask")
    for url in urls:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query(lat, lng)}).encode(), headers={"User-Agent": agent})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                got = json.loads(r.read())
            if not isinstance(got, dict) or not isinstance(got.get("elements"), list):
                raise ValueError("not Overpass's answer")
            return nearest(got["elements"], lat, lng)
        except (OSError, ValueError) as e:
            last = e
    found = named(lat, lng, agent) if named else None
    if found:
        return found
    raise last


if __name__ == "__main__":
    import sys
    print(lookup(float(sys.argv[1]), float(sys.argv[2])))
