"""Joining the mapper's models (backend/joinmodels.py), offline and without torch: the similarity maths, the rough
similarity from 3D pairs, which tied photos agree, the fit to ties and a surface on a made-up scene, its judging, and
which meshes have models that might be joined. The mosaics and the learned matcher need photos and weights: those are
tried on real data (experiments/vpjoin)."""
import sys
import types
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import joinmodels as J  # noqa: E402

rng = np.random.default_rng(3)

# --- similarities
true = J.Sim(1.7, Rotation.from_rotvec([0.3, -0.5, 0.2]).as_matrix(), [2.0, -1.0, 0.5])
X = rng.normal(size=(200, 3))
assert np.allclose(true.inv()(true(X)), X) and np.allclose(true(true.inv()(X)), X)
got = J.umeyama(X, true(X))
assert abs(got.s - true.s) < 1e-9 and np.allclose(got.R, true.R) and np.allclose(got.t, true.t)
assert J.umeyama(np.zeros((5, 3)), X[:5]) is None, "points at one spot say nothing"
R, t = Rotation.from_rotvec([0.1, 0.2, -0.3]).as_matrix(), np.array([0.3, 0.1, 4.0])
Rv, tv = true.view(R, t)        # a camera of the frame mapped to, as one of the frame mapped from: the same pixels
a, b = (R @ true(X).T).T + t, (Rv @ X.T).T + tv
assert np.allclose(a[:, :2] / a[:, 2:], b[:, :2] / b[:, 2:])
print("similarities OK")


# --- a made-up scene: a bumpy face seen by pinhole cameras, as model A (its own frame) and model B (another)
class Cam:
    width, height = 2000, 1500

    def img_from_cam(self, Xc):
        Xc = np.asarray(Xc, float)
        return np.column_stack([1500 * Xc[:, 0] / Xc[:, 2] + 1000, 1500 * Xc[:, 1] / Xc[:, 2] + 750])


class Fake:
    """Stands in for joinmodels.Model: cameras by name, and points."""

    def __init__(self, cams: dict, points):
        self.by = {n: types.SimpleNamespace(name=n, R=R, t=t) for n, (R, t) in cams.items()}
        self.points = points
        self.size = float(np.linalg.norm(np.percentile(points, 95, 0) - np.percentile(points, 5, 0)))

    def camera(self, name):
        return Cam()

    def long(self, name):
        return 2000

    def good(self, *a):
        return self.points

    project = J.Model.project


J.pose = lambda im: (im.R, im.t)      # the fakes' cameras
face = np.column_stack([rng.uniform(-1, 1, 6000), rng.uniform(-1, 1, 6000), np.zeros(6000)])
face[:, 2] = 0.08 * np.sin(3 * face[:, 0]) * np.cos(2 * face[:, 1]) + 0.05 * face[:, 0] ** 2      # A's frame


def looking(c):
    """A camera at c looking at the face's middle."""
    z = -np.asarray(c, float) / np.linalg.norm(c)
    x = np.cross([0, 1, 0], z)
    x /= np.linalg.norm(x)
    R = np.array([x, np.cross(z, x), z])
    return R, -R @ np.asarray(c, float)


def as_b(R, t):
    """A camera of A's frame as B's frame has it."""
    Rb, tb = true.view(R, t)        # true: B -> A
    return Rb, tb


cams_a = {f"a{i}": looking(c) for i, c in enumerate(([0.5, 0.2, -3.0], [-0.8, 0.3, -2.8], [0.1, -0.9, -3.2]))}
cams_b = {f"b{i}": as_b(*looking(c)) for i, c in enumerate(([1.5, 0.4, -5.0], [-1.6, 0.2, -5.5], [0.2, 1.4, -6.0], [0.0, -1.5, -5.2]))}
A, B = Fake(cams_a, face[:3000]), Fake(cams_b, true.inv()(face[3000:]))


def tie(model, tag, name, other_points, noise=0.5, n=120, turn=None):
    """Ties of one photo: pixels in it of the other model's points (given in the other model's frame)."""
    pick = rng.choice(len(other_points), n, replace=False)
    Xo = other_points[pick]
    mine = true(Xo) if tag == "a" else true.inv()(Xo)
    uv, front = model.project(name, mine)
    assert front.all()
    R, t = J.pose(model.by[name])
    Rp, tp = (true.view(R, t) if tag == "a" else true.inv().view(R, t))      # the camera as the other model has it
    if turn is not None:
        Rp = Rotation.from_rotvec(np.radians(turn) * np.array([0, 1, 0])).as_matrix() @ Rp
    return {"in": tag, "photo": name, "pixels": uv + rng.normal(scale=noise, size=uv.shape), "points": Xo, "inliers": n, "R": Rp,
            "C": -Rp.T @ tp, "own": mine, "other": Xo}


