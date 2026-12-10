"""Offline tests of jobs run without Docker, from a folder of tools (backend/native.py).

Run: python3 tests/test_native.py
"""
import json, os, pathlib, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import native

with tempfile.TemporaryDirectory() as td:
    tools = pathlib.Path(td, "tools")
    tools.mkdir()
    assert native.read(tools) is None, "a folder with no tools.json isn't one"
    try:
        native.env(tools)
        raise AssertionError("made an environment from a folder that isn't a tools folder")
    except ValueError as e:
        assert "tools.json" in str(e), e
    (tools / native.FILE).write_text("{not json")
    assert native.read(tools) is None
    (tools / native.FILE).write_text(json.dumps({"version": "1"}))
    assert native.read(tools) is None, "its version is a number"
    (tools / native.FILE).write_text(json.dumps({"version": native.MAC_TOOLS, "platform": native.PLATFORM, "path": ["bin", "python/bin"],
                                                 "env": {"COLMAP4_BIN": "bin/colmap4", "OPENMVS_BIN": "bin"}}))
    assert native.read(tools)["version"] == native.MAC_TOOLS
    real = tools.resolve()
    env = native.env(tools, {"PATH": f"/usr/bin{os.pathsep}{real / 'bin'}{os.pathsep}/bin", "HOME": "/home/x"})
    assert env["PATH"].split(os.pathsep) == [str(real / "bin"), str(real / "python" / "bin"), "/usr/bin", "/bin"], env["PATH"]
    assert env["COLMAP4_BIN"] == str(real / "bin" / "colmap4") and env["OPENMVS_BIN"] == str(real / "bin") and env["HOME"] == "/home/x"
    assert "COLMAP4_BIN" not in os.environ or os.environ["COLMAP4_BIN"] != env["COLMAP4_BIN"], "this process's own is left alone"
    assert native.env(tools)["PATH"].startswith(str(real / "bin") + os.pathsep), "over this process's own, if no other is given"
print("a tools folder's environment OK")

# where a site's tools are: a release of the repository whose registry holds the machines' image, or where it says
got = native.offered("ghcr.io/me/bouldermesh:abc123-gpu")
n = native.MAC_TOOLS
assert got == {"macos-arm64": {"version": n, "url": f"https://github.com/me/bouldermesh/releases/download/macos-tools-v{n}/"
                                                    f"bouldermesh-tools-macos-arm64-v{n}.tar.gz",
                               "oldest": native.MAC_TOOLS_OLDEST}}, got
assert 1 <= native.MAC_TOOLS_OLDEST <= n
assert native.offered("ghcr.io/me/bouldermesh/worker@sha256:0123") == got, "an image below the repository's name, by digest"
assert native.offered("bouldermesh:local") == {} and native.offered(None) == {} and native.offered("docker.io/me/bouldermesh:x") == {}, \
    "no one's told to fetch tools from a place that may not have them"
assert native.offered("bouldermesh:local", "https://tools.example/mac-v{version}.tar.gz") == {
    "macos-arm64": {"version": n, "url": f"https://tools.example/mac-v{n}.tar.gz", "oldest": native.MAC_TOOLS_OLDEST}}
print("where the tools are fetched from OK")

# the build reads the version from native.py by this line's shape (deploy/macos/build-tools.sh, macos-tools.yml)
import re
src = pathlib.Path(native.__file__).read_text()
assert re.findall(r"^MAC_TOOLS = ([0-9]+)", src, re.M) == [str(native.MAC_TOOLS)], "MAC_TOOLS = <n>, on a line of its own"
build = pathlib.Path(__file__).resolve().parents[1] / "deploy" / "macos" / "build-tools.sh"
assert "MAC_TOOLS = ([0-9]+)" in build.read_text()
print("the tools' version OK")
print("ALL NATIVE TESTS PASSED")
