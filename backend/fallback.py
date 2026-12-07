"""Meshes' files while the app is away: from a deploy's stop until its next start has settled, Caddy sends the files of
meshes anyone may see from here (deploy/Caddyfile), so that a mesh being looked at goes on loading at full speed,
rather than waiting for the app to answer again and then for its busy start.

The app keeps, for each mesh anyone may see, what a visitor who isn't signed in would be sent for each of the
addresses its viewer asks for (server.fallback_paths(), answered as the app answers them, server._Probe): a link to
the file under meshes/, or the bytes made for it (a tile's stray-piece labels). It's laid out for Caddy to find by the
address alone:

    fallback/AWAY                                   while it's there, Caddy looks here first
    fallback/m/<mesh>/.sig                          what it was made from (server.fallback_sig())
    fallback/m/<mesh>/l<lod>m<max>/<name>           /meshes/<mesh>/<name>?lod=<lod>&max=<max> (either, both or neither)
    fallback/m/<mesh>/l<lod>m<max>/tiles/<name>     /meshes/<mesh>/tiles/<name>

Links are relative, so that they lead to the same file in the app's container (data/ at /data) and in Caddy's
(data/fallback at /srv/fallback, data/meshes at /srv/meshes). What isn't here, or whose file has gone, Caddy holds
for the app, as it holds everything else.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from urllib.parse import parse_qs, urlparse

AWAY = "AWAY"
SIG = ".sig"
ADDRESS = re.compile(r"/meshes/([0-9a-f]+)/((?:tiles/)?[A-Za-z0-9_-][A-Za-z0-9._-]*)")


def place(url: str) -> tuple[str, str] | None:
    """Where an address's answer is kept: (its mesh, the path under that mesh's folder); None if it isn't one kept. Of
    what it asks, only lod and max change the answer; v, t and b only make it a new address for browsers' caches."""
    u = urlparse(url)
    m = ADDRESS.fullmatch(u.path)
    qs = parse_qs(u.query)
    if not m or set(qs) - {"lod", "max", "v", "t", "b"}:
        return None
    lod, side = (qs.get("lod") or [""])[0], (qs.get("max") or [""])[0]
    if not re.fullmatch(r"[a-z]*", lod) or not re.fullmatch(r"[0-9]*", side):
        return None
    return m[1], f"l{lod}m{side}/{m[2]}"


class Store:
    """data/fallback: root, with links into meshes (data/meshes)."""

    def __init__(self, root: Path, meshes: Path):
        self.root, self.meshes, self.m = root, meshes, root / "m"

    def away(self, on: bool) -> None:
        """Tell Caddy the app is away (on), or back."""
        flag = self.root / AWAY
        if on:
            self.root.mkdir(parents=True, exist_ok=True)
            flag.write_text("the app is stopping or starting: Caddy sends meshes' files from fallback/m\n")
        else:
            flag.unlink(missing_ok=True)

    def is_away(self) -> bool:
        return (self.root / AWAY).exists()

    def kept(self) -> set[str]:
        """The meshes with files kept."""
        return {d.name for d in self.m.iterdir() if not d.name.startswith(".")} if self.m.is_dir() else set()

    def sig(self, mid: str) -> str | None:
        """What a mesh's kept files were made from, as put() was given it; None if none are kept."""
        try:
            return (self.m / mid / SIG).read_text()
        except OSError:
            return None

    def put(self, mid: str, sig: str, answers: dict[str, Path | bytes]) -> int:
        """Keep a mesh's answers, by address, in place of what was kept: a file (under meshes/, else it's left out) as
        a link to it, bytes as a file. Made aside, then put in place, so that Caddy never finds half of them. Returns
        how many were kept."""
        new, final = self.m / f".{mid}.new", self.m / mid
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir(parents=True)
        meshes, real = os.path.abspath(self.meshes), os.path.realpath(self.meshes)
        n = 0
        for url, what in answers.items():
            at = place(url)
            if at is None or at[0] != mid:
                continue
            dest = new / at[1]
            dest.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(what, bytes):
                dest.write_bytes(what)
            else:
                target = os.path.abspath(what)
                if os.path.commonpath([target, meshes]) != meshes or os.path.commonpath([os.path.realpath(target), real]) != real:
                    continue
                os.symlink(os.path.relpath(target, (final / at[1]).parent), dest)
            n += 1
        (new / SIG).write_text(sig)
        self._swap(mid, new)
        return n

    def drop(self, mid: str) -> None:
        """Keep nothing of a mesh's."""
        self._swap(mid, None)

    def _swap(self, mid: str, new: Path | None) -> None:
        final, old = self.m / mid, self.m / f".{mid}.old"
        shutil.rmtree(old, ignore_errors=True)
        if final.exists() or final.is_symlink():
            final.rename(old)
        if new is not None:
            new.rename(final)
        shutil.rmtree(old, ignore_errors=True)
