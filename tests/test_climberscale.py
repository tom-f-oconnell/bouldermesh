#!/usr/bin/env python3
"""Climbers' factors (climberscale.py) learned across meshes, and whose channel's stated size is a video's climber's
(scale.channel_is_climber()). Offline, on made-up estimates."""
from __future__ import annotations

import math
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import climberscale as cs  # noqa: E402
import scale  # noqa: E402

# ------------------------------------------------------------------ whose size a channel states
assert scale.channel_is_climber(None, "Ankur Singhal"), "a video naming no one is its channel's"
assert not scale.channel_is_climber("Sylvia Hartanto", "Ankur Singhal")
assert scale.channel_is_climber("Ashley Swenson", "Ashley Swenson Climbing")
assert scale.channel_is_climber("climberviking", "Climber Viking"), "a handle written as one word"
assert not scale.channel_is_climber("Tao", "BetaDistribution")
assert scale.channel_is_climber("Tao", "BetaDistribution", "Tao"), "the admin page said who climbs in the channel"
assert not scale.channel_is_climber("Ka Wo", "BetaDistribution", "Tao")
row = {"url": "u", "height_cm": None, "channel_height_cm": 160.0, "channel_ape_index_cm": 3.0, "climber": "Tao", "channel_name": "BetaDistribution"}
assert scale.own_sizes(row)["channel_height_cm"] is None and scale.own_sizes(row)["channel_ape_index_cm"] is None
assert scale.own_sizes({**row, "climber": None})["channel_height_cm"] == 160.0

# ------------------------------------------------------------------ keys
assert cs.key_of("Ashley  Swenson", "c1", "u") == cs.key_of("ashley swenson", None, "v") == "climber:ashley swenson"
assert cs.key_of(None, "c1", "u") == "channel:c1" and cs.key_of(None, None, "u") == "video:u"

# ------------------------------------------------------------------ factors
# 12 rocks, each with a true size; climber A's videos read 12% high everywhere, B's and C's right, each with noise
rng = random.Random(1)
meshes, keys = {}, {}
for i in range(12):
    true = rng.uniform(0.5, 2.0)
    ests = []
    for who, off in (("A", 0.12), ("B", 0.0), ("C", 0.0)):
        url = f"{who}{i}"
        keys[url] = cs.key_of(who, None, url)
        ests.append({"kind": "video", "group": url, "metres_per_unit": true * math.exp(off + rng.gauss(0, 0.02)), "sd": 0.12})
    ests.append({"kind": "stated", "group": "type", "metres_per_unit": true * math.exp(rng.gauss(0, 0.2)), "sd": 0.33})
    meshes[f"m{i}"] = ests
learned = cs.factors(meshes, keys)
fa = learned["climber:a"]
assert set(fa) == set(meshes), "a factor for each of A's meshes"
for mid, (f, n) in fa.items():
    assert n == 11 and 0.12 * 11 / 15 * 0.8 < f < 0.12 * 11 / 15 * 1.2, (mid, f, n)    # shrunk by 11 / (11 + SHRINK)
assert all(abs(f) < 0.03 for f, _ in learned["climber:b"].values()), learned["climber:b"]

fixed = cs.corrected(meshes["m0"], "m0", keys, learned)
a = next(e for e in fixed if e["group"] == "A0")
assert a["raw_metres_per_unit"] == meshes["m0"][0]["metres_per_unit"] and a["climber"]["key"] == "climber:a" and a["climber"]["meshes"] == 11
assert a["metres_per_unit"] < a["raw_metres_per_unit"], "A reads high, so is brought down"
assert fixed[3] is meshes["m0"][3], "other kinds untouched"
again = cs.corrected(fixed, "m0", keys, learned)
assert abs(again[0]["metres_per_unit"] - a["metres_per_unit"]) < 1e-12, "correcting twice is correcting once"
assert cs.corrected(fixed, "m0", keys, {})[0]["metres_per_unit"] == a["raw_metres_per_unit"] and "climber" not in cs.corrected(fixed, "m0", keys, {})[0]

# each mesh's own videos never count toward its factor: one mesh far off moves only the others'
meshes["m0"][0]["metres_per_unit"] *= 3
moved = cs.factors(meshes, keys)["climber:a"]
assert abs(moved["m0"][0] - fa["m0"][0]) < 1e-9, "m0's factor is learned without m0"

# a climber off by one amount in some videos and another in others (the method failing there, or two people): no factor
for i, ests in enumerate(meshes.values()):
    true = ests[1]["metres_per_unit"]
    keys[f"D{i}"] = cs.key_of("D", None, f"D{i}")
    ests.append({"kind": "video", "group": f"D{i}", "metres_per_unit": true * (0.6 if i % 2 else 1.0), "sd": 0.12})
assert "climber:d" not in cs.factors(meshes, keys)

# too few meshes: no factor
few = {m: e for m, e in list(meshes.items())[:cs.MIN_MESHES]}
assert not cs.factors(few, keys), "a climber in MIN_MESHES meshes has only MIN_MESHES - 1 others for each"
print("ok")

# ------------------------------------------------------------------ heights
# A, taken to be 174 cm, reads 12% high: shorter than that, as their bones stretch over more of the rock
tall = {mid: [{**e, "height_cm": 174.0} if e["kind"] == "video" else e for e in ests] for mid, ests in meshes.items()}
hs = cs.heights(tall, keys, learned)
assert 174 * math.exp(-0.12) < hs["climber:a"]["cm"] < 174 * math.exp(-0.12 * 0.5), hs["climber:a"]    # drawn toward 174 by how sure it is
assert abs(hs["climber:b"]["cm"] - 174) < 3 and hs["climber:b"]["meshes"] == 12 and 0 < hs["climber:b"]["pm"] < 8, hs["climber:b"]
few = {mid: ests for mid, ests in list(tall.items())[:cs.HEIGHT_MESHES - 1]}
assert cs.heights(few, keys) == {}, "too few meshes say less than a guess"
assert cs.heights(meshes, keys) == {}, "estimates that don't say whom they took the climber to be say nothing"
