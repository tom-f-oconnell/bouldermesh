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

ONE, TWO = "20261201-120000-splats", "20261201-130000-later"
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
