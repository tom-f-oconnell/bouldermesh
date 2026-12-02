#!/usr/bin/env python3
"""The admin page's Dev tab: what deploy/show.py makes is listed, has a page, and is served and deleted; nothing else is. Offline.

    python3 tests/test_devshow.py
"""
from __future__ import annotations

import json
import pathlib
import socket
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "deploy")]
import admin  # noqa: E402
import devshow  # noqa: E402
import show  # noqa: E402

SS = """0      736    10.0.0.5:41000   178.105.53.11:22   timer:(on,255ms,0)
\t ts sack cubic wscale:9,10 rto:372 rtt:%s/8.6 minrtt:150 mss:1448 cwnd:%d bytes_sent:%d bytes_retrans:%d bytes_acked:9 send 473073bps
0      0      10.0.0.5:42000   178.105.53.11:22
\t ts sack cubic rto:372 rtt:99/8.6 cwnd:10 bytes_sent:500 send 1bps minrtt:90
"""
one, two = show.parse_ss(SS % (171.4, 7, 1000, 10)), show.parse_ss(SS % (189.8, 14, 101000, 2010))
assert one["10.0.0.5:41000 178.105.53.11:22"] == {"sent": 1000, "again": 10, "rtt": 171.4, "cwnd": 7} and len(one) == 2, one
assert show.path_of(one, [one, two]) == {"rtt_ms": 189.8, "cwnd": 14, "loss_pct": 2.0, "total_kb": 100}
assert show.path_of(one, [one]) is None and show.path_of({}, []) is None
show.connections = lambda server: {}
assert show.send("x", ["cat"], ["true"])[0] and not show.send("x", ["false"], ["true"])[0] and not show.send("x", ["true"], ["false"])[0]
ok, how = show.send("x", ["sleep", "5"], ["true"], wait=.3)
assert not ok and how["hung"] and how["path"] is None and how["seconds"] < 2, how
ONE, TWO = "20261201-120000-splats", "20261201-130000-later"
if show.shutil.which("ffmpeg"):     # an MP4 goes up with its index first, so that it plays as it comes
    with tempfile.TemporaryDirectory() as td:
        clip, up = pathlib.Path(td) / "c.mp4", pathlib.Path(td) / "up.mp4"
        show.subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1", "-pix_fmt", "yuv420p", str(clip)], check=True)
        raw = clip.read_bytes()
        assert raw.index(b"moov") > raw.index(b"mdat"), "ffmpeg's own order"
        assert show.faststart(clip, up) and up.read_bytes().index(b"moov") < up.read_bytes().index(b"mdat")
        assert not show.faststart(pathlib.Path(td) / "x.png", up)
with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    root = td / "dev"
    (td / "a b.png").write_bytes(b"png")
    (td / "r.html").write_text("<script>1</script>")
    (td / "x.sh").write_text("no")
    (root / ONE).mkdir(parents=True)
    show.build(root / ONE, "Splats <b>", "look\nhere", "me", "abc", show.rows_of([f"{td}/a b.png"], [["Front", f"{td}/a b.png=Be=fore", f"{td}/r.html"]]), 1.0)
    (root / TWO).mkdir()
    show.build(root / TWO, "Later", "", "", "", [("", [f"{td}/r.html"])], 2.0)
    for rows in ([("", [f"{td}/x.sh"])], [("", [f"{td}/none.png"])], [("r", [])], []):
        try:
            show.build(root / TWO, "t", "", "", "", rows, 1.0)
        except ValueError:
            continue
        raise AssertionError(rows)
    (root / f"new-{ONE}").mkdir()                          # half sent
    (root / "20261201-140000-broken").mkdir()
    (root / "20261201-140000-broken" / devshow.INDEX).write_text("{")

    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    ctx = admin.Context(None, lambda: {}, lambda: None, {"dev-delete": lambda b: devshow.delete(root, b["id"]) or {}}, root)
    httpd = admin.start(ctx, "127.0.0.1", port)

    def call(path, body=None, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    got = json.loads(call("/api/admin/dev")[1])
    assert [(g["id"], g["title"], g["files"], g["thumb"]) for g in got] == [(TWO, "Later", 1, None), (ONE, "Splats <b>", 3, "1-1-a-b.png")], got
    st, page, h = call(f"/dev/{ONE}")
    assert st == 200 and b"Splats &lt;b&gt;" in page and b"<b>" not in page and b"Be=fore" in page and b"Front" in page, page
    assert call(f"/dev/{ONE}/1-1-a-b.png")[:2] == (200, b"png")
    # by ranges, as a browser plays a clip whose index is at its end
    for rng, want in (("bytes=1-", (206, b"ng", "bytes 1-2/3")), ("bytes=0-0", (206, b"p", "bytes 0-0/3")),
                      ("bytes=-2", (206, b"ng", "bytes 1-2/3")), ("bytes=1-99", (206, b"ng", "bytes 1-2/3"))):
        st, body, h = call(f"/dev/{ONE}/1-1-a-b.png", headers={"Range": rng})
        assert (st, body, h["Content-Range"]) == want and h["Accept-Ranges"] == "bytes", (rng, st, body)
    assert call(f"/dev/{ONE}/1-1-a-b.png", headers={"Range": "bytes=5-"})[0] == 416
    assert call(f"/dev/{ONE}/1-1-a-b.png", headers={"Range": "junk"})[:2] == (200, b"png")
    st, _, h = call(f"/dev/{ONE}/2-2-r.html")
    assert st == 200 and h["Content-Security-Policy"].startswith("sandbox allow-scripts;") and "allow-same-origin" not in h["Content-Security-Policy"]
    assert h["X-Content-Type-Options"] == "nosniff"
    for bad in (f"/dev/{ONE}/index.json", f"/dev/{ONE}/../../a%20b.png", f"/dev/{ONE}/..%2f..%2fr.html", f"/dev/{ONE}/none.png", "/dev/20261201-140000-broken",
                f"/dev/new-{ONE}", "/dev/..", f"/dev/{ONE}/"):
        assert call(bad)[0] == 404, bad
    assert call(f"/dev/{ONE}", headers={"Host": "evil.example.com"})[0] == 403
    (root / TWO / "link.png").symlink_to(td / "a b.png")
    assert call(f"/dev/{TWO}/link.png")[0] == 404, "nothing outside its folder"
    assert call("/api/admin/actions/dev-delete", {"id": TWO}, {"Origin": "null"})[0] == 403, "a sandboxed report can't"
    assert call("/api/admin/actions/dev-delete", {"id": ".."})[0] == 400 and root.is_dir()
    assert call("/api/admin/actions/dev-delete", {"id": TWO})[0] == 200 and not (root / TWO).exists() and (td / "a b.png").exists()
    assert [g["id"] for g in json.loads(call("/api/admin/dev")[1])] == [ONE]
    httpd.shutdown()
print("ALL DEV TAB TESTS PASSED")
