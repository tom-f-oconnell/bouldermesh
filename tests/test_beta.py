#!/usr/bin/env python3
"""Finding holds from climbers' hands and feet: cameras, rays, contacts and roles, on data built here.
Offline: the pose model and videos aren't used."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
try:
    import numpy as np
except ImportError:
    print("numpy not installed: skipping")
    sys.exit(0)
import beta  # noqa: E402
import codestamp  # noqa: E402

analyse_video = beta.analyse_video      # as it is: finding beta in a mesh's videos is tried with it stood in for, below

close = lambda a, b, tol=1e-6: np.allclose(np.asarray(a, float), np.asarray(b, float), atol=tol)  # noqa: E731

# a camera 5 units in front of the origin, looking along +Z at it, with some radial distortion
cam = {"q": [1.0, 0.0, 0.0, 0.0], "t": [0.0, 0.0, 5.0], "lens": {"model": 2, "width": 640, "height": 480, "params": [500.0, 320.0, 240.0, 0.05]}}
X = [0.4, -0.3, 0.0]
uv = beta.project(cam, (640, 480), X)
origin, d = beta.camera_ray(cam, (640, 480), uv)
assert close(origin, [0, 0, -5]) and abs(np.linalg.norm(d) - 1) < 1e-9
s = (X[2] - origin[2]) / d[2]
assert close(origin + s * d, X, 1e-5), (origin + s * d, X)
uv2 = beta.project(cam, (1280, 960), X)
assert close(uv2, [2 * uv[0], 2 * uv[1]], 1e-6), "a photo at twice the size scales the lens with it"
assert beta.project(cam, (640, 480), [0, 0, -6]) is None, "behind the camera"
assert beta.lens({"q": [1, 0, 0, 0], "t": [0, 0, 0]}, (640, 480))[4], "without a lens kept, an approximate one"

# a ray meets the nearest of two squares, and misses beside them
V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, -1], [1, 0, -1], [1, 1, -1], [0, 1, -1]], float)
F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]])
mesh = beta.Mesh(V, F)
assert close(mesh.hit(np.array([0.25, 0.6, 2.0]), np.array([0, 0, -1.0])), [0.25, 0.6, 0]), "the nearer square"
assert mesh.hit(np.array([1.5, 0.5, 2.0]), np.array([0, 0, -1.0])) is None
assert mesh.hit(np.array([0.5, 0.5, 2.0]), np.array([0, 0, 1.0])) is None, "not behind the ray's start"

# contacts: runs of frames that hardly move, long enough
track = [(0.5, [0, 0, 0]), (1.0, [0.001, 0, 0]), (1.5, [0.002, 0, 0]), (2.0, [0.5, 0, 0]), (2.5, None),
         (3.0, [1, 1, 0]), (3.5, [1, 1.001, 0]), (4.0, [2, 2, 0])]
found = beta.contacts(track, still=0.01, min_frames=2)
assert [(c["t0"], c["t1"]) for c in found] == [(0.5, 1.5), (3.0, 3.5)], found
assert close(found[0]["p"], [0.001, 0, 0])
assert beta.contacts(track, still=0.01, min_frames=4) == [], "too short to count"

# roles: first hands start, last hands finish, other hands hand holds, feet alone foot holds, the ground not a hold
A, B, C, D, E, G = [0, 1, 0], [0.5, 1.5, 0], [0, 3, 0], [1, 2, 0], [0.5, 0.6, 0], [0.3, 0.0, 0]
c = lambda t0, t1, p: {"t0": t0, "t1": t1, "p": p}  # noqa: E731
got = beta.holds({"lh": [c(1, 3, A), c(5, 6, B), c(10, 12, C)], "rh": [c(1.2, 4, A), c(6, 7, D), c(11, 12, C)],
                  "lf": [c(0, 9, G), c(2, 4, E)], "rf": [c(7, 8, B)]}, radius=0.1, ground=0.0, ground_margin=0.2)
roles = {tuple(h["p"]): h["role"] for h in got}
assert roles == {tuple(map(float, A)): "start", tuple(map(float, B)): "hand", tuple(map(float, D)): "hand",
                 tuple(map(float, C)): "finish", tuple(map(float, E)): "foot"}, roles
b = next(h for h in got if h["role"] == "hand" and close(h["p"], B))
assert {x["limb"] for x in b["contacts"]} == {"lh", "rf"}, "a hand hold used as a foot stays a hand hold"
assert all(not close(h["p"], G) for h in got), "standing on the ground isn't a hold"
assert beta.holds({}, radius=0.1) == []
assert [h["role"] for h in beta.holds({"rf": [c(1, 2, E)]}, radius=0.1)] == ["foot"]

# goes: the one whose climber rose most gives the roles, its finish where they came down; one that never rose is stray
hold = lambda p, *cs: {"p": p, "contacts": [{"limb": l, "t0": t0, "t1": t1} for l, t0, t1 in cs]}  # noqa: E731
H = [hold([0, 1, 0], ("lh", 1, 3), ("rh", 1, 3)),     # 0: start
     hold([0, 2, 0], ("lh", 4, 6)),                    # 1: on the way up
     hold([0, 3, 0], ("lh", 7, 9), ("rh", 7, 9)),     # 2: the top
     hold([0, 2, 0.1], ("rh", 12, 13)),                # 3: downclimbing: not the finish
     hold([0, 0.1, 1], ("lh", 40, 50), ("rh", 40, 50))]   # 4: something at the rock's foot, a go later
centre = [[[t, 0, y, 0] for t, y in [(1, 0), (2, 0), (3, 0.3), (4, 0.6), (5, 1), (6, 1.4), (7, 1.8), (8, 2), (9, 2),
                                      (10, 1.8), (11, 1.2), (12, 0.8), (13, 0.5), (14, 0.2), (15, 0)]],
          [[t, 0, 0.05, 1] for t in range(40, 51)]]
given, stray = beta.by_goes(H, centre)
assert given[:4] == ["start", "hand", "finish", "hand"] and stray == {4}, (given, stray)
assert [h.get("off", False) for h in beta.settled(H, centre)] == [False] * 4 + [True]
assert beta.roles([h["contacts"] for h in H])[3:] == ["hand", "finish"], "by when alone, the last hands finish"
assert beta.by_goes(H, []) == (beta.roles([h["contacts"] for h in H]), set()), "no centre track: as before"
flat = [[[t, 0, 0.5, 0] for t in range(1, 16)]]      # a traverse: never rises, so nothing comes down
assert beta.by_goes(H[:4], flat)[0] == beta.roles([h["contacts"] for h in H[:4]])

with tempfile.TemporaryDirectory() as tmp:     # beta found before: settled once, from what it kept
    d = pathlib.Path(tmp)
    beta.save(d, {"status": "done", "videos": [{"url": "u", "holds": [{**h, "id": i, "role": r} for i, (h, r) in enumerate(
        zip(H, beta.roles([h["contacts"] for h in H])))], "centre": centre}, {"url": "v", "holds": [], "centre": []}, {"url": "w", "holds": []}]})
    assert beta.settle_goes(d) == 2 and beta.settle_goes(d) == 0
    v = beta.load(d)["videos"][0]
    assert [h["role"] for h in v["holds"]][:4] == given[:4] and v["holds"][4].get("stray") and v["goes"] == beta.GOES_VERSION

# hands reach past the wrist along the forearm; feet are their toes, or ankles without them
kp, sc = np.zeros((26, 2)), np.ones(26)
kp[7], kp[9] = [100, 100], [100, 200]      # left elbow above the wrist
kp[20], kp[15] = [300, 400], [310, 380]    # left big toe, ankle
pts = beta.limb_points(kp, sc)
assert close(pts["lh"], [100, 200 + 100 * beta.HAND_REACH]) and close(pts["lf"], [300, 400]), pts
sc[20] = 0.0
assert close(beta.limb_points(kp, sc)["lf"], [310, 380])
sc[7] = 0.0
assert beta.limb_points(kp, sc)["lh"] is None, "no elbow, no forearm to reach along"

# how much of a video is looked at closely: all of its first LEAST_SECONDS, then while someone is on the rock; the
# rest is dozed through (the whole of it gone through is further down)
assert not beta.dozes(beta.LEAST_SECONDS - 1, None) and beta.dozes(beta.LEAST_SECONDS, None), "nobody placed by then: dozing"
assert not beta.dozes(200, 200 - beta.IDLE_SECONDS + 1) and beta.dozes(200, 200 - beta.IDLE_SECONDS), "once they're off it that long"
assert not beta.dozes(100, 10) and beta.MAX_SECONDS > beta.LOOKED_BEFORE > beta.LEAST_SECONDS

# the people in a frame: those found well, the largest first (who of them is the climber is further down)
big, small = np.zeros((26, 2)), np.zeros((26, 2))
big[:, 0], big[:, 1] = np.linspace(0, 200, 26), np.linspace(0, 400, 26)
small[:, 0], small[:, 1] = np.linspace(500, 560, 26), np.linspace(500, 620, 26)
assert [one["at"][0] < 300 for one in beta.people(np.array([small, big]), np.ones((2, 26)))] == [True, False]
assert [one["at"][0] > 300 for one in beta.people(np.array([small, big]), np.vstack([np.ones(26), np.zeros(26)]))] == [True], "only one found well"
assert beta.people(np.zeros((0, 26, 2)), np.zeros((0, 26))) == []

# holds marked by hand are checked
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    assert beta.load_holds(d) == {"holds": []}
    saved = beta.save_holds(d, [{"p": [1, 2, 3], "role": "start"}, {"p": [0.5, 0, 0], "role": "foot"}])
    bare = lambda holds: [{"p": h["p"], "role": h["role"]} for h in holds]      # noqa: E731
    assert beta.load_holds(d)["holds"] == saved["holds"] and bare(saved["holds"]) == [{"p": [1.0, 2.0, 3.0], "role": "start"}, {"p": [0.5, 0.0, 0.0], "role": "foot"}]
    # each hold has an id, the same whenever a hold there is read, and kept when it's given; how far round it reaches is kept within limits
    assert [h["id"] for h in saved["holds"]] == [beta.hold_id([1, 2, 3]), beta.hold_id([0.5, 0, 0])] and len(saved["holds"][0]["id"]) == 8
    again = beta._checked([{"p": [1, 2, 3.5], "role": "hand", "id": saved["holds"][0]["id"], "r_m": 0.5}, {"p": [1, 2, 3.5], "role": "hand", "id": saved["holds"][0]["id"]},
                           {"p": [4, 4, 4], "role": "foot", "id": "not an id", "r_m": 0.05}])
    assert again[0]["id"] == saved["holds"][0]["id"] and again[0]["r_m"] == beta.HOLD_R_MOST and again[1]["id"] != again[0]["id"] and "r_m" not in again[1]
    assert again[2]["id"] == beta.hold_id([4, 4, 4]) and again[2]["r_m"] == 0.05
    for bad in ([{"p": [1, 2], "role": "start"}], [{"p": [1, 2, 3], "role": "crimp"}], [{"p": "x", "role": "hand"}]):
        try:
            beta.save_holds(d, bad)
            raise AssertionError(f"accepted {bad}")
        except ValueError:
            pass
    # sets of beta: the holds marked before there were sets are the first; new ones blank, or copies of a set or of a video's
    (first,) = beta.load_sets(d)
    assert first["name"] == "Marked holds" and first["holds"] == saved["holds"] and (d / beta.SETS_FILE).exists()
    with tempfile.TemporaryDirectory() as old:
        old = pathlib.Path(old)
        (old / beta.HOLDS_FILE).write_text(json.dumps({"holds": [{"p": [1, 2, 3], "role": "hand"}], "updated": 5.0}))
        (legacy,) = beta.load_sets(old)
        assert legacy["id"] == "marked" and bare(legacy["holds"]) == [{"p": [1.0, 2.0, 3.0], "role": "hand"}] and not (old / beta.SETS_FILE).exists(), "read as a set, not rewritten"
        assert beta.save_holds(old, [])["holds"] == [] and beta.load_sets(old)[0]["id"] == "marked" and (old / beta.SETS_FILE).exists(), "kept as one once changed"
    blank = beta.new_set(d, author="  tom  ")
    assert blank["name"] == "Beta" and blank["holds"] == [] and blank["author"] == "tom" and blank["from"] is None and len(blank["id"]) == 8
    assert beta.new_set(d)["name"] == "Beta 2" and beta.new_set(d, name="Sit start", climb="c1")["climb"] == "c1"
    copy = beta.new_set(d, source={"set": first["id"]})
    assert copy["name"] == "Marked holds (copy)" and copy["holds"] == first["holds"] and copy["from"] == {"set": first["id"]} and copy["holds"] is not first["holds"]
    beta.save(d, {"status": "done", "videos": [{"url": "https://example.org/v", "tag": "abcd1234", "title": "A send",
                                                "holds": [{"p": [0, 1, 2], "role": "start", "limbs": ["lh"]}, {"p": [0, 2, 2], "role": "odd"}]}]})
    seen = beta.new_set(d, source={"video": "abcd1234"})
    assert seen["name"] == "From A send" and bare(seen["holds"]) == [{"p": [0.0, 1.0, 2.0], "role": "start"}] and seen["from"] == {"video": "https://example.org/v"}
    beta.save(d, {"status": "done", "videos": [{"url": "https://example.org/w", "tag": "efgh5678", "title": "Flash", "uploader": "Climber",
                                                "holds": [{"p": [0, 1, 2], "role": "start"}]}]})
    by = [beta.new_set(d, source={"video": "efgh5678"}), beta.new_set(d, source={"video": "efgh5678"}, names="title")]
    assert [s["name"] for s in by] == ["From Climber", "From Flash"] and all(beta.delete_set(d, s["id"]) for s in by)
    beta.save(d, {"status": "done", "videos": [{"url": "https://example.org/v", "tag": "abcd1234", "title": "A send",
                                                "holds": [{"p": [0, 1, 2], "role": "start", "limbs": ["lh"]}, {"p": [0, 2, 2], "role": "odd"}]}]})
    # a video's name: by uploader (an editor's label first) or by title, each falling back to the other
    v = {"title": "Flash", "uploader": "Climber", "label": "Alex"}
    assert beta.video_name(v) == "Alex" and beta.video_name(v, "title") == "Flash" and beta.video_name({"title": "Flash"}) == "Flash"
    assert beta.video_name({"uploader": "Climber"}, "title") == "Climber" and beta.video_name({}) is None
    assert beta.video_name({"title": "Flash", "uploader": "mellow", "climber": "Ann"}) == "Ann" and beta.video_name({"title": "Flash", "climber": "Ann"}, "title") == "Flash"
    for bad in ({"set": "nope"}, {"video": "nope"}):
        try:
            beta.new_set(d, source=bad)
            raise AssertionError(f"copied {bad}")
        except ValueError:
            pass
    changed = beta.update_set(d, copy["id"], {"name": "Left exit", "holds": copy["holds"] + [{"p": [9, 9, 9], "role": "finish"}], "climb": "c2"})
    assert changed["name"] == "Left exit" and len(changed["holds"]) == 3 and changed["climb"] == "c2" and changed["updated"] >= copy["updated"]
    assert beta.load_holds(d)["holds"] == saved["holds"], "the first set is untouched by the others"
    try:
        beta.update_set(d, copy["id"], {"holds": [{"p": [1], "role": "start"}]})
        raise AssertionError("accepted a bad hold")
    except ValueError:
        pass
    assert [s["name"] for s in beta.load_sets(d)] == ["Marked holds", "Beta", "Beta 2", "Sit start", "Left exit", "From A send"]
    assert beta.delete_set(d, blank["id"]) and not beta.delete_set(d, blank["id"]) and len(beta.load_sets(d)) == 5
    beta.save(d, {"status": "running", "videos": [{"holds": [{}, {}]}]})
    assert beta.summary(beta.load(d)) == {"status": "running", "progress": None, "at": None, "note": None, "waiting": None, "videos": 1, "holds": 2, "listed": 1,
                                         "waiting_videos": 0, "again": 0}
    beta.carry_on(d)
    assert beta.load(d)["status"] == "queued" and beta.load(d)["resume"], "a restart queues it again, keeping what's done"
    assert beta.brief(d) == {"status": "queued", "ahead": None, "queued": None, "machine_wait": None, "again": None, "finished": None, "at": None, "waiting_videos": ()}
    b = beta.brief(d)
    b["status"] = "changed"
    assert beta.brief(d)["status"] == "queued", "a caller's copy, not the cached one"
    beta.save(d, {"status": "done", "videos": [], "waiting_videos": ["u"]})
    assert beta.brief(d)["status"] == "done" and beta.brief(d)["waiting_videos"] == ("u",), "read again once the file changes"
    assert beta.videos(d) == {}, "no record of its photos"

# --- untextured meshes: the PLY a reconstruction keeps when texturing fails, binary or ASCII ---------------------
import pipeline  # noqa: E402
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    try:
        beta.Mesh.load(d)
        raise AssertionError("nothing to read")
    except ValueError:
        pass
    pipeline.write_ply(d / "mesh.ply", [(0, 0, 0), (2, 0, 0), (0, 2, 0), (2, 2, 0)], [(9, 9, 9)] * 4, [(0, 1, 2), (1, 3, 2)])
    m = beta.Mesh.load(d)
    assert m.F.tolist() == [[0, 1, 2], [1, 3, 2]] and close(m.V[3], [2, 2, 0]), (m.V, m.F)
    assert close(m.hit([0.5, 0.5, 5], [0, 0, -1]), [0.5, 0.5, 0]), "rays meet it like a GLB's"
    (d / "q.ply").write_text("ply\nformat ascii 1.0\nelement vertex 4\nproperty float x\nproperty float y\nproperty float z\n"
                             "element face 1\nproperty list uchar int vertex_indices\nend_header\n0 0 0\n1 0 0\n1 1 0\n0 1 0\n4 0 1 2 3\n")
    V, F = beta.read_ply(d / "q.ply")
    assert F.tolist() == [[0, 1, 2], [0, 2, 3]] and V.shape == (4, 3), "a quad becomes two triangles"

# --- the climber's centre: halfway between shoulders' and hips' middles, cast onto the mesh, and added to old beta ---
kp, sc = np.zeros((26, 2)), np.ones(26)
kp[5], kp[6], kp[11], kp[12] = [100, 100], [140, 100], [104, 200], [136, 200]
assert close(beta.centre_point(kp, sc), [120, 150])
sc[11] = 0.1
assert beta.centre_point(kp, sc) is None, "no hip, no centre"
line = [[i * 0.5, i * 0.01, 0, 0] for i in range(8)]
spiked = line[:3] + [[1.5, 0.03, 5, 0]] + line[4:]
assert beta.despike(spiked, 0.1) == line[:3] + line[4:], "a point far off its neighbours' line goes"
assert beta.despike(line, 0.1) == line, "a steady track is untouched"
assert beta.despike([[0, 0, 0, 0], [5, 9, 9, 9]], 0.1) == [[0, 0, 0, 0], [5, 9, 9, 9]], "nothing near in time to tell by"
far = [[t, 5, 0, 0] for t in (4.0, 4.5)]
later = [[t, 0.1, 0, 0] for t in (9.0, 9.5, 10.0)]
assert beta.pieces(line + far + later, 0.1) == [line, later], "broken at gaps and jumps, short pieces dropped"
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    pipeline.write_ply(d / "mesh.ply", [(-2, -2, 0), (2, -2, 0), (-2, 2, 0), (2, 2, 0)], [(9, 9, 9)] * 4, [(0, 1, 2), (1, 3, 2)])
    u, v = beta.project(cam, (640, 480), X)
    kp = [[0, 0]] * 26
    kp[5], kp[6], kp[11], kp[12] = [u - 10, v - 20], [u + 10, v - 20], [u - 10, v + 20], [u + 10, v + 20]
    frames = [{"t": 0.5, "kp": kp, "sc": [1] * 26, "ref": "a.jpg", "H": [1, 0, 0, 0, 1, 0, 0, 0, 1]},
              {"t": 1.0, "kp": kp, "sc": [1] * 26, "ref": None, "H": None}]
    got = beta.centre_track(beta.Mesh.load(d), {"a.jpg": cam}, {"a.jpg": (640, 480)}, frames)
    assert got == [], "one point is too short a piece"
    frames = [{**frames[0], "t": t} for t in (0.5, 1.0, 1.5)] + frames[1:]
    got = beta.centre_track(beta.Mesh.load(d), {"a.jpg": cam}, {"a.jpg": (640, 480)}, frames)
    assert len(got) == 1 and [p[0] for p in got[0]] == [0.5, 1.0, 1.5] and close(got[0][0][1:], X, 1e-4), got
    (d / "cameras.json").write_text(json.dumps([{"name": "a.jpg", **cam}]))
    (d / beta.POSES_FILE).write_text(json.dumps({"u1": frames}))
    beta.save(d, {"status": "done", "videos": [{"url": "u1", "holds": [], "tracks": {"lh": []}}, {"url": "u2", "holds": [], "tracks": {"lh": line}},
                                                {"url": "u3", "holds": [], "tracks": {"lh": []}}]})
    assert beta.redraw_lines(d) == 2, "the video with poses kept, and the one with a track to filter"
    vids = beta.load(d)["videos"]
    assert close(vids[0]["centre"][0][0][1:], X, 1e-4) and "centre" not in vids[1], vids
    assert vids[1]["tracks"]["lh"] == [line] and vids[2] == {"url": "u3", "holds": [], "tracks": {"lh": []}}, vids
    assert beta.redraw_lines(d) == 0, "not again"

# --- a video's beta frame by frame, for looking at beside the video: holds back through each frame's homography ---------
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    (d / "cameras.json").write_text(json.dumps([{"name": "a.jpg", **cam}, {"name": "b.jpg", "q": [1, 0, 0, 0], "t": [0, 0, 5]}]))
    kp, sc = [[100.0, 100.0]] * 26, [0.9] * 26
    kp[9], kp[7] = [50.0, 60.0], [40.0, 40.0]       # left wrist, elbow: the hand's point HAND_REACH past the wrist
    half = [0.5, 0, 0, 0, 0.5, 0, 0, 0, 1]           # the video's frames half the placed photo's size
    (d / beta.POSES_FILE).write_text(json.dumps({"https://youtu.be/abcdefghijk": [
        {"t": 0.25, "kp": kp, "sc": sc, "ref": "a.jpg", "H": [2, 0, 0, 0, 2, 0, 0, 0, 1]},
        {"t": 0.75, "kp": kp, "sc": sc, "ref": None, "H": None},
        {"t": 1.25, "kp": kp, "sc": sc, "ref": "b.jpg", "H": half}]}))
    hold = {"id": 0, "role": "start", "p": X, "contacts": [{"limb": "lh", "t0": 0.25, "t1": 1.25}]}
    beta.save(d, {"status": "done", "videos": [{"url": "https://youtu.be/abcdefghijk", "tag": "0123abcd", "holds": [hold], "frames": 3}]})
    assert beta.frames_seen(d, "ffffffff") is None
    got = beta.frames_seen(d, "0123abcd")
    assert got["fps"] == beta.FPS and got["frames"] == 3 and len(got["poses"]) == 3 and got["limbs"]["lf"] == "foot", got.keys()
    first, unmatched, lensless = got["poses"]
    hu, hv = beta.project(cam, (640, 480), X)
    assert first["holds"] == [[0, round(hu / 2, 1), round(hv / 2, 1)]], first["holds"]
    assert close(first["limbs"]["lh"], [50 + beta.HAND_REACH * 10, 60 + beta.HAND_REACH * 20], 0.06), first["limbs"]
    assert unmatched["holds"] == [] and unmatched["ref"] is None, "matched no placed frame"
    assert lensless["holds"] == [] and lensless["ref"] == "b.jpg", "a placed frame without its lens's size kept"

# --- which of a mesh's videos have frames placed in it: YouTube's, and those uploaded to a project ------------------
from climbs import youtube  # noqa: E402
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    up = youtube.upload_url("0123456789ab", "lead.mov")
    (d / "photo_sources.json").write_text(json.dumps({"photos": [
        {"file": "vid_aa_000.jpg", "source": "upload", "url": up, "t": 3.5, "title": "lead.mov"},
        {"file": "vid_aa_001.jpg", "source": "upload", "url": up, "t": 9.0, "title": "lead.mov"},
        {"file": "yt_bb_000.jpg", "source": "youtube", "url": "https://www.youtube.com/watch?v=bbbbbbbbbbb"},
        {"file": "IMG_1.jpg", "source": "upload"}, {"file": "vid_cc_000.jpg", "source": "upload", "url": up}]}))
    (d / "cameras.json").write_text(json.dumps([{"name": n} for n in ("vid_aa_000.jpg", "vid_aa_001.jpg", "yt_bb_000.jpg", "IMG_1.jpg")]))
    got = beta.videos(d)
    assert set(got) == {up, "https://www.youtube.com/watch?v=bbbbbbbbbbb"}, got
    assert got[up]["times"] == {"vid_aa_000.jpg": 3.5, "vid_aa_001.jpg": 9.0} and got[up]["title"] == "lead.mov", got[up]
    # kept in its project's clips/; on a machine, among the videos sent, by its cache key
    real = (youtube.PROJECTS_DIR, youtube.VIDEO_CACHE)
    try:
        youtube.PROJECTS_DIR, youtube.VIDEO_CACHE = d / "projects", d / "cache"
        assert youtube.cached(up) is None
        (d / "projects" / "0123456789ab" / "clips").mkdir(parents=True)
        (d / "projects" / "0123456789ab" / "clips" / "lead.mov").write_bytes(b"v")
        assert youtube.cached(up) == d / "projects" / "0123456789ab" / "clips" / "lead.mov"
        youtube.PROJECTS_DIR = None
        (d / "cache").mkdir()
        (d / "cache" / f"{youtube.cache_key(up)}.mov").write_bytes(b"v")
        assert youtube.cached(up).name.startswith("up_") and youtube.video_id(up) is None, "never asked of volunteers"
        assert youtube.cache_key("https://www.youtube.com/watch?v=bbbbbbbbbbb") == "bbbbbbbbbbb"
    finally:
        youtube.PROJECTS_DIR, youtube.VIDEO_CACHE = real

# --- YouTube refusing partway: it waits, and then does only the videos it hadn't ---------------------------------
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    urls = [f"https://www.youtube.com/watch?v=v{i}" for i in range(3)]
    found = {u: {"tag": f"t{i}", "title": None, "uploader": None, "frames": {f"yt_t{i}_000.jpg": {}}} for i, u in enumerate(urls)}
    done, refuse = [], {urls[1]}

    def analyse(url, *a, **k):
        a[-1]("frame 1 of 4", (0, 4))
        a[-1]("frame 3 of 4", (2, 4))
        if url in refuse:
            raise youtube.Refused({"since": 0, "until": 1e10, "level": 0, "error": "not a bot"})
        done.append(url)
        return {"holds": [{"p": [0, 0, 0]}], "reference": None, "poses": {"f": url}, "with_climber": 1, "frames": 1, "placed_frames": 1}
    beta.videos, beta.Mesh.load, beta._pose_model, beta.analyse_video = (lambda _: found), (lambda _: None), (lambda _: None), analyse
    try:
        beta.find(d, d, lambda s: None)
        raise AssertionError("refused")
    except youtube.Refused:
        pass
    rec = beta.load(d)
    assert rec["status"] == "queued" and rec["waiting"] == 1e10 and [v["url"] for v in rec["videos"]] == urls[:1], rec
    refuse.clear()
    told = []
    rec = beta.find(d, d, lambda s: None, report=lambda text, at: told.append((text, at)))
    assert done == [urls[0], urls[1], urls[2]] and rec["status"] == "done" and len(rec["videos"]) == 3, (done, rec)
    assert set(json.loads((d / beta.POSES_FILE).read_text())) == set(urls), "the first video's skeletons are kept too"
    # how far it got, for the bar: videos done (one before the refusal), and frames of the one it's on
    texts, ats = [t for t, _ in told], [a for _, a in told]
    assert texts[:3] == ["video 2 of 3: downloading", "video 2 of 3: frame 1 of 4", "video 2 of 3: frame 3 of 4"], texts
    assert [a["frac"] for a in ats] == [0.3333, 0.3333, 0.5, 0.6667, 0.6667, 0.8333], [a["frac"] for a in ats]
    assert ats[2] == {"done_videos": 1, "videos": 3, "frame": 2, "frames": 4, "frac": 0.5, "started": ats[2]["started"], "frac0": 0.3333}
    assert rec["at"] is None, "none once done"
    # how much of each video to look through, as it's told (the admin page's minutes), reaches each video's look, and
    # says where one whose placed frames are past it is looked at from
    asked: list[dict] = []
    beta.analyse_video = lambda url, *a, **k: (asked.append(k), analyse(url, *a, **k))[1]
    found[urls[0]]["times"] = {"yt_t0_000.jpg": 700.0}
    (d / beta.FILE).unlink()
    beta.find(d, d, lambda s: None, seconds=600)
    assert [k["seconds"] for k in asked] == [600] * 3 and [k["begin"] for k in asked] == [690.0, 0.0, 0.0], asked
    asked.clear()
    (d / beta.FILE).unlink()
    assert beta.find(d, d, lambda s: None)["videos"][0]["begin"] == 0.0 and [k["seconds"] for k in asked] == [None] * 3, "not told: beta's own, which 700 s is within"
    beta.analyse_video = analyse

# --- videos here first: where they can't be fetched now, those here are done and the rest waited for ----------------
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    urls = [f"https://www.youtube.com/watch?v=w{i}" for i in range(3)]
    found = {u: {"tag": f"t{i}", "title": None, "uploader": None, "frames": {f"yt_t{i}_000.jpg": {}}} for i, u in enumerate(urls)}
    here, done = {urls[2]}, []

    def analyse(url, *a, **k):
        assert url in here, f"{url} isn't here: it waits"
        done.append(url)
        return {"holds": [], "reference": None, "poses": {}, "with_climber": 0, "frames": 1, "placed_frames": 1}
    real = (youtube.cached, youtube.via)
    youtube.cached, youtube.via = (lambda u: d / "v.mp4" if u in here else None), "volunteers"
    beta.videos, beta.analyse_video = (lambda _: found), analyse
    try:
        try:
            beta.find(d, d, lambda s: None)
            raise AssertionError("two aren't here")
        except youtube.Refused:
            pass
        rec = beta.load(d)
        assert done == [urls[2]] and rec["status"] == "queued" and rec["resume"], (done, rec)
        assert rec["waiting_videos"] == urls[:2] and [v["url"] for v in rec["videos"]] == [urls[2]], rec
        here |= set(urls)
        rec = beta.find(d, d, lambda s: None)
        assert done == [urls[2], urls[0], urls[1]] and rec["status"] == "done", "the one done isn't done again"
        # an uploaded video that's no longer kept (its project deleted) isn't waited for: it failed
        up = youtube.upload_url("0123456789ab", "gone.mp4")
        found = {up: {"tag": "t9", "title": "gone.mp4", "uploader": None, "frames": {"vid_t9_000.jpg": {}}}}
        (d / beta.FILE).unlink()
        rec = beta.find(d, d, lambda s: None)
        assert rec["status"] == "done" and rec["videos"][0]["status"] == "failed: the uploaded video is no longer kept", rec
    finally:
        youtube.cached, youtube.via = real
# --- where a video is looked at from: its start, unless its placed frames are past the first five minutes ----------
assert beta.begin_at([]) == 0.0 and beta.begin_at([None, None]) == 0.0, "frames from before their times were kept"
assert beta.begin_at([12.0, 140.5, 299.0]) == 0.0, "all within what was always looked at"
assert beta.begin_at([2895.0, 2950.0, None]) == 2885.0 and beta.begin_at([4.0, 900.0]) == 0.0, "900 s in is within what's looked through"
# where the rock shows is more than can be looked through: its end is what is (a send comes after the tries)
assert beta.begin_at([400.0, 900.0], 300) == 900.0 + beta.AFTER_PLACED - 300, "told to look through 5 min: the last of where the rock shows"
assert beta.begin_at([400.0, 500.0], 300) == 390.0, "it fits: from where the rock first shows"
assert beta.begin_at([2895.0, 2950.0], long=1700.0) == 0.0 and beta.begin_at([], long=1700.0) == 0.0, "no longer than what's looked through: all of it"
assert beta.begin_at([], long=4000.0) == 2200.0 and beta.begin_at([None], 600, 4000.0) == 3400.0, "nothing says where the rock shows: its end"
assert beta.begin_at([100.0, 900.0], long=4000.0) == 0.0, "the rock shows early in a long video: from its start"
assert beta.dozes(40.0, None) is False and beta.dozes(160.0, 100.0) is True
print("where a video is looked at from OK")

# --- who the climber is: everyone found is followed from frame to frame, and whoever's hands went somewhere over
# feet that left the ground is the climber, not the largest in the frame ---------------------------------------------
def person(x, y, tall=100.0):
    """A person's 26 keypoints in a frame, standing at (x, y) (their feet), `tall` high: all found."""
    kp = np.array([[x + 0.1 * tall * ((k % 3) - 1), y - tall * (k % 9) / 8] for k in range(26)])
    return kp, np.ones(26)

