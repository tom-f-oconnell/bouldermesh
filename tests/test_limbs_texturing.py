"""Tests of climbers' limbs masked in a mesh's first texturing (pipeline.limbs_for_texturing()): poses found in its
placed photos, their masks changed and moved to the undistorted photos, and never failing texturing.

Run: python3 tests/test_limbs_texturing.py
"""
import json
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import limbmask  # noqa: E402
import occlusion  # noqa: E402
import orientation  # noqa: E402
import pipeline  # noqa: E402
import scale  # noqa: E402

work = pathlib.Path(tempfile.mkdtemp())
images, masks, model, dense = work / "images", work / "masks", work / "model", work / "dense"
for f in (images, masks, model, dense / "images"):
    f.mkdir(parents=True)
said, warped = [], []
orientation.read_cameras = lambda d: [{"name": "a.jpg"}, {"name": "b.jpg"}]
scale.available = lambda: True


def find_poses(mesh_dir, photos, m, log, **kw):
    assert [c["name"] for c in json.loads((mesh_dir / "cameras.json").read_text())] == ["a.jpg", "b.jpg"] and m == masks
    (mesh_dir / limbmask.FILE).write_text(json.dumps({"photos": {}}))


scale.find_poses = find_poses
limbmask.combine = lambda m, poses, out: (out.mkdir(parents=True, exist_ok=True), 1)[1]
occlusion.warp_masks = lambda first, cams, und, out, name_for, log: warped.append((first.name, out)) or []
assert pipeline.limbs_for_texturing(work, images, masks, model, dense, ["--ignore-mask-label", "0"], said.append) == limbmask.VERSION
assert warped == [("masks-limbs", dense / "images")] and (work / "poses" / limbmask.FILE).is_file(), warped
assert any("1 photos' masks take more" in s for s in said), said
out = pathlib.Path(tempfile.mkdtemp())
assert pipeline.keep_poses(work, out) and (out / limbmask.FILE).is_file(), "the poses found are kept beside the mesh"
# photos with no people in them: nothing is looked at, so there are no poses to keep, and that's no failure (it threw
# a finished texture away)
shutil.rmtree(work / "poses")
(out / limbmask.FILE).unlink()
scale.find_poses, combine = (lambda mesh_dir, photos, m, log, **kw: {}), limbmask.combine
limbmask.combine = lambda m, poses, o: 0
assert pipeline.limbs_for_texturing(work, images, masks, model, dense, ["--ignore-mask-label", "0"], said.append) == limbmask.VERSION
assert not pipeline.keep_poses(work, out) and not (out / limbmask.FILE).exists()
scale.find_poses, limbmask.combine = find_poses, combine
# without masks, or the pose model: nothing done
assert pipeline.limbs_for_texturing(work, images, masks, model, dense, [], said.append) is None
assert pipeline.limbs_for_texturing(work, images, None, model, dense, ["--ignore-mask-label", "0"], said.append) is None
# its failing leaves texturing as it was
scale.find_poses = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no model"))
assert pipeline.limbs_for_texturing(work, images, masks, model, dense, ["--ignore-mask-label", "0"], said.append) is None
assert "limbs: not masked for texturing (RuntimeError: no model)" in said[-1]
# and the texture record says it, so the mesh isn't textured again for them (server.limbs_check())
assert pipeline.texture_record(dense / "images", ["--ignore-mask-label", "0"], limbmask.VERSION)["limbs"] == limbmask.VERSION
print("ALL LIMBS TEXTURING TESTS PASSED")
