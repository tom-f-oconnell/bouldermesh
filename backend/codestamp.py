"""Fingerprints of the code a step of beta runs, to tell what was made by code older than this: beta found in a video
(beta.analyse_video()), its holds grouped (beta.regroup()), a mesh's lines (betalines.make()) and a go's body
(body.make()).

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
# Earlier fingerprints of code that makes the same as now's, by step: when a change to a step's code can't change what
# it makes (a refactor, a log line, a speed-up), add the fingerprint from before it here, in the same commit, so what
# that code made isn't called old (current()). Only for beta found and bodies: holds and lines are cheap to make again.
# 2652c1686cd4, 10d8e401d88e, 64f175237be0, 48169b06923a and 15c58d3ada49 do make different bodies (Dec 7-8, 2026:
# hands() kept as the camera saw them; kept(), a hand kept on its hold while beta has none on; kept() without next
# contacts begun early; found(), limbs put on by the body's balance; found()'s other hand): held back from remaking
# every body until the owner's next body changes, which will make them all old.
SAME: dict[str, set[str]] = {"found": set(), "body": {"c460d0855f0f", "066272d98f33", "4debc57d2f45", "2652c1686cd4", "10d8e401d88e", "64f175237be0",
                                                      "48169b06923a", "15c58d3ada49"}}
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


def current(step: str, fingerprint: str | None) -> bool:
    """Whether what code of this fingerprint made is as this code would make it."""
    return bool(fingerprint) and (fingerprint == of(step) or fingerprint in SAME.get(step, ()))


@functools.cache
def of(step: str) -> str:
    """A step's fingerprint (STEPS), 12 hex digits."""
    said = "\n".join(f"{k}:{text}" for k, text in sorted(_walk(*STEPS[step])))
    return hashlib.sha1(said.encode()).hexdigest()[:12]
