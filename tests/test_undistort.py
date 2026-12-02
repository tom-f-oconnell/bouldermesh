"""Tests of the undistorted photos made again sharper for texturing (undistort.py): a photo of known fine detail is
undistorted as COLMAP does it (bilinear) and then made again; the new one is nearer the truth, a second pass leaves it,
and a photo the mapping can't be shown to fit is left as it was. Then what the pipeline asks for and records
(pipeline.sharper_photos(), texture_record()). COLMAP itself isn't run.

Run: python3 tests/test_undistort.py
"""
import json, os, pathlib, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
try:
    import numpy as np
    import cv2
except ImportError:
    print("numpy or OpenCV not installed: skipping")
    sys.exit(0)
import pipeline
import undistort


def scene(x, y):
    """A picture known everywhere, not only at pixels: stripes 3 to 5 pixels across, as a photo of rock has grain."""
    v = 128 + 45 * np.sin(2.1 * x + 0.4 * y) + 40 * np.sin(-0.5 * x + 1.4 * y + 1.0) + 25 * np.sin(0.02 * x * y / 50 + 0.3)
    return np.repeat(np.clip(v, 0, 255)[..., None], 3, axis=2)


lens = lambda model, w, h, *params: {"model": model, "width": w, "height": h, "params": list(params)}  # noqa: E731
W, H = 320, 240
old = lens(2, W, H, 300.0, 160.0, 120.0, 0.08)             # SIMPLE_RADIAL
new = lens(1, 311, 233, 300.0, 300.0, 155.5, 116.5)        # PINHOLE, a little smaller, as COLMAP's undistorter makes it
yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
photo = np.round(scene(xx, yy)).astype(np.uint8)

mx, my = undistort.maps(old, new)
assert mx.shape == (233, 311) and my.shape == (233, 311)
# the undistorted photo's centre pixel comes from the photo's: COLMAP's pixel middles are at .5, OpenCV's at 0
assert abs(mx[116, 155] - 159.5) < 0.01 and abs(my[116, 155] - 119.5) < 0.01, (mx[116, 155], my[116, 155])
# and a corner from further out, by the lens's distortion: r^2 = (155^2 + 116^2) / 300^2, stretched by 1 + 0.08 r^2
r2 = (155.0 ** 2 + 116.0 ** 2) / 300.0 ** 2
assert abs(mx[0, 0] - (160 - 155 * (1 + 0.08 * r2) - 0.5)) < 0.01 and abs(my[0, 0] - (120 - 116 * (1 + 0.08 * r2) - 0.5)) < 0.01
for bad_old, bad_new in ((lens(9, W, H, 300.0, 160.0, 120.0, 0, 0), new), (old, old)):
    try:
        undistort.maps(bad_old, bad_new)
        raise AssertionError("an unknown lens model, or an undistorted lens with distortion, must be refused")
    except ValueError:
        pass
print("mapping OK")

