"""The two models as one: the left-out model moved into the main model's frame by the similarity, and both written as
one COLMAP model (ids of the left-out model's cameras, photos and points shifted past the main model's), then packed as
a kept reconstruction for pipeline.reconstruct_colmap_openmvs(kept=...).   Usage: merge.py <similarity json> <out folder>"""
import io, json, shutil, sys, tarfile, time
sys.path.insert(0, "/j/t"); sys.path.insert(0, "/app/backend")
from jl import *
import reconstruction

sim = json.load(open(work / sys.argv[1])); out = Path(sys.argv[2])
main = pycolmap.Reconstruction(str(work / "unpacked" / "model"))
rest = pycolmap.Reconstruction(str(work / "rest-unpacked" / "model"))
before = {rest.image(i).name: rest.image(i).projection_center() for i in rest.reg_image_ids()}
rest.transform(pycolmap.Sim3d(sim["s"], pycolmap.Rotation3d(np.array(sim["R"])), np.array(sim["t"])))
n0 = next(iter(before))
want = sim["s"] * np.array(sim["R"]) @ before[n0] + np.array(sim["t"])
got = {rest.image(i).name: rest.image(i).projection_center() for i in rest.reg_image_ids()}[n0]
assert np.linalg.norm(want - got) < 1e-6 * max(1, np.linalg.norm(want)), (want, got)
tmp = work / "merge"
shutil.rmtree(tmp, ignore_errors=True)
for tag, rec in (("a", main), ("b", rest)):
    (tmp / tag).mkdir(parents=True)
    rec.write_text(str(tmp / tag))
ci = max(main.cameras) + 1; ii = max(main.images) + 1; pi = max(main.points3D) + 1
(tmp / "ab").mkdir()
def lines(p):
    return [l for l in open(p).read().split("\n") if not l.startswith("#")]
cams = [l for l in lines(tmp / "a" / "cameras.txt") if l]
for l in lines(tmp / "b" / "cameras.txt"):
    if l:
        f = l.split(); f[0] = str(int(f[0]) + ci); cams.append(" ".join(f))
(tmp / "ab" / "cameras.txt").write_text("\n".join(cams) + "\n")
la = lines(tmp / "a" / "images.txt"); lb = lines(tmp / "b" / "images.txt")
while la and la[-1] == "":
    la.pop()
while lb and lb[-1] == "":
    lb.pop()
if len(la) % 2:
    la.append("")
imgs = list(la)
for k in range(0, len(lb), 2):
    f = lb[k].split(" ", 9)
    f[0] = str(int(f[0]) + ii); f[8] = str(int(f[8]) + ci)
    imgs.append(" ".join(f))
    p = (lb[k + 1] if k + 1 < len(lb) else "").split()
    for j in range(2, len(p), 3):
        if p[j] != "-1":
            p[j] = str(int(p[j]) + pi)
    imgs.append(" ".join(p))
(tmp / "ab" / "images.txt").write_text("\n".join(imgs) + "\n")
pts = [l for l in lines(tmp / "a" / "points3D.txt") if l]
for l in lines(tmp / "b" / "points3D.txt"):
    if l:
        f = l.split(); f[0] = str(int(f[0]) + pi)
        for j in range(8, len(f), 2):
            f[j] = str(int(f[j]) + ii)
        pts.append(" ".join(f))
(tmp / "ab" / "points3D.txt").write_text("\n".join(pts) + "\n")
both = pycolmap.Reconstruction(str(tmp / "ab"))
print(f"joined: {both.num_reg_images()} photos ({main.num_reg_images()} + {rest.num_reg_images()}), {both.num_points3D()} points "
      f"({main.num_points3D()} + {rest.num_points3D()}), {len(both.cameras)} cameras; mean reprojection error {both.compute_mean_reprojection_error():.3f} px "
      f"(main {main.compute_mean_reprojection_error():.3f}, left-out {rest.compute_mean_reprojection_error():.3f})")
got = {both.image(i).name: both.image(i).projection_center() for i in both.reg_image_ids()}
assert np.linalg.norm(got[n0] - want) < 1e-5 * max(1, np.linalg.norm(want))
model = out / "model"
shutil.rmtree(out, ignore_errors=True); model.mkdir(parents=True)
both.write_binary(str(model))
build = json.loads((work / "unpacked" / "build.json").read_text())
build["mapper"] = {**(build.get("mapper") or {}), "why": "two models joined offline (experiments/vpjoin)"}
build["model_files"] = sorted(p.name for p in model.glob("*.bin")); build["made"] = time.time()
with tarfile.open(out / reconstruction.FILE, "w:gz") as tar:
    for p in sorted(model.glob("*.bin")):
        tar.add(p, arcname=f"model/{p.name}")
    tar.add(work / "unpacked" / "pairs.db", arcname="pairs.db")
    data = json.dumps(build, indent=1).encode(); info = tarfile.TarInfo("build.json"); info.size, info.mtime = len(data), int(time.time())
    tar.addfile(info, io.BytesIO(data))
print("packed", out / reconstruction.FILE, sorted(p.name for p in model.glob("*.bin")))