ties = [tie(B, "b", n, A.points) for n in ("b0", "b1", "b2")] + [tie(A, "a", "a0", B.points)]
for x in ties:
    assert np.degrees(np.arccos(np.clip((np.trace(J.turn_of(x, A, B).T @ true.R) - 1) / 2, -1, 1))) < 1e-4, "each gives the models' turn"
assert len(J.agreeing(ties, A, B)) == 4
bad = tie(B, "b", "b3", A.points, turn=8)       # a photo placed 8 degrees off: tied well, and saying something else
assert [x["photo"] for x in J.agreeing(ties + [bad], A, B)] == [x["photo"] for x in ties], "the one that disagrees is left out"
assert J.agreeing([ties[0], bad], A, B) == [], "of two that disagree, neither"
start = J.start_from(ties, A, B)
assert abs(start.s / true.s - 1) < 1e-6, "their 3D pairs give the similarity with no start"
print("tied photos' agreement and start OK")

# photos both models place are ties as they are
class Both(Fake):
    def own(self, name):
        return self._own[name]


shared_names = ("s0", "s1", "s2", "s3")
cams_s = {n: looking(c) for n, c in zip(shared_names, ([0.9, 0.1, -2.5], [-0.4, 0.8, -2.7], [0.3, -0.6, -3.1], [-0.9, -0.5, -2.9]))}
A2 = Both({**cams_a, **cams_s}, face[:3000])
B2 = Both({**cams_b, **{n: as_b(*v) for n, v in cams_s.items()}}, true.inv()(face[3000:]))
A2._own, B2._own = {}, {}
for n in shared_names:
    pick = rng.choice(3000, 300, replace=False)
    uv, _ = A2.project(n, face[pick])
    A2._own[n] = (np.arange(300), uv, face[pick])                            # the same keypoints, a point each in both
    B2._own[n] = (np.arange(100, 400), np.vstack([uv[100:], uv[:100]]), true.inv()(np.vstack([face[pick][100:], face[pick][:100]])))
st = J.shared_ties(A2, B2)
assert sorted(t["photo"] for t in st) == sorted(shared_names) and all(t["in"] == "b" and t["shared"] and len(t["own"]) == 200 for t in st)
assert len(J.agreeing(st, A2, B2)) == 4 and abs(J.start_from(st, A2, B2).s / true.s - 1) < 1e-6
got_ties, got_sim = J.tie_models(A2, B2, off if "off" in dir() else true, Path("none"), None, lambda s: None)   # enough of them: no mosaics, no matcher
assert len(got_ties) == 4 and abs(got_sim.s / true.s - 1) < 1e-6
f2 = J.Fit(A2, B2, got_ties, got_sim, None)
why, said = J.judge(f2, f2.run(), got_ties)
assert why is None and max(said["tie_error"].values()) < 1e-6, (why, said)
print("photos in both models OK")

# --- the fit: from a start knocked off, the ties bring it back; with B's cloud, A's points lie on its surface
off = J.Sim(true.s * 1.04, Rotation.from_rotvec([0.02, -0.03, 0.01]).as_matrix() @ true.R, true.t + 0.03)
cloud = true.inv()(np.column_stack([g.ravel() for g in np.meshgrid(np.linspace(-1, 1, 400), np.linspace(-1, 1, 400))] + [np.zeros(160000)]))
cloud_a = true(cloud)
cloud_a[:, 2] = 0.08 * np.sin(3 * cloud_a[:, 0]) * np.cos(2 * cloud_a[:, 1]) + 0.05 * cloud_a[:, 0] ** 2
cloud = true.inv()(cloud_a)
fit = J.Fit(A, B, ties, off, cloud)
p = fit.run(start=fit.run(surface=False))
got = fit.sim(p)
shift = np.median(np.linalg.norm(got.inv()(A.points) - true.inv()(A.points), axis=1)) / B.size
assert shift < 0.002 and abs(got.s / true.s - 1) < 0.003, (shift, got.s, true.s)
why, said = J.judge(fit, p, ties)
assert why is None and said["photos"] == 4 and said["surface"]["points"] >= J.SURFACE_LEAST and said["surface"]["off"] < 0.001, (why, said)
assert max(h["shift"] for h in said["held_out"].values()) < J.SHIFT_MOST
# too few photos; ties far off; no surface to check by needs a photo more
why, _ = J.judge(fit, p, ties[:1])
assert why and "only 1 photo" in why, why
alone = J.Fit(A, B, ties[:2], off, None)
why, said = J.judge(alone, alone.run(), ties[:2])
assert why and "don't share enough surface" in why and said["surface"] is None, why
wrong = [dict(x, pixels=x["pixels"] + (40 if i == 0 else 0)) for i, x in enumerate(ties)]
fit2 = J.Fit(A, B, wrong, off, cloud)
p2 = fit2.run(start=fit2.run(surface=False))
why, said = J.judge(fit2, p2, wrong)
assert why and "ties are off" in why, (why, said["tie_error"])
print("fit and its judging OK")