truth = scene(mx.astype(np.float64), my.astype(np.float64))
colmap = cv2.remap(photo, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
inner = (slice(8, -8), slice(8, -8))
err = lambda img: float(np.abs(img.astype(np.float64) - truth)[inner].mean())  # noqa: E731

with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    photos, out = d / "photos", d / "dense" / "images"
    photos.mkdir()
    out.mkdir(parents=True)
    names = ["a.png", "b.png", "moved.png", "odd.png", "small.png", "gone.png"]
    for n in names[:5]:
        cv2.imwrite(str(photos / n), photo)
        cv2.imwrite(str(out / n), colmap)
    cv2.imwrite(str(out / "moved.png"), np.roll(colmap, 2, axis=1))     # not what the mapping gives: another lens's
    cv2.imwrite(str(out / "small.png"), colmap[:100])                    # not its lens's size
    (out / "a.mask.png").write_bytes(b"its mask")
    placed = [{"name": n, "lens": lens(9, W, H, 300.0, 160.0, 120.0, 0, 0) if n == "odd.png" else old} for n in names]
    flat = [{"name": n, "lens": new} for n in names]
    said = []
    got = undistort.sharpen(photos, placed, flat, out, said.append, only={"a.png", "moved.png", "odd.png", "small.png", "gone.png"})
    assert got["sharp"] == 1 and got["of"] == 5 and sum(got["left"].values()) == 4 and len(got["left"]) == 4, got
    assert json.loads((d / "dense" / undistort.RECORD).read_text()) == got
    assert len(said) == 1 and "1 of 5" in said[0] and "left as COLMAP made them" in said[0], said
    a = cv2.imread(str(out / "a.png"))
    assert a.shape == colmap.shape
    assert err(a) < 0.5 * err(colmap), (err(a), err(colmap), "made again, it's nearer the truth than COLMAP's")
    for n in ("b.png", "odd.png"):      # not asked for, and a lens that isn't known: as they were
        assert (cv2.imread(str(out / n)) == colmap).all(), n
    assert (cv2.imread(str(out / "moved.png")) == np.roll(colmap, 2, axis=1)).all(), "left where the mapping isn't COLMAP's"
    assert (out / "a.mask.png").read_bytes() == b"its mask" and sorted(f.name for f in (d / "dense").iterdir()) == ["images", undistort.RECORD]
    # a second pass knows its own: counted as sharp, and not written again
    before = (out / "a.png").stat().st_mtime_ns
    os.utime(out / "a.png", ns=(before - 10 ** 9, before - 10 ** 9))
    again = undistort.sharpen(photos, placed, flat, out, said.append, only={"a.png"})
    assert again == {"sharp": 1, "of": 1, "left": {}} and (out / "a.png").stat().st_mtime_ns == before - 10 ** 9, again
    # as JPEGs, which is what COLMAP writes: the same, through the files' own rounding
    for n in ("c.jpg", "d.jpg"):
        cv2.imwrite(str(photos / n), photo, [cv2.IMWRITE_JPEG_QUALITY, 95])
        taken = cv2.imread(str(photos / n))
        cv2.imwrite(str(out / n), cv2.remap(taken, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE), [cv2.IMWRITE_JPEG_QUALITY, 100])
    was = err(cv2.imread(str(out / "c.jpg")))
    jp = [{"name": n, "lens": old} for n in ("c.jpg", "d.jpg")], [{"name": n, "lens": new} for n in ("c.jpg", "d.jpg")]
    assert undistort.sharpen(photos, *jp, out, said.append)["sharp"] == 2
    assert err(cv2.imread(str(out / "c.jpg"))) < 0.6 * was, (err(cv2.imread(str(out / "c.jpg"))), was)
    assert undistort.sharpen(photos, *jp, out, said.append) == {"sharp": 2, "of": 2, "left": {}}
    print("photos made again OK")

    # ---- the pipeline: only the photos TextureMesh is given, never failing texturing, and the mesh's record
    work = d / "work"
    work.mkdir()
    for n in ("c.jpg", "d.jpg"):
        cv2.imwrite(str(out / n), cv2.remap(cv2.imread(str(photos / n)), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE),
                    [cv2.IMWRITE_JPEG_QUALITY, 100])
    d_before = (out / "d.jpg").read_bytes()
    (work / "texture-views.txt").write_text("c.jpg\n")
    saved = pipeline.orientation.read_cameras
    pipeline.orientation.read_cameras = lambda m: jp[1] if pathlib.Path(m).name == "sparse" else jp[0]
    try:
        logged = []
        pipeline.sharper_photos(work, photos, d / "model", d / "dense", ["--views-file", "texture-views.txt"], logged.append)
        assert (out / "d.jpg").read_bytes() == d_before and any("1 of 1" in l for l in logged), logged
        assert pipeline.texture_record(out, [])["sharp"] == [1, 1] and pipeline.texture_record(out, [])["version"] == pipeline.TEXTURE_VERSION >= 3
        pipeline.sharper_photos(work, photos, d / "model", d / "dense", [], logged.append)
        assert (out / "d.jpg").read_bytes() != d_before and pipeline.texture_record(out, [])["sharp"] == [2, 2]
        os.environ["SHARP_PHOTOS"] = "0"
        try:
            pipeline.sharper_photos(work, photos, d / "model", d / "dense", [], logged.append)
        finally:
            del os.environ["SHARP_PHOTOS"]
        assert pipeline.texture_record(out, [])["sharp"] is None, "switched off: nothing claimed"

        def broken(m):
            raise OSError("no model")
        pipeline.orientation.read_cameras = broken
        logged.clear()
        pipeline.sharper_photos(work, photos, d / "model", d / "dense", [], logged.append)
        assert len(logged) == 1 and "weren't made sharper" in logged[0] and pipeline.texture_record(out, [])["sharp"] is None, logged
    finally:
        pipeline.orientation.read_cameras = saved
    print("pipeline OK")
