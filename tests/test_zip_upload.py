#!/usr/bin/env python3
"""A .zip uploaded to a project: its photos and videos taken out among the project's, the rest left out, and one too big
or not a zip refused; and HEIC photos turned into JPEGs as the phone would have made them. Offline.

    python3 tests/test_zip_upload.py
"""
from __future__ import annotations

import io
import os
import pathlib
import shutil
import sys
import tempfile
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-zip-"))
os.environ["DATA_DIR"] = str(tmp / "data")

import server  # noqa: E402


def zipped(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


try:
    photos, videos = tmp / "p" / "photos", tmp / "p" / "videos"
    photos.mkdir(parents=True)
    (photos / "IMG_1.jpg").write_bytes(b"there already")
    data = zipped({"Album/IMG_1.jpg": b"a", "Album/sub/IMG_2.JPEG": b"b", "IMG_3.png": b"c", "clip.MOV": b"v",
                   "__MACOSX/Album/._IMG_1.jpg": b"x", "Album/._IMG_2.JPEG": b"x", "notes.txt": b"t", "IMG_4.HEIC": b"h"})
    saved, vids, left = server.unzip_upload(data, photos, videos, None)
    assert saved == ["IMG_1_2.jpg", "IMG_2.JPEG", "IMG_3.png"] and vids == ["clip.MOV", "IMG_4.HEIC"], (saved, vids)
    assert left == ["notes.txt"], left
    assert (photos / "IMG_1.jpg").read_bytes() == b"there already" and (photos / "IMG_1_2.jpg").read_bytes() == b"a"
    assert (videos / "clip.MOV").read_bytes() == b"v"

    # sent in parts: a path, which is gone once it's read, whatever came of it
    part = tmp / "part.zip"
    part.write_bytes(zipped({"IMG_5.jpg": b"5" * 1000}))
    try:
        server.unzip_upload(part, photos, videos, 999)
        raise AssertionError("unpacks to more than the room left")
    except ValueError as e:
        assert "more than" in str(e), e
    assert not part.exists()
    part.write_bytes(b"not a zip")
    try:
        server.unzip_upload(part, photos, videos, None)
        raise AssertionError("not a zip")
    except ValueError as e:
        assert "not a .zip" in str(e), e
    assert not part.exists() and not (photos / "IMG_5.jpg").exists()
    big = tmp / "big.zip"
    big.write_bytes(zipped({"IMG_6.jpg": b"6" * 100}))
    real = server.MAX_UPLOAD
    server.MAX_UPLOAD = 50
    try:
        server.unzip_upload(big, photos, videos, None)
        raise AssertionError("unpacks to more than one .zip may")
    except ValueError as e:
        assert "smaller .zips" in str(e), e
    try:
        server.start_upload("Album.zip", 51)
        raise AssertionError("more than one file may be")
    except ValueError as e:
        assert str(e).startswith("Album.zip is 0 MB, more than") and "smaller .zips" in str(e), e
    finally:
        server.MAX_UPLOAD = real
    print("zip OK")

    # the page's zipCheck(): the same files and bytes as unzip_upload() counts, before anything is sent; zip64 too
    if shutil.which("node"):
        import json
        import subprocess
        html = (ROOT / "frontend" / "index.html").read_text()
        js = html[html.index("async function zipCheck("):html.index("// Why these files can't be uploaded")]
        names = {"Album/IMG_1.jpg": b"a" * 300, "Album/sub/IMG_2.JPEG": b"b" * 70, "clip.MOV": b"v" * 900, "x.HEIC": b"h" * 5,
                 "__MACOSX/Album/._IMG_1.jpg": b"x" * 40, "Album/._IMG_2.JPEG": b"x", "notes.txt": b"t" * 11, "Album/": b"", ".jpg": b"q"}
        want = {"files": 6, "bytes": 300 + 70 + 900 + 5}
        for z64 in (False, True):
            buf = io.BytesIO()
            limits = zipfile.ZIP64_LIMIT, zipfile.ZIP_FILECOUNT_LIMIT
            if z64:     # as a zip over 4 GB or of 65535 files is written: its sizes and directory in zip64's records
                zipfile.ZIP64_LIMIT, zipfile.ZIP_FILECOUNT_LIMIT = 100, 2
            try:
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                    for name, data in names.items():
                        if name.endswith("/"):
                            z.mkdir(name.rstrip("/"))
                        else:
                            z.writestr(name, data)
            finally:
                zipfile.ZIP64_LIMIT, zipfile.ZIP_FILECOUNT_LIMIT = limits
            data = buf.getvalue()
            assert (b"PK\x06\x06" in data) == z64
            out = subprocess.run(["node", "--input-type=module", "-e", js + f"\nconst f = new Blob([Buffer.from('{data.hex()}', 'hex')]);"
                                  f"\nconsole.log(JSON.stringify(await zipCheck(f, {json.dumps(sorted(server.PHOTO_EXT | server.VIDEO_EXT | server.HEIC_EXT))})));"],
                                 capture_output=True, text=True, check=True).stdout
            assert json.loads(out) == want, (z64, out)
            tidy = tmp / "z" / str(z64)
            got = server.unzip_upload(data, tidy / "photos", tidy / "videos", None)
            assert len(got[0]) + len(got[1]) + len(got[2]) == want["files"], got
        print("page's zip check OK")
    else:
        print("no node: the page's zip check not tested")

    # HEIC: with the videos, then a JPEG with its pixels and EXIF as the phone keeps them
    try:
        import pillow_heif
    except ImportError:
        print("pillow-heif not installed: HEIC conversion not tested")
    else:
        import math
        import orientation
        from PIL import Image
        import struct

        def maker_note(v):      # an iPhone's, holding its gravity reading alone (as tests/test_orientation.py makes it)
            head = b"Apple iOS\x00\x00\x01MM"
            return (head + struct.pack(">H", 1) + struct.pack(">HHII", 8, 10, 3, len(head) + 18) + b"\0\0\0\0"
                    + b"".join(struct.pack(">ii", int(x * 1_000_000), 1_000_000) for x in v))
        pillow_heif.register_heif_opener()
        im = Image.new("RGB", (160, 120), (20, 20, 20))
        im.paste((250, 250, 250), (0, 0, 40, 30))      # a corner to tell the way round by
        exif = Image.Exif()
        exif[orientation.ORIENTATION] = 6
        exif.get_ifd(orientation.EXIF_IFD)[orientation.MAKER_NOTE] = maker_note([0.03, -0.99, 0.1])
        im.save(tmp / "src.jpg", exif=exif)
        Image.open(tmp / "src.jpg").save(tmp / "IMG_9.heic", exif=exif.tobytes(), quality=90)
        assert Image.open(tmp / "IMG_9.heic").size == (120, 160), "HEIF keeps it upright"
        server.heic_to_jpeg(tmp / "IMG_9.heic", tmp / "IMG_9.jpg")
        out = Image.open(tmp / "IMG_9.jpg")
        assert out.size == (160, 120) and out.getexif().get(orientation.ORIENTATION) == 6, (out.size, out.getexif())
        assert out.getpixel((10, 10))[0] > 200 and out.getpixel((150, 110))[0] < 60, "its pixels the sensor's way round again"
        a, b = orientation.reading(tmp / "src.jpg"), orientation.reading(tmp / "IMG_9.jpg")
        assert b and all(math.isclose(x, y, abs_tol=1e-6) for x, y in zip(a["down"], b["down"])), (a, b)
        print("HEIC OK")

    # a video's frames: as photos, with when in it each is, and the video kept for finding its beta in (beta.videos())
    import json
    import shutil as sh
    import subprocess
    import time
    if not sh.which("ffmpeg"):
        print("no ffmpeg: frames from an uploaded video not tested")
    else:
        import beta
        import provenance
        server.init_db()
        pid = "0123456789ab"
        server.q("INSERT INTO projects(id,name,created,kind,status) VALUES(?,?,?,?,?)", pid, "lead", time.time(), "user", "new", write=True)
        (server.PROJECTS / pid / "videos").mkdir(parents=True)
        video = server.PROJECTS / pid / "videos" / "lead.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=4",
                        "-pix_fmt", "yuv420p", str(video)], check=True)
        server.frames_from_video(pid, video)
        url = server.youtube_mod.upload_url(pid, "lead.mp4")
        assert not video.exists() and server.youtube_mod.cached(url) == server.PROJECTS / pid / "clips" / "lead.mp4"
        files = json.loads((server.PROJECTS / pid / "sources.json").read_text())["files"]
        frames = sorted(p.name for p in (server.PROJECTS / pid / "photos").glob("vid_*.jpg"))
        assert frames and [f["file"] for f in files] == frames and all(f["url"] == url and 0 <= f["t"] <= 4 for f in files), files
        mesh = tmp / "mesh"
        mesh.mkdir()
        (mesh / "cameras.json").write_text(json.dumps([{"name": n} for n in frames[:3]]))
        provenance.save(mesh, server.PROJECTS / pid)
        got = beta.videos(mesh)
        assert list(got) == [url] and len(got[url]["frames"]) == 3 and got[url]["title"] == "lead.mp4", got
        # sent again, the same video: left out, under any name
        for name in ("lead.mp4", "other.mp4"):
            again_ = server.PROJECTS / pid / "videos" / name
            again_.write_bytes((server.PROJECTS / pid / "clips" / "lead.mp4").read_bytes())
            server.frames_from_video(pid, again_)
            assert not again_.exists() and sorted(p.name for p in (server.PROJECTS / pid / "clips").iterdir()) == ["lead.mp4"]
        assert len(list((server.PROJECTS / pid / "photos").glob("vid_*.jpg"))) == len(frames)
        # another video under the same name: kept beside the first
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=3",
                        "-pix_fmt", "yuv420p", str(video)], check=True)
        server.frames_from_video(pid, video)
        assert (server.PROJECTS / pid / "clips" / "lead_2.mp4").is_file()
        again = sorted(p.name for p in (server.PROJECTS / pid / "photos").glob("vid_*.jpg"))
        assert len(again) > len(frames) and set(frames) <= set(again), "its frames beside the first's"
        print("video frames OK")

        (server.PROJECTS / pid / "clips" / "lead_2.mp4").unlink()
        # who sees its beta and may play it: whoever sees its upload, the beta as their account's
        server.q("UPDATE projects SET user_id='u1' WHERE id=?", pid, write=True)
        users = {"u1": {"id": "u1", "name": "Rye", "beta_vis": None}}
        real_accounts = server.ACCOUNTS
        server.ACCOUNTS = type("Accounts", (), {"get": staticmethod(users.get)})()
        try:
            def seen(me=None, editor=False):
                found = {"videos": [{"url": url, "tag": "t1", "uploader": None},
                                    {"url": "https://www.youtube.com/watch?v=bbbbbbbbbbb", "tag": "t2"}]}
                return server.uploaded_beta(found, "m1", me, editor)["videos"]
            v = seen()
            assert len(v) == 2 and v[0]["uploader"] == "Rye" and v[0]["play"] is None, "its photos kept to its uploader: not played"
            assert seen({"id": "u1"})[0]["play"].startswith("/api/meshes/m1/beta/video/t1?"), "its uploader plays it"
            assert seen(editor=True)[0]["play"], "and the site's editors"
            withheld = server.withheld_projects
            server.withheld_projects = lambda: {}
            assert seen()[0]["play"] is None, "its mesh anyone's, its photos not: not played"
            server.q("UPDATE projects SET photos_public=1 WHERE id=?", pid, write=True)
            assert seen()[0]["play"], "anyone, once its photos are"
            server.withheld_projects = withheld
            assert seen()[0]["play"] is None, "nor while its upload is kept from visitors whole"
            server.q("UPDATE projects SET photos_public=0 WHERE id=?", pid, write=True)
            users["u1"]["beta_vis"] = "anon"
            assert seen()[0]["uploader"] == "anonymous"
            users["u1"]["beta_vis"] = "private"
            assert [x["tag"] for x in seen()] == ["t2"] and [x["tag"] for x in seen({"id": "u1"})] == ["t1", "t2"], "its beta theirs alone"
            try:
                server.set_clip_climber(pid, "nope.mp4", None)
                raise AssertionError("no such video")
            except ValueError:
                pass
            assert server.video_entry(url) == {"source": "upload", "license": server.accounts_mod.LICENCE}
        finally:
            server.ACCOUNTS = real_accounts
        print("uploaded videos' privacy OK")
    print("ZIP UPLOAD TESTS PASSED")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