# --- the rough similarity from 3D pairs, most of them right
XB = rng.normal(size=(300, 3)) * [1.0, 0.6, 0.2]
XA = true(XB) + rng.normal(scale=0.01, size=XB.shape)
XA[:90] = rng.normal(size=(90, 3)) * 3      # a third of them wrong
real_pairs, real_shared = J.pairs, J.shared
J.pairs = lambda a, b, db: (XB, XA, np.zeros(len(XB), int), 7)
J.shared = lambda a, b: (np.zeros((0, 3)), np.zeros((0, 3)))
fa, fb = types.SimpleNamespace(size=float(np.linalg.norm(np.percentile(XA, 95, 0) - np.percentile(XA, 5, 0)))), types.SimpleNamespace(size=2.0)
sim, said = J.rough(fa, fb, Path("none"))
assert sim is not None and abs(sim.s / true.s - 1) < 0.02 and said["agree"] >= 200 and said["image_pairs"] == 7, (sim and sim.s, said)
J.pairs = lambda a, b, db: (XB[:10], XA[:10], np.zeros(10, int), 1)
assert J.rough(fa, fb, Path("none"))[0] is None, "too few pairs to say"
XR = rng.normal(size=(300, 3)) * 3
J.pairs = lambda a, b, db: (XB, XR, np.zeros(300, int), 5)
sim, said = J.rough(fa, fb, Path("none"))
assert sim is None and said["agree"] < J.PAIRS_LEAST, said
J.pairs, J.shared = real_pairs, real_shared
print("rough similarity OK")

# --- a cloud thinned, and which meshes have models that might be joined
c = J.thin(np.array([[0.01, 0.01, 0.01], [0.03, 0.03, 0.03], [1.0, 1.0, 1.0]]), 0.1)
assert len(c) == 2 and np.allclose(sorted(c[:, 0]), [0.02, 1.0])
models = {"models": [{"name": "0", "photos": ["a", "b"]}, {"name": "1", "photos": [f"w{i}" for i in range(6)]}], "main": "0",
          "left": {f"w{i}": {"with": "a", "inliers": 30 if i < 2 else 0} for i in range(6)}}
assert J.could_join(models, None) == 1
assert J.could_join(models, {"version": J.VERSION, "models": []}) == 0, "tried already"
assert J.could_join(models, {"version": J.VERSION, "skipped": "torch isn't here"}) == 1, "not tried: it couldn't run there"
assert J.could_join(models, {"version": J.VERSION - 1, "models": []}) == 1, "tried by an older join"
assert J.could_join({**models, "left": {k: {"with": "a", "inliers": 30 if k == "w0" else 0} for k in models["left"]}}, None) == 0, "one tied photo"
assert J.could_join({**models, "models": [models["models"][0], {"name": "1", "photos": ["w0", "w1", "a"]}]}, None) == 0, "too small"
assert J.could_join(None, None) == 0 and J.could_join({"models": []}, None) == 0
assert J.enabled() and (J.available() is None or isinstance(J.available(), str))

# --- B's points as the joined model has them: numbered past A's, without their observations in B's photos left out
# (A places them), and none seen only in those: OpenMVS refuses a model with a point no photo sees (4c88ec6f3e00)
rows = ["", "1 0.1 0.2 0.3 10 20 30 0.5 4 7 6 2", "2 1 1 1 0 0 0 0.1 4 3 5 9", "3 2 2 2 0 0 0 0.2 6 0 7 1"]
assert J.moved_points(rows, {4, 5}, 100) == (["101 0.1 0.2 0.3 10 20 30 0.5 6 2", "103 2 2 2 0 0 0 0.2 6 0 7 1"], 1)
assert J.moved_points(rows, set(), 1) == (["2 0.1 0.2 0.3 10 20 30 0.5 4 7 6 2", "3 1 1 1 0 0 0 0.1 4 3 5 9", "4 2 2 2 0 0 0 0.2 6 0 7 1"], 0)
print("the other model's points OK")