spotter, climber_ = person(300, 600, 300), person(600, 400, 120)
both = beta.people(*map(np.array, zip(spotter, climber_)))
assert [round(one["size"]) for one in both] == sorted((round(one["size"]) for one in both), reverse=True) and both[0]["at"][0] < 400, "largest first"
assert beta.people(np.array([spotter[0]]), np.array([np.where(np.arange(26) < 7, 1.0, 0.0)])) == [], "under 8 keypoints found: not followed"
assert len(beta.people(*map(np.array, zip(*[person(100 * k, 500, 50 + k) for k in range(beta.PEOPLE_MOST + 3)])))) == beta.PEOPLE_MOST
# followed: each keeps their number while they move a little; two close together each keep their own; someone who
# jumps across the frame (a cut), or is back after too long, is someone new
def frame(*where):
    return beta.people(*map(np.array, zip(*[person(*w) for w in where]))) if where else []
seq = [frame((300, 600, 300), (600, 400, 120)), frame((310, 600, 300), (600, 380, 120)), frame((320, 600, 300), (605, 350, 120)),
       frame((330, 600, 300)), frame((335, 600, 300), (610, 300, 120)), frame((1000, 300, 120)), [], [], [], [], frame((330, 600, 300))]
assert beta.follow(seq) == 4, "the spotter, the climber, whoever is across the frame after the cut, and someone 5 frames on"
big = [next(one["who"] for one in f if one["size"] > 100) for f in seq[:5]]
small = [one["who"] for f in seq[:5] for one in f if one["size"] < 100]
assert len(set(big)) == 1 and len(set(small)) == 1 and big[0] != small[0], "the climber is the same one after a frame not found"
assert seq[5][0]["who"] not in (big[0], small[0]) and seq[10][0]["who"] not in (big[0], small[0], seq[5][0]["who"])
# climbing: hands that hold places apart, over feet on the mesh that move
on = lambda t, lh=None, rh=None, lf=None, rf=None, feet=True: {"t": t, "points": {"lh": lh, "rh": rh, "lf": lf, "rf": rf}, "feet": feet}  # noqa: E731
up = [on(0.5 * k, [1, 1 + 0.5 * (k // 4), 0], [1.2, 1.2 + 0.5 * (k // 4), 0], [1, 0.2 + 0.5 * (k // 4), 0], [1.2, 0.3 + 0.5 * (k // 4), 0]) for k in range(16)]
assert abs(beta.climbing(up, 4.0, 2) - np.hypot(0.2, 1.7)) < 1e-6, "the furthest apart two of their hands' holds are"
planted = [on(f["t"], f["points"]["lh"], f["points"]["rh"], [1, 0.2, 0.5], [1.2, 0.2, 0.5]) for f in up]
assert beta.climbing(planted, 4.0, 2) == -1, "hands go up, feet stay put: a spotter"
off_mesh = [on(f["t"], f["points"]["lh"], f["points"]["rh"]) for f in up]
assert beta.climbing(off_mesh, 4.0, 2) == -1, "feet found in the frames, never on the mesh: standing in front of it"
assert beta.climbing(planted[:6], 4.0, 2) == 0 and beta.climbing(off_mesh[:6], 4.0, 2) == 0, "followed for 3 s: no telling yet"
assert beta.climbing([on(f["t"], f["points"]["lh"], f["points"]["rh"], feet=False) for f in up], 4.0, 2) > 1.5, "feet out of shot: no telling"
assert beta.climbing([on(0.5 * k, [1, 1.5, 0], [1.2, 1.6, 0], [1, 0.2, 0], [1.2, 0.2, 0]) for k in range(16)], 4.0, 2) == -1, "touching the rock in one place, standing"
assert beta.climbing([], 4.0, 2) == 0 and beta.climbing(up[:1], 4.0, 2) == 0
# chosen: whoever climbed, though smaller; with nobody climbing, the largest, and the same one while they're there
picked = beta.chosen(seq[:5], {big[0]: 0.0, small[0]: 1.7})
assert [one["who"] for one in picked] == [small[0], small[0], small[0], big[0], small[0]], "the climber where they're found, else someone there's no telling of"
picked = beta.chosen(seq[:5], {big[0]: -1.0, small[0]: 1.7})
assert [one and one["who"] for one in picked] == [small[0], small[0], small[0], None, small[0]], "but not the spotter"
assert [one["who"] for one in beta.chosen(seq[:5], {big[0]: -1.0, small[0]: -1.0})] == [big[0]] * 5, "nobody climbing in the whole video: as before"
assert [one["who"] for one in beta.chosen(seq[:5], {})] == [big[0]] * 5, "nobody climbed: the largest, as before"
assert beta.chosen([[], seq[0]], {}) [0] is None
picked = beta.chosen(seq[:5], {big[0]: 2.5, small[0]: 1.7}, {small[0]})
assert [None if one is None else one["who"] for one in picked] == [small[0], small[0], small[0], None, small[0]], \
    "seen standing on the rock first: not the spotter below, nor where the climber is only missed for a frame"
gone = seq[:5] + [seq[3]] * int(beta.REJOIN_SECONDS * beta.FPS + 2)
for f in gone[5:]:
    for one in f:
        one["who"] = big[0]
picked = beta.chosen(gone, {big[0]: 2.5, small[0]: 1.7}, {small[0]})
assert [one["who"] for one in picked[5:]] == [big[0]] * (len(gone) - 5), "the climber gone for good: the other is chosen, as before"
# lost and found again: someone new near where a person was lost is that person, unless there's another it could as
# well be, or it's someone still followed there, found twice
def again(*later, lost=(600, 400, 120)):
    frames = [frame((300, 600, 300), lost), frame((300, 600, 300), lost)] + [frame((300, 600, 300))] * 6 + [frame((300, 600, 300), *later)]
    beta.follow(frames)
    return frames, beta.rejoin(frames)
frames, n = again((640, 380, 120))
assert n == 1 and {one["who"] for one in frames[-1]} == {0, 1}, "back 7 frames on, a third of their size away: the same person"
assert again((640, 380, 120), (560, 420, 120))[1] == 0, "two it could be: no telling"
assert again((1000, 380, 120))[1] == 0, "too far from where they were lost"
assert again((640, 380, 30))[1] == 0, "a quarter of their size: someone else"
assert again((330, 560, 120), lost=(380, 560, 120))[1] == 0, "beside someone followed into the frame, as near: perhaps them, found twice"
frames = [frame((300, 600, 300), (600, 400, 120))] + [frame((300, 600, 300))] * int(beta.REJOIN_SECONDS * beta.FPS + 1) + [frame((300, 600, 300), (600, 400, 120))]
beta.follow(frames)
assert beta.rejoin(frames) == 0, "lost for too long"
assert beta.footed(up) and not beta.footed([{**f, "feet": False} for f in up]) and not beta.footed(up[:3])
print("who the climber is OK")

# behind: points on the mesh much further than someone's bones say they are (a belayer's hands' rays meeting the wall
# behind them) left out, against the video's own nearest and the mesh's known size; and who was off the rock
def bones(px_per_m):
    k, s = np.zeros((26, 2)), np.zeros(26)
    for i, (x, y) in {5: (0, 0), 6: (.38, 0), 11: (0, .5), 12: (.28, .5), 17: (0, -.3), 18: (.22, -.3)}.items():
        k[i], s[i] = (x * px_per_m, y * px_per_m), 1.0
    return k, s

assert abs(beta.bone_scale(*bones(100)) - 100) < 1e-6 and beta.bone_scale(np.zeros((26, 2)), np.zeros(26)) is None
seen = lambda who, q, **pts: {"who": who, "points": {"lh": [0, 0, 0], "rh": [0, 0, 0], "lf": None, "rf": None, **pts}, "far": {"lh": q, "rh": q}}  # noqa: E731
frames_ = [[seen(0, 1.0 + 0.01 * k), seen(1, 2.8)] for k in range(20)]
assert beta.behind(frames_) == {1}, "the belayer, every point of theirs behind them"
assert all(f[0]["points"]["lh"] is not None and f[1]["points"]["lh"] is None for f in frames_), "the climber's kept, theirs left out"
few = [[seen(1, 2.8)] for _ in range(4)]
assert beta.behind(few) == set() and few[0][0]["points"]["lh"] is not None, "too few points to tell by the video alone"
assert beta.behind(few, metres_per_unit=1.0) == set() and few[0][0]["points"]["lh"] is None, "but the mesh's size says (too few frames to be away)"
picked = beta.chosen([[{"who": 0, "size": 1}, {"who": 1, "size": 9}]] * 3, {}, away={1})
assert [one["who"] for one in picked] == [0, 0, 0], "nobody climbed: the largest, but never someone off the rock"
# heights: of two climbers, the one higher on the rock (a belayer's hands on the wall behind them climb further than
# a lead climber's pieces do); and nobody there's no telling of who's lower than every climber
standing = lambda t, y: on(t, [0, y + 1, 0], [0.5, y + 1, 0], [0, y, 0], [0.5, y, 0])  # noqa: E731
hs = beta.heights({0: [standing(0, 0.0)] * 4, 1: [standing(0, 5.0)] * 4, 2: [on(0, [0, 3, 0], [0, 3.5, 0])]})
assert hs == {0: 0.0, 1: 5.0, 2: 3.25}, hs
two = [[{"who": 0, "size": 9}, {"who": 1, "size": 1}]] * 2
assert [one["who"] for one in beta.chosen(two, {0: 5.0, 1: 2.0}, {0, 1}, height={0: 0.0, 1: 5.0})] == [1, 1], "the higher, though it went less far"
assert [one["who"] for one in beta.chosen(two, {0: 5.0, 1: 2.0}, {0, 1})] == [0, 0], "with no heights, as before"
low = [[{"who": 2, "size": 9}]] * 2
assert beta.chosen(low, {1: 2.0, 2: 0.0}, {1}, height={1: 5.0, 2: -1.0}) == [None, None], "below the climbers: not them"
assert [one["who"] for one in beta.chosen(two, {}, height={0: 0.0, 1: 5.0})] == [1, 1], "nobody climbed: the highest, though smaller"
assert [one["who"] for one in beta.chosen(low, {1: 2.0, 2: 0.0}, {1}, height={1: 5.0, 2: 6.0})] == [2, 2], "level with them: perhaps"

# behind_points / mark_behind: from what's kept of beta found before (the chosen climber's frames and tracks), with no
# ray cast; a video whose climber had points behind them is looked at again, the rest marked as if looked at now
bcam = {"name": "f.jpg", "q": [1, 0, 0, 0], "t": [0, 0, 0], "lens": {"model": 0, "width": 1000, "height": 1000, "params": [1000, 500, 500]}}
bkp, bsc = bones(100)       # 100 px a metre in a 1000 px lens: 10 m away
bpose = lambda t: {"t": t, "kp": bkp.tolist(), "sc": bsc.tolist(), "ref": "f.jpg", "H": [1, 0, 0, 0, 1, 0, 0, 0, 1]}  # noqa: E731
btrack = lambda zs: {"lh": [[[0.5 * k, 0, 0, z] for k, z in enumerate(zs)]]}  # noqa: E731
on_rock, belayer = [10.0] * 40, [10.0] * 30 + [30.0] * 10
assert beta.behind_points([bpose(0.5 * k) for k in range(40)], btrack(on_rock), {"f.jpg": bcam}) == 0
assert beta.behind_points([bpose(0.5 * k) for k in range(40)], btrack(belayer), {"f.jpg": bcam}) == 10, "ten frames in a row"
assert beta.behind_points([bpose(0.5 * k) for k in range(40)], btrack([10.0, 30.0] * 20), {"f.jpg": bcam}) == 1, "none two in a row: no hold"
assert beta.behind_points([bpose(0.5 * k) for k in range(10)], btrack([30.0] * 10), {"f.jpg": bcam}, 1.0) == 10, "all behind: by the mesh's size"
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    (d / "cameras.json").write_text(json.dumps([bcam]))
    (d / beta.POSES_FILE).write_text(json.dumps({u: [bpose(0.5 * k) for k in range(40)] for u in "abcef"}))
    vids = [{"url": "a", "status": "done", "who": beta.WHO_VERSION, "tracks": btrack(on_rock)},
            {"url": "b", "status": "done", "who": beta.WHO_VERSION, "tracks": btrack(belayer)},
            {"url": "c", "status": "done", "who": 1, "tracks": btrack(on_rock)},
            {"url": "d", "status": "done", "who": beta.WHO_VERSION, "tracks": btrack(on_rock)}]
    rec = {"videos": vids}
    assert not any(beta.old_look(v) for v in vids if v["who"] == beta.WHO_VERSION), "until they're marked, as they were"
    assert beta.mark_behind(d, rec) == 2 and [beta.old_look(v) for v in vids] == [False, True, True, True], \
        "the one it wouldn't change marked done; the belayer's and one with no frames kept looked at again, as is one looked at the old way"
    assert [v.get("behind") for v in vids] == [beta.BEHIND_VERSION, beta.AGAIN, None, beta.AGAIN] and beta.mark_behind(d, rec) == 0
    touch = lambda url, v: {"url": url, "status": "done", "who": beta.WHO_VERSION, "tracks": btrack(on_rock), "touches": [{}], **v}  # noqa: E731
    vids = [touch("e", {"touched": 2}), touch("f", {"touched": beta.TOUCH_VERSION})]
    assert beta.mark_behind(d, {"videos": vids}) == 1 and [beta.old_look(v) for v in vids] == [True, False], \
        "hands close up placed with the thumb in every touch: looked at again"
# feet staying put high up are a climber resting or lowered, not a spotter: no telling, rather than not climbing
rest = [{"t": 0.5 * k, "feet": True, "points": {"lh": [0, 7, 0], "rh": [0.2, 7, 0], "lf": [0, 5, 0], "rf": [0.2, 5, 0]}}
        for k in range(20)]
assert beta.climbing(rest, 19.0, 3) == -1.0 and beta.climbing(rest, 19.0, 3, up=10.0) == -1.0, "low enough for a spotter"
assert beta.climbing(rest, 19.0, 3, up=2.0) == 0.0, "5 up over the ground's 2: no telling"
print("behind OK")

# join_holds: one hold in several videos joined, at most one of each video's, all within the radius of each other;
# where bodies held it counts by its grips
vids = [{"url": "a", "holds": [{"id": 0, "p": [0, 0, 0]}, {"id": 1, "p": [0.12, 0, 0]}]},
        {"url": "b", "holds": [{"id": 0, "p": [0.1, 0, 0], "grip": {"at": [0.11, 0, 0], "n": 4}}, {"id": 1, "p": [5, 0, 0]}]},
        {"url": "c", "holds": [{"id": 3, "p": [0.02, 0, 0], "off": True}, {"id": 4, "p": [0.13, 0.01, 0]}]}]
assert beta.join_holds(vids, 0.05) == 3
j = vids[0]["holds"][1]["joined"]
assert vids[1]["holds"][0]["joined"] is j and vids[2]["holds"][1]["joined"] is j and j["videos"] == 3 and j["grips"] == 4
assert abs(j["at"][0] - (0.12 + 9 * 0.11 + 0.13) / 11) < 1e-4, j
assert "joined" not in vids[0]["holds"][0] and "joined" not in vids[2]["holds"][0], "too far from the rest, or set aside"
assert beta.join_holds([{"url": "a", "holds": [{"id": 0, "p": [0, 0, 0]}, {"id": 1, "p": [0.01, 0, 0]}]}], 0.05) == 0, "one video's holds aren't joined"
v = {"url": "d", "holds": [{"id": 0, "p": [0, 0, 0]}], "touches": [{"t0": 1.0, "t1": 2.0, "p": [0.04, 0, 0]}, {"t0": 9.0, "t1": 9.5, "p": [0.05, 0, 0]}]}
v["holds"] += beta.touch_holds(v)
assert [h["id"] for h in v["holds"]] == [0, beta.TOUCH_ID, beta.TOUCH_ID + 1] and v["holds"][1]["touch"] == {"t0": 1.0, "t1": 2.0}
assert beta.join_holds([v], 0.1) == 3, "a video's touches join its own hold, and each other"
j = v["holds"][0]["joined"]
assert j["videos"] == 1 and j["touches"] == 2 and abs(j["at"][0] - (0 + 11 * 0.04 + 11 * 0.05) / 23) < 1e-4, j
print("holds joined across videos OK")


class FakeHands:
    """A hand model: one hand across a fifth of the frame and one small one; fingertips sure but the little finger."""

    def det_model(self, im):
        return [np.array([100, 100, 100 + 0.2 * im.shape[1], 300]), np.array([10, 10, 20, 20])]

    def pose_model(self, im, bboxes):
        kp = np.zeros((21, 2)) + [150, 150]
        kp[[4, 8, 12, 16, 20]] = [[120, 110], [140, 100], [160, 100], [180, 105], [200, 120]]
        sc = np.ones(21)
        sc[20] = 0.1
        return np.array([kp] * len(bboxes)), np.array([sc] * len(bboxes))


class FlatView:
    """A flat rock facing +z; with fold, the rock left of x=1.3 faces -z (the other side of a pinch)."""
    fold = False

    def hit(self, uv, normal=False):
        X = np.array([uv[0] / 100, uv[1] / 100, 0.0]) if uv[0] < 175 else None
        n = None if X is None else np.array([0.0, 0.0, -1.0 if self.fold and X[0] < 1.3 else 1.0])
        return (X, None, n) if normal else (X, None)


close = beta.close_hands(FakeHands(), np.zeros((720, 1280, 3), np.uint8))
assert len(close) == 1 and close[0]["tips"][-1] is None and close[0]["tips"][0] == (120.0, 110.0), "only the hand close up, only its sure fingertips"
assert len(close[0]["hull"]) >= 3
assert beta.close_hands(FakeHands(), np.zeros((720, 1280, 3), np.uint8), [(90, 90, 400, 400)]) == [], "a hand of someone all in view"
at = beta.touch_point(close[0]["tips"], np.eye(3), FlatView())
assert at is not None and abs(at[0] - 1.5) < 1e-6 and abs(at[1] - 1.0) < 1e-6, ("the fingers', not the thumb's", at)
pinched = FlatView()
pinched.fold = True
at = beta.touch_point(close[0]["tips"], np.eye(3), pinched)
assert abs(at[0] - 1.35) < 1e-6 and abs(at[1] - 1.05) < 1e-6, ("a pinch: midway to the thumb", at)
assert beta.touch_point([None, None, (120, 110), (140, 100), (180, 105)], np.eye(3), FlatView()) is None, "too few fingertips on the rock"
assert beta.touch_point([(120, 110), (130, 100), None, None, None], np.eye(3), FlatView()) is None, "a thumb and one finger"
assert close[0]["box"] == [100.0, 100.0, 356.0, 300.0], close[0]
m = beta.hand_mask([], (640, 360), boxes=[[500, 20, 600, 90]])
assert m[50, 550] and not m[50, 450], "the detector's box masked: curled fingers past the keypoints"
m = beta.hand_mask([[[100, 100], [200, 100], [200, 200], [100, 200]]], (640, 360), scale=2.0)
assert m.shape == (360, 640) and m[300, 300] and m[190, 190] and not m[50, 50] and not m[300, 450], "doubled, and a quarter larger"
# close-ups: a shot of hands close up in which a touch began, its clearest bare frames about it
close_at = {t: [[[0, 0], [1, 0], [1, 1]]] for t in (10.0, 10.5, 11.0, 30.0)}
rng = np.random.default_rng(1)
view, other = rng.normal(size=(18, 32)), rng.normal(size=(18, 32))
looked = {t: (s, busy, share, v) for t, s, busy, share, v in (
    (8.5, 9.0, False, 0.0, view), (9.0, 1.0, False, 0.0, view), (9.25, 9.0, False, 0.0, view),
    (10.0, 50.0, False, 0.5, view), (10.5, 40.0, False, 0.1, view), (11.0, 40.0, False, 0.1, view),
    (12.0, 99.0, False, 0.0, other), (12.5, 7.0, True, 0.0, view), (14.0, 99.0, False, 0.0, view), (30.0, 3.0, False, 0.0, view))}
got = beta.closeups(close_at, [{"t0": 10.5, "t1": 11.0, "p": [0, 0, 0]}], looked)
assert len(got) == 1 and got[0]["t0"] == 8.0 and got[0]["t1"] == 13.0, got
assert got[0]["clear"] == [8.5, 9.25, 10.5] and sorted(got[0]["hands"]) == ["10.0", "10.5", "11.0"], \
    "sharpest for the rock it shows, apart in time; not another view (12.0), anyone in view (12.5) or past the shot (14.0)"
print("hands close up OK")

# --- a long video gone through: 15 minutes, with a try in its first 20 s, the rock in view with nobody on it to 200 s,
# talk elsewhere, the send from 399.25 s, and a minute of a head talking in front of the rock from 500 s. Its first
# 150 s are looked at frame by frame, the rest dozed through but where someone is on the rock (all of them in view),
# and the send is found from the hold it began on -------------------------------------------------------------
try:
    import cv2
except ImportError:
    cv2 = None
if cv2 is not None:
    wall = beta.Mesh(V, F)          # the two squares above, seen by cam: the nearer is the rock, x and y from 0 to 1
    SEND = 399.25

    def scene(t):
        """What a frame at t shows: (the rock is in view, which hold of eight the climber is on or None)."""
        if t < 20:
            return True, int(t / 2.5)
        if SEND <= t < SEND + 32:
            return True, int((t - SEND) / 4)
        if 500 <= t < 560:
            return True, "head"
        return t < 200 or 395 <= t < 440, None

    def fake_frames(video, tmp, begin=0.0, seconds=beta.MAX_SECONDS):
        tmp.mkdir(parents=True, exist_ok=True)
        for i in range(int(min(seconds, 900 - begin) * beta.FPS)):
            t = begin + (i + 0.5) / beta.FPS
            rock, step = scene(t)
            im = np.zeros((480, 8, 3), np.uint8)     # as high as the frame the stand-in's people are in
            im[:, :, 0], im[:, :, 1] = 200 if step is not None else 0, 0 if step is None else 250 if step == "head" else 20 * (step + 1)
            im[:, :, 2] = 255 if rock else 0      # bright enough for the stand-in matcher, which is given it in grey
            cv2.imwrite(str(tmp / f"f{i:05d}.png"), im)
            yield t, tmp / f"f{i:05d}.png"

    class FakeMatcher:
        def __init__(self, placed):
            self.refs, self.last = {n: (None, None, (640, 480)) for n in placed}, None

        def match(self, gray, person_box=None):
            return ("ref.jpg", np.eye(3)) if gray.mean() >= 50 else (None, None)

    class FakeTracker:
        looks, resets = 0, 0

        def reset(self):
            self.resets += 1

        def __call__(self, im):
            self.looks += 1
            if im[:, :, 0].mean() < 150:
                return np.zeros((0, 26, 2)), np.zeros((0, 26))
            if im[:, :, 1].mean() > 240:       # a head and shoulders, hands waving: their arms alone a third of the frame long
                kp = np.array([[320.0, 300.0]] * 26)
                kp[[7, 9]], kp[[8, 10]] = ([150.0, 380.0], [150.0, 220.0]), ([490.0, 380.0], [490.0, 220.0])
                return np.array([kp]), np.ones((1, 26))
            k = int(round(im[:, :, 1].mean() / 20)) - 1
            at = lambda x, y: beta.project(cam, (640, 480), [x, y, 0.0])  # noqa: E731
            kp = np.array([at(0.4, 0.1 + 0.1 * k)] * 26)
            kp[[9, 7]], kp[[10, 8]] = at(0.3, 0.2 + 0.1 * k), at(0.5, 0.25 + 0.1 * k)       # each hand, its elbow with it
            kp[[15, 20]], kp[[16, 21]] = at(0.3, 0.06 + 0.07 * k), at(0.5, 0.08 + 0.07 * k)   # each foot
            return np.array([kp]), np.ones((1, 26))

    real = beta.video_of, beta.video_seconds, beta.frames_from, beta.Matcher
    with tempfile.TemporaryDirectory() as td:
        try:
            beta.video_of = lambda url, tmp: pathlib.Path(td) / "elsewhere.mp4"
            beta.video_seconds, beta.frames_from, beta.Matcher = (lambda video: 900.0), fake_frames, FakeMatcher
            said, eye = [], FakeTracker()
            got = analyse_video("yt/long", {"ref.jpg": cam}, pathlib.Path(td), wall, eye, pathlib.Path(td) / "tmp", said.append)
            late = sorted(c["t0"] for h in got["holds"] for c in h["contacts"] if c["t0"] > 300)
            assert (got["frames"], got["seconds"], got["left"]) == (1800, beta.MAX_SECONDS, None), "all 15 minutes gone through"
            assert late and late[0] == SEND, f"the send, from the frame it began on though that was passed over dozing: {late[:3]}"
            assert got["climbers"] == 2 and len(got["holds"]) >= 8 and any(h["role"] == "finish" for h in got["holds"])
            assert 300 < got["posed"] < 560 and got["posed"] == eye.looks, f"the first 150 s, the send, and a frame every 2 s while the rock showed: {got['posed']}"
            assert [[round(a), round(b)] for a, b in got["dozed"]] == [[150, 398], [461, 900]], got["dozed"]
            assert not any(c["t0"] >= 461 for h in got["holds"] for c in h["contacts"]), "the talking head's hands aren't on holds: it's dozed through"
            assert eye.resets > 20, "it looks for people afresh each time it looks up from dozing"
            assert not list((pathlib.Path(td) / "tmp").glob("*")) and any("dozed through" in line for line in said)
            # told again from what's kept of the look (as it comes back from its file): the same, all but the look's own
            beta.save_seen(pathlib.Path(td), "aabbccdd", got["seen"])
            seen = beta.load_seen(pathlib.Path(td), "aabbccdd")
            again = beta.judge("yt/long", *beta.from_seen(seen), wall, {"ref.jpg": cam}, {"ref.jpg": (640, 480)}, {}, None, said.append)
            assert set(got) - set(again) == {"frames", "posed", "dozed", "seconds", "left", "seen"}, set(got) - set(again)
            assert {k: again[k] for k in again} == {k: got[k] for k in again}, [k for k in again if again[k] != got[k]]
            assert len(seen["frames"]) == 1800 and (pathlib.Path(td) / "beta_aabbccdd.seen.json.gz").stat().st_size < 60_000
            # and a mesh's video's whose code is older, where it was looked at as now's would (judge_due(), judge_again())
            d, url = pathlib.Path(td) / "m", "https://www.youtube.com/watch?v=abcdefghijk"
            d.mkdir()
            pipeline.write_ply(d / "mesh.ply", V.tolist(), [(9, 9, 9)] * len(V), F.tolist())
            import meshclean
            videos, beta.videos = beta.videos, lambda mesh_dir: {url: {"tag": "aabbccdd", "frames": {"ref.jpg": cam}}}
            one = {"url": url, "tag": "aabbccdd", "status": "done", "holds": [], "frames": 1800, "code": "older", "looked": codestamp.also("looked"),
                   "grouped": ["so"], "touches": ["kept"]}
            beta.save(d, {"status": "done", "videos": [one, {**one, "url": "yt/looked-before", "tag": "00000000", "looked": "older"}]})
            beta.save_seen(d, "aabbccdd", got["seen"])
            assert beta.judge_due(beta.load(d)) == ["aabbccdd"] and beta.judge_due({**beta.load(d), "status": "running"}) == []
            assert beta.judge_again(d) == 1 and beta.judge_due(beta.load(d)) == [] and beta.judge_again(d) == 0
            told, other = beta.load(d)["videos"]
            assert told["holds"] == json.loads(json.dumps(got["holds"])) and told["code"] == codestamp.of("found") and "grouped" not in told and "poses" not in told
            assert told["frames"] == 1800 and told["touches"] == ["kept"] and other["code"] == "older"
            assert len(json.loads((d / beta.POSES_FILE).read_text())[url]) == len(got["poses"])
            # what was seen can't be read, or the mesh is too big for here ever to: no longer said to be kept, so it's looked at again
            for spoil in ("cut short", "too big"):
                beta.save(d, {"status": "done", "videos": [one]})
                most = meshclean.READ_MOST
                if spoil == "cut short":
                    (d / "beta_aabbccdd.seen.json.gz").write_bytes(b"cut short")
                else:
                    beta.save_seen(d, "aabbccdd", got["seen"])
                    meshclean.READ_MOST = 1000
                try:
                    if spoil == "too big":
                        read, beta.geometry_or_copy = beta.geometry_or_copy, lambda d: (V, F, None)
                    assert beta.judge_again(d) == 0 and "looked" not in beta.load(d)["videos"][0] and beta.load(d)["videos"][0]["holds"] == [], spoil
                finally:
                    meshclean.READ_MOST = most
                    if spoil == "too big":
                        beta.geometry_or_copy = read
            beta.videos = videos
            # told to look through 5 minutes, as before it could be told: the send isn't in them, and it says it stopped
            short = analyse_video("yt/long", {"ref.jpg": cam}, pathlib.Path(td), wall, FakeTracker(), pathlib.Path(td) / "tmp", said.append, seconds=300)
            assert (short["frames"], short["left"]["at"]) == (600, 300.0) and not any(c["t0"] > 300 for h in short["holds"] for c in h["contacts"])
            assert "5 min" in short["left"]["why"] and any("left at 300 s of 900" in line for line in said)
            # looked at from further in (its placed frames are): times are the video's own
            far = analyse_video("yt/long", {"ref.jpg": cam}, pathlib.Path(td), wall, FakeTracker(), pathlib.Path(td) / "tmp", said.append, begin=390.0, seconds=120)
            assert far["frames"] == 240 and min(c["t0"] for h in far["holds"] for c in h["contacts"]) == SEND and far["left"]["at"] == 510.0
        finally:
            beta.video_of, beta.video_seconds, beta.frames_from, beta.Matcher = real
    print("a long video gone through OK")

# --- holds grouped again by metres (regroup()), from the tracks kept, once the mesh's size is known -----------------
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    pipeline.write_ply(d / "mesh.ply", [(-5, -5, 0), (5, -5, 0), (-5, 5, 0), (5, 5, 0)], [(9, 9, 9)] * 4, [(0, 1, 2), (1, 3, 2)])
    # the right hand still at x=1 for 2 s, then at x=1.3 (0.3 units on): a rock 10 units wide makes them one hold at 4%
    track = [[t / 2, 1.0, 2.0, 0.0] for t in range(4)] + [[t / 2, 1.3, 2.0, 0.0] for t in range(6, 10)]
    centre = [[t / 2, 0.0, float(t) / 4, 0.0] for t in range(10)]
    v = {"url": "yt/a", "tracks": {"rh": [track[:4], track[4:]], "lh": [], "lf": [], "rf": []}, "centre": [centre]}
    beta.save(d, {"status": "done", "videos": [v]})
    size = beta.rock_size(beta.geometry(d)[0])
    assert beta.HOLD_RADIUS * size > .3, size
    assert beta.regroup(d, None) == 1 and len(beta.load(d)["videos"][0]["holds"]) == 1, "no scale: one hold, at 4% of the rock"
    assert beta.regroup(d, None) == 0, "already grouped so"
    assert beta.regroup(d, 1.0) == 1, "a metre a unit: 15 cm apart at most"
    hs = beta.load(d)["videos"][0]["holds"]
    assert len(hs) == 2 and sorted(round(h["p"][0], 2) for h in hs) == [1.0, 1.3], hs
    assert beta.load(d)["videos"][0]["grouped"] == [beta.HOLDS_VERSION, 0.15, beta.STILL_M, codestamp.of("grouped")]
print("holds grouped again by metres OK")

# --- a hand on a hold for two frames alone (short_pieces()): too short for its track, but counted when its holds are
# grouped, from what was kept or, for beta from before it was, cast again from the climber's poses (lost_pieces()) -----
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    pipeline.write_ply(d / "mesh.ply", [(-5, -5, 0), (5, -5, 0), (-5, 5, 0), (5, 5, 0)], [(9, 9, 9)] * 4, [(0, 1, 2), (1, 3, 2)])
    size = beta.rock_size(beta.geometry(d)[0])
    lens_cam = {"name": "ref.jpg", "q": [1.0, 0.0, 0.0, 0.0], "t": [0.0, 0.0, 10.0],
                "lens": {"width": 640, "height": 480, "model": "PINHOLE", "params": [400.0, 400.0, 320.0, 240.0]}}
    # the right hand was on y=0 for 2 s, then, lost between, on y=2 for two frames, then on y=-2; and at y=4 in one alone
    went = [(t / 2, 0.0, 0.0) for t in range(4)] + [(3.0, 0.0, 2.0), (3.5, 0.0, 2.0)] + [(t / 2, 0.0, -2.0) for t in range(10, 14)] + [(12.0, 0.0, 4.0)]
    rows = [[t, x, y, 0.0] for t, x, y in went]
    assert [[p[0] for p in piece] for piece in beta.in_pieces(rows, size)] == [[0.0, 0.5, 1.0, 1.5], [5.0, 5.5, 6.0, 6.5]]
    assert beta.short_pieces(rows, size) == [[[3.0, 0.0, 2.0, 0.0], [3.5, 0.0, 2.0, 0.0]]], "two frames are kept apart, one is a glitch"

    def pose(t, x, y):
        """A climber whose right hand's point is on the wall at (x, y), and nothing else of them seen."""
        kp, sc = np.zeros((26, 2)), np.zeros(26)
        wrist, elbow = beta.LIMBS["rh"][1], beta.LIMBS["rh"][2]
        kp[wrist] = kp[elbow] = beta.project(lens_cam, (640, 480), [x, y, 0.0])
        sc[[wrist, elbow]] = 1.0
        return {"t": t, "kp": kp.tolist(), "sc": sc.tolist(), "ref": "ref.jpg", "H": np.eye(3).ravel().tolist(), "who": 0}
    v = {"url": "yt/a", "tracks": {"rh": beta.in_pieces(rows, size), "lh": [], "lf": [], "rf": []}, "centre": [[[t, 0.0, 0.0, 0.0] for t, _, _ in went]]}
    (d / "cameras.json").write_text(json.dumps([lens_cam]))
    (d / beta.POSES_FILE).write_text(json.dumps({"yt/a": [pose(*w) for w in went]}))
    beta.save(d, {"status": "done", "videos": [v, {**v, "url": "yt/no-poses"}, {**v, "url": "yt/kept", "short": {"rh": beta.short_pieces(rows, size)}}]})
    faces = beta.CAST_FACES
    beta.CAST_FACES = 1     # a face at a time: the same
    assert beta.regroup(d, 1.0) == 3 and beta.regroup(d, 1.0) == 0
    beta.CAST_FACES = faces
    got, bare, had = beta.load(d)["videos"]
    ys = lambda v: sorted(round(h["p"][1], 1) for h in v["holds"])  # noqa: E731
    assert ys(got) == ys(had) == [-2.0, 0.0, 2.0] and ys(bare) == [-2.0, 0.0], (ys(got), ys(had), ys(bare))
    assert [[p[0] for p in piece] for piece in got["short"]["rh"]] == [[3.0, 3.5]] and bare["short"] == {}, "and cast once: kept"
    assert np.allclose([p[1:] for p in got["short"]["rh"][0]], [[0, 2, 0]] * 2, atol=1e-3) and got["tracks"] == v["tracks"]
print("holds touched for two frames OK")

# --- a hand on its own person's body, or unsure, isn't on the rock (on_body()); every limb on one hold at once is no one
kp = [[0.0, 0.0]] * 26
kp = [list(p) for p in kp]
for i, (x, y) in {5: (100, 100), 6: (160, 100), 11: (105, 200), 12: (155, 200), 7: (80, 150), 9: (90, 190),
                  8: (190, 60), 10: (200, 10)}.items():
    kp[i] = [x, y]
sc = [0.9] * 26
assert beta.on_body(kp, sc, "lh"), "left hand at the hip (its point past the wrist, by the trunk)"
assert not beta.on_body(kp, sc, "rh"), "right hand up on the rock"
sc_low = list(sc)
sc_low[10] = 0.3
assert beta.on_body(kp, sc_low, "rh"), "a wrist the pose model is unsure of may be hidden"
assert not beta.on_body(kp, sc_low, "lf"), "feet are never"
poses = {0.5: {"kp": kp, "sc": sc}}
assert beta.off_body([(0.5, (1, 2, 3)), (1.0, (1, 2, 3))], poses, "lh") == [(0.5, None), (1.0, (1, 2, 3))]
assert beta.still_of(10.0, None) == 0.3 and abs(beta.still_of(10.0, 1.0) - beta.STILL_M) < 1e-9
crammed = [{"limb": limb, "t0": 1.0, "t1": 3.0} for limb in beta.LIMBS]
assert beta.all_at_once(crammed) and not beta.all_at_once(crammed[:3])
assert not beta.all_at_once(crammed[:3] + [{"limb": "rf", "t0": 3.5, "t1": 4.0}]), "not at once"
print("hands on the body and crammed holds OK")
print("ALL BETA TESTS PASSED")
