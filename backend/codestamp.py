"""Fingerprints of the code a step of beta runs, to tell what was made by code older than this: beta found in a video
(beta.analyse_video()), its holds grouped (beta.regroup()), a mesh's lines (betalines.make()), a go's body
(body.make()) and what its frames showed, kept with it (body.looking(): the looking at them and SAM, the part of a
body on the GPU), as what a video's frames showed is with its beta (beta.look_through()).

A step's fingerprint hashes its function and everything of this folder's modules it reaches by name (functions,
classes, constants, a module's attributes), without docstrings or comments, so any change that could change what it
makes changes it, and rewording doesn't. It's read from the source alone: what's reached otherwise (by a string, a
method of an object made elsewhere, a model's weights, a program it runs) isn't in it.
"""
from __future__ import annotations

import ast
import functools
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = {"found": ("beta", "analyse_video"), "grouped": ("beta", "regroup"), "lines": ("betalines", "make"),
         "body": ("body", "make")}
# what's fingerprinted besides (also()): not a step, as every step's fingerprint takes in STEPS (its code calls of()),
# so that one more there would make all beta, holds, lines and bodies old
ALSO = {"seen": ("body", "looking"), "looked": ("beta", "look_through")}
# Earlier fingerprints of code that makes the same as now's, by step: when a change to a step's code can't change what
# it makes (a refactor, a log line, a speed-up), add the fingerprint from before it here, in the same commit, so what
# that code made isn't called old (current()). Only for beta found and bodies: holds and lines are cheap to make again.
# "seen" (ALSO's): a body that's old is made again without its video or SAM from what its frames showed, where the
# code that looked then is as now's (a change to the solve, the hands or the feet leaves it so); "looked" is the same of
# a video's beta, told again from what was seen in it (beta.judge_again()). @@FIRST@@ stands for
# the looking of Dec 7-8, 2026, before what's kept said its own: as now's but for Rock.gaps(), which the looking
# doesn't use, and the name of an argument of Sam.frame().
# Bodies' was emptied Dec 8, 2026, at the owner's word, to make every body again: eight held fingerprints of code
# that made other bodies than now's (hands() as the camera saw them, kept(), found() and its other hand, Dec 7-8), five
# of them held back from that until then.
# cc9d351d820d, 5489af37a00a and 21ae8d5e4a4e are from before meshclean._read_glb() took `check` (9dc4160, Dec 8, 2026),
# which every step reaches and none passes: that commit left them out, and its deploy set all 2,384 videos' beta to be
# found again.
# faf22e56310c, 30bf379c4864 and 397410434c77 are from before meshclean.room() (Dec 8, 2026): one shared check of
# room before a big read, on the server with a ceiling; a read it refuses fails, and makes nothing other than before.
# 8507d4dfa441, 33f4985360c9 and 411102ed66ef are from before glbjson.py (Dec 8, 2026): a GLB's JSON read without the
# buffers put in it, on the server, and those put in the BIN chunk by plain_glb(): the same points and faces read.
# c62e4b415e5e is from before body.sam_device() (Dec 9, 2026): SAM 3D Body no longer runs on the CPU where no CUDA GPU
# is seen (the job fails instead), and bodies made on a GPU are made as before.
# d9871ad9699e and 2d3df226633b are from before cores.py knew a Mac (Dec 9, 2026): memory free from vm_stat there, and
# a limit on cores from BOULDERMESH_CPUS, which nothing sets on Linux, where both count as before.
# 8393a480ad37 and 8f9a3ac347f3 are from before SAM 3D Body ran on a Mac's GPU (Dec 9, 2026): on another device than
# CUDA it's loaded from a changed copy of its code, and held to a CUDA GPU's joints for its sample picture; on a CUDA
# GPU it's loaded and called as before. 7230ee8fa299 and 8f7c53895317 had a Mac's GPU try float16 first, which none had run.
# 3ec11b79931f, 17903c2c00ba and 24c538410cf3 are from before diagnostics.py knew a Mac's memory (Dec 9, 2026): its
# memory, swap and pressure from vm_stat and sysctl, and a tool killed there while memory was nearly out counted as
# killed for memory; on Linux all is read and counted as before.
# a413e0d8a26b and 89103328c460 are from before SAM's body model (MHR) ran on a Mac's CPU beside the rest on its GPU,
# and a device's failure was logged whole (Dec 9, 2026): on CUDA it runs as before.
# bfbed0222520 is from before a shoe's sole counted in whether a foot touches (body.GRIPS, Dec 30, 2026): bodies are
# made as before, and where the feet of those made then touched is told again from them, by server.regrip().
# b5cd26086bea and 369e5a4f9eed are from before a video's look was apart from its judging (beta.look_through(),
# beta.judge(); Dec 30, 2026) and "looked" was in ALSO: the same is found, but that everyone seen is kept too, and the
# short pieces of hands' and feet's tracks, which beta.regroup() finds for videos from before (beta.lost_pieces()).
SAME: dict[str, set[str]] = {"found": {"b5cd26086bea", "cc9d351d820d", "377aebb56501", "faf22e56310c", "8507d4dfa441", "3ec11b79931f"},
                             "body": {"5489af37a00a", "c99fd4dc722d", "30bf379c4864", "33f4985360c9", "c62e4b415e5e", "d9871ad9699e", "45d5e86493db",
                                      "8393a480ad37", "7230ee8fa299", "17903c2c00ba", "a413e0d8a26b", "4e642ab902cc", "bfbed0222520", "369e5a4f9eed"},
                             "seen": {"@@FIRST@@", "21ae8d5e4a4e", "c003f173c3ac", "397410434c77", "411102ed66ef", "2d3df226633b", "8f9a3ac347f3", "8f7c53895317", "24c538410cf3", "89103328c460", "60f80e59712b"}}