# --- the step's bookkeeping: what's tried, what's set aside and put back, with the join itself stood in for
import json  # noqa: E402
import struct  # noqa: E402
import tempfile  # noqa: E402

import pipeline  # noqa: E402


def model(sparse: Path, name: str, photos: int) -> Path:
    (sparse / name).mkdir(parents=True)
    (sparse / name / "images.bin").write_bytes(struct.pack("<Q", photos))
    return sparse / name


class NoMatcher:
    def __init__(self, *a, **k):
        pass


real = (J.Matcher, J.join_pair, J.merge, J.available, J.matcher_available, J._names, J.merge_shared)
J.Matcher, J.available, J.matcher_available = NoMatcher, lambda: None, lambda: None
J._names = lambda m: {f"{m.name}-{i}" for i in range(3)}       # no photo in two models, till below
with tempfile.TemporaryDirectory() as tmp:
    logged: list[str] = []
    work = Path(tmp) / "one"
    model(work / "sparse", "0", 40)
    rec = J.join(work / "sparse", work / "db", work / "photos", work, logged.append)
    assert rec["skipped"] == "one model only" and rec["joined"] == [] and json.loads((work / J.RECORD).read_text()) == rec
    work = Path(tmp) / "small"
    model(work / "sparse", "0", 40), model(work / "sparse", "1", J.MODEL_LEAST - 1)
    assert "no other model" in J.join(work / "sparse", work / "db", work / "photos", work, logged.append)["skipped"]
    work = Path(tmp) / "cant"
    model(work / "sparse", "0", 40), model(work / "sparse", "1", 9)
    J.available = lambda: "torch isn't here (ModuleNotFoundError)"
    rec = J.join(work / "sparse", work / "db", work / "photos", work, logged.append)
    assert rec["skipped"].startswith("torch isn't here") and rec["models"] == [] and "can't be joined here" in logged[-1], rec
    J.available = lambda: None

    # two others: the first joins, the second is refused; the joined one is then what the second is tried against
    work = Path(tmp) / "two"
    sparse = work / "sparse"
    model(sparse, "0", 40), model(sparse, "1", 20), model(sparse, "2", 9), model(sparse, "3", 2)
    tried = []

    def pair(a, b, db, images, matcher, cloud_of, log):
        tried.append((a.name, b.name))
        if b.name == "1":
            return J.Sim(1, np.eye(3), np.zeros(3)), {"fit": {"photos": 3, "ties": 400, "tie_error": {"x": 0.001}, "surface": None}}
        return None, {"why": "no photo of either could be tied to the other model"}

    def merged(a, b, sim, out, db, tmp_):
        model(out.parent, out.name, 60)
        return {"photos": 60, "points": 1, "cameras_cloned": {}, "dropped": []}

    J.join_pair, J.merge = pair, merged
    rec = J.join(sparse, work / "db", work / "photos", work, logged.append)
    assert tried == [("0", "1"), (J.JOINED, "2")] and rec["joined"] == ["1"], (tried, rec)
    assert [m["joined"] for m in rec["models"]] == [True, False] and rec["models"][1]["why"].startswith("no photo")
    assert sorted(p.name for p in sparse.iterdir()) == ["2", "3", J.JOINED] and sorted(p.name for p in (work / J.ASIDE).iterdir()) == ["0", "1"]
    assert pipeline._largest_model(sparse) == (sparse / J.JOINED, 60)
    # interrupted and started over: what was set aside is back, the joined one gone
    J.restore(sparse, work)
    assert sorted(p.name for p in sparse.iterdir()) == ["0", "1", "2", "3"] and not (work / J.ASIDE).exists()
    # what's aside from before the mapper ran again isn't put among its new models
    (work / J.ASIDE / "7").mkdir(parents=True)
    J.restore(sparse, work)
    assert sorted(p.name for p in sparse.iterdir()) == ["0", "1", "2", "3"] and not (work / J.ASIDE).exists()

    # a join that fails partway leaves the models as they were
    def broken(*a):
        raise RuntimeError("the joined model's cameras aren't where the two models' were")
    J.merge = broken
    rec = J.join(sparse, work / "db", work / "photos", work, logged.append)
    assert rec["joined"] == [] and "aren't where" in rec["models"][0]["why"] and sorted(p.name for p in sparse.iterdir()) == ["0", "1", "2", "3"]

    # the pipeline's side: nothing to do with one model or with JOIN_MODELS=0; the joined model is what it goes on with
    J.merge = merged
    tracker = pipeline.Tracker([("rest", "Place the rest", 1)])
    got = pipeline._join_models(work / "db", work / "photos", sparse, work, logged.append, tracker, sparse / "0", 40, False)
    assert got == (sparse / J.JOINED, 60) and "== joining the mapper's models" in logged, got
    import os  # noqa: E402
    one = Path(tmp) / "one"
    assert pipeline._join_models(one / "db", one / "photos", one / "sparse", one, logged.append, tracker, one / "sparse" / "0", 40, False) \
        == (one / "sparse" / "0", 40)
    os.environ["JOIN_MODELS"] = "0"
    J.restore(sparse, work)
    assert pipeline._join_models(work / "db", work / "photos", sparse, work, logged.append, tracker, sparse / "0", 40, False) == (sparse / "0", 40)
    del os.environ["JOIN_MODELS"]

    def boom(*a, **k):
        raise OSError("disk")
    whole = J.join
    J.join = boom
    assert pipeline._join_models(work / "db", work / "photos", sparse, work, logged.append, tracker, sparse / "0", 40, False) == (sparse / "0", 40)
    assert "the models are left apart" in logged[-1]
    J.join = whole

    # a model sharing photos with the largest is merged by COLMAP's own merge; where that's no good, tied as it is;
    # and without the matcher's libraries only the first can be tried
    J.restore(sparse, work)
    J._names = lambda m: {"s0", "s1", "s2", "s3", "s4", m.name} if m.name in ("0", "1", J.JOINED) else {m.name}
    calls = []

    def shared(a, b, db, out, colmap, run, threads):
        calls.append((a.name, b.name, colmap, threads))
        model(out.parent, out.name, 55)
        return True, {"photos": 55, "points": 9, "error": 1.1, "error_before": [1.0, 1.2], "few": 0}
    J.merge_shared, J.matcher_available = shared, lambda: "torch isn't here (ModuleNotFoundError)"
    tried.clear()
    rec = J.join(sparse, work / "db", work / "photos", work, logged.append, colmap="colmap", run=lambda cmd: None, threads=3)
    assert calls == [("0", "1", "colmap", 3)] and tried == [] and rec["joined"] == ["1"] and rec["models"][0]["how"] == "shared", (calls, tried, rec)
    assert rec["models"][1]["why"].startswith("the matcher can't run here") and pipeline._largest_model(sparse) == (sparse / J.JOINED, 55)
    J.restore(sparse, work)
    J.matcher_available = lambda: None

    def no_good(a, b, db, out, colmap, run, threads):
        model(out.parent, out.name, 55)
        return False, {"why": "its photos' points are 9.00 px off, against 1.20 px in the models apart", "error_before": [1.0, 1.2]}
    J.merge_shared = no_good
    rec = J.join(sparse, work / "db", work / "photos", work, logged.append, colmap="colmap", run=lambda cmd: None)
    assert tried == [("0", "1"), (J.JOINED, "2")] and rec["models"][0]["how"] == "ties" and "9.00 px" in rec["models"][0]["shared"]["why"], (tried, rec)
    tried.clear()
    J.restore(sparse, work)
    rec = J.join(sparse, work / "db", work / "photos", work, logged.append)      # no COLMAP given: tied as they are
    assert tried[0] == ("0", "1") and "shared" not in rec["models"][0]

    # a model every photo of which the largest places already: merged by COLMAP if that's good, but never tied as it
    # is, which would add none of its photos (fe94f2a870ae: four such, each tied, Dec 17)
    tried.clear()
    J.restore(sparse, work)
    J._names = lambda m: {f"s{i}" for i in range(6)} | ({"x"} if m.name == "2" else set())
    rec = J.join(sparse, work / "db", work / "photos", work, logged.append, colmap="colmap", run=lambda cmd: None)
    assert tried == [("0", "2")] and rec["joined"] == [] and "shared" in rec["models"][0], (tried, rec)
    assert rec["models"][0]["why"].startswith("the largest places every photo of it already"), rec
    assert any(l.startswith("join: merging by the shared photos was no good") and not l.endswith("as they are") for l in logged), logged
    assert sorted(p.name for p in sparse.iterdir()) == ["0", "1", "2", "3"] and not (work / "join-merged").exists()
J.Matcher, J.join_pair, J.merge, J.available, J.matcher_available, J._names, J.merge_shared = real
print("the step's bookkeeping OK")
print("ALL JOIN TESTS PASSED")