_SKIP = ("ctx", "type_comment", "kind")


def _local(name: str) -> bool:
    p = HERE / name.replace(".", "/")
    return p.with_suffix(".py").is_file() or (p / "__init__.py").is_file()


def _imports(nodes: list, module: str) -> dict[str, tuple[str, str | None]]:
    """The names imports among nodes give this folder's modules, as (module, its name, or None for the module)."""
    out = {}
    for node in nodes:
        for sub in ast.walk(node):
            if isinstance(sub, ast.Import):
                for a in sub.names:
                    if _local(a.name):
                        out[a.asname or a.name.split(".")[0]] = (a.name if a.asname else a.name.split(".")[0], None)
            elif isinstance(sub, ast.ImportFrom) and sub.level == 0 and sub.module:
                for a in sub.names:
                    if _local(f"{sub.module}.{a.name}"):
                        out[a.asname or a.name] = (f"{sub.module}.{a.name}", None)
                    elif _local(sub.module):
                        out[a.asname or a.name] = (sub.module, a.name)
    return out


@functools.cache
def _module(name: str):
    p = HERE / name.replace(".", "/")
    path = p.with_suffix(".py") if p.with_suffix(".py").is_file() else p / "__init__.py"
    try:
        tree = ast.parse(path.read_text())
    except (OSError, SyntaxError):
        return None
    tops = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            tops[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for t in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        tops[n.id] = node
    return tops, _imports([n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))], name)


def _canon(v) -> str:
    """A node as text: the same for the same code whatever Python parsed it (no positions, nothing left empty)."""
    if isinstance(v, ast.AST):
        parts = [type(v).__name__]
        for f in v._fields:
            x = getattr(v, f, None)
            if f in _SKIP:
                continue
            if f == "body" and isinstance(x, list) and x and isinstance(x[0], ast.Expr) \
                    and isinstance(x[0].value, ast.Constant) and isinstance(x[0].value.value, str):
                x = x[1:]       # its docstring
            if x is None or x == []:
                continue
            parts.append(f"{f}={_canon(x)}")
        return "(" + " ".join(parts) + ")"
    if isinstance(v, list):
        return "[" + " ".join(_canon(x) for x in v) + "]"
    return repr(v)


def reached(module: str, name: str) -> list[str]:
    """The module.name of everything the function reaches, itself first."""
    return [k for k, _ in _walk(module, name)]


def _walk(module: str, name: str) -> list[tuple[str, str]]:
    seen, out, todo = set(), [], [(module, name)]
    while todo:
        m, n = todo.pop(0)
        if (m, n) in seen:
            continue
        seen.add((m, n))
        got = _module(m)
        if not got:
            continue
        tops, imports = got
        node = tops.get(n)
        if node is None:
            if n in imports and imports[n][1] is not None:
                todo.append(imports[n])
            continue
        out.append((f"{m}.{n}", _canon(node)))
        local = {**imports, **_imports([node], m)}
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name):
                if sub.id in tops:
                    todo.append((m, sub.id))
                elif sub.id in local and local[sub.id][1] is not None:
                    todo.append(local[sub.id])
            elif isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id not in tops \
                    and sub.value.id in local and local[sub.value.id][1] is None:
                todo.append((local[sub.value.id][0], sub.attr))
    return out


@functools.cache
def also(what: str) -> str:
    """The fingerprint of one of ALSO, as of() gives a step's."""
    said = "\n".join(f"{k}:{text}" for k, text in sorted(_walk(*ALSO[what])))
    return hashlib.sha1(said.encode()).hexdigest()[:12]


def current(step: str, fingerprint: str | None) -> bool:
    """Whether what code of this fingerprint made (a step's, or one of ALSO) is as this code would make it."""
    return bool(fingerprint) and (fingerprint == (also(step) if step in ALSO else of(step)) or fingerprint in SAME.get(step, ()))


@functools.cache
def of(step: str) -> str:
    """A step's fingerprint (STEPS), 12 hex digits."""
    said = "\n".join(f"{k}:{text}" for k, text in sorted(_walk(*STEPS[step])))
    return hashlib.sha1(said.encode()).hexdigest()[:12]
