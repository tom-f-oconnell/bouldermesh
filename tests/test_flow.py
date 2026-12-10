"""backend/flow.py against the code: every ref, button and admin action it names exists; every machine task and every
module that loads a model is in it; and README.md holds its diagrams as it makes them now. Reads source only: no
module of backend/ is imported but flow.py."""
from __future__ import annotations

import ast
import re
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
import flow  # noqa: E402

BACKEND = ROOT / "backend"
LOADS_MODEL = re.compile(r"download_checkpoint\(|hf_hub_download\(|\.from_pretrained\(|timm\.create_model\(|torch\.hub\.load\("
                         r"|open_clip\.create_model|_Weights\b|InferenceSession\(|load_sam_3d_body|https://[^\"' ]+\.onnx"
                         r"|load_state_dict_from_url\(|torch\.jit\.load\(|vendor\.lightglue")


@lru_cache(maxsize=None)
def names(module: str) -> dict[str, set[str]]:
    """A backend module's top-level names, each with its class's own names (for "module.Class.method")."""
    path = BACKEND / (module.replace(".", "/") + ".py")
    tree = ast.parse(path.read_text())
    out: dict[str, set[str]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = set()
        elif isinstance(node, ast.ClassDef):
            out[node.name] = {n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))} | {
                t.id for n in node.body if isinstance(n, (ast.Assign, ast.AnnAssign))
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for t in node.targets if isinstance(node, ast.Assign) else [node.target]:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        out[n.id] = set()
    return out


def resolves(ref: str) -> bool:
    parts = ref.split(".")
    for i in range(len(parts) - 1, 0, -1):     # the longest module path that's a file: climbs.relevance.run_filter
        module = ".".join(parts[:i])
        if (BACKEND / (module.replace(".", "/") + ".py")).is_file():
            rest = parts[i:]
            got = names(module)
            if rest[0] not in got:
                return False
            return len(rest) == 1 or (len(rest) == 2 and rest[1] in got[rest[0]])
    return False


def refs():
    for s in flow.STEPS:
        for r in s.code:
            yield s.key, "code", r
        for m in s.models:
            yield s.key, f"model {m.name}", m.ref
        for a in s.again:
            yield s.key, f"again {a.event}", a.ref


bad = [f"{key}: {what}: {ref}" for key, what, ref in refs() if not resolves(ref)]
assert not bad, "refs in backend/flow.py that aren't in the code (renamed? update flow.py):\n  " + "\n  ".join(bad)
print(f"{sum(1 for _ in refs())} refs OK")

# ---- buttons and admin actions
pages = {"admin": (ROOT / "frontend" / "admin.html").read_text(), "site": (ROOT / "frontend" / "index.html").read_text(),
         "gym page": (ROOT / "frontend" / "gym.html").read_text(), "replica page": (ROOT / "frontend" / "replica.html").read_text()}
server = (BACKEND / "server.py").read_text()
start = server[server.index("def _start_work"):]
actions = set(re.findall(r'"([a-z0-9-]+)": admin_[a-z_]+', start[:start.index("\ndef ", 10)]))
assert actions, "the admin actions dict wasn't found in server._start_work()"
for s in flow.STEPS:
    for b in s.buttons:
        assert b.page in pages and b.marker in pages[b.page], f"{s.key}: button {b.text!r}: {b.marker!r} isn't in the {b.page} page"
        assert b.action is None or b.action in actions, f"{s.key}: button {b.text!r}: no admin action {b.action!r}"
print("buttons and actions OK")

# ---- the steps hang together
keys = [s.key for s in flow.STEPS]
assert len(keys) == len(set(keys)), "step keys repeat"
for s in flow.STEPS:
    assert s.stage in flow.STAGES, f"{s.key}: no stage {s.stage!r}"
    assert all(f in keys for f in s.feeds), f"{s.key}: feeds a step that isn't one: {s.feeds}"

# ---- everything a machine can be asked to do is a step's (or a test's)
src = (BACKEND / "remote_job.py").read_text()
choices = set(re.findall(r'"([a-z]+)"', re.search(r'add_argument\("--task", choices=\(([^)]*)\)', src)[1]))
named = {t for s in flow.STEPS for t in s.tasks} | set(flow.TEST_TASKS)
assert choices == named, f"remote_job.py's tasks and flow.py's differ: not in flow.py {sorted(choices - named)}, not in remote_job.py {sorted(named - choices)}"
print(f"{len(choices)} machine tasks OK")

# ---- every module that loads a model has one of its models in flow.py
loaders = {p.relative_to(BACKEND).with_suffix("").as_posix().replace("/", ".") for p in BACKEND.rglob("*.py")
           if "vendor" not in p.parts and "__pycache__" not in p.parts and LOADS_MODEL.search(p.read_text(errors="replace"))}
loaders -= {"flow"}
cited = {m.ref.rsplit(".", 1)[0] for s in flow.STEPS for m in s.models if not m.tool}
IGNORED: dict[str, str] = {}     # module: why its model is none of a step's, for one that loads a model for tests or tools alone
missing = sorted(loaders - cited - set(IGNORED))
assert not missing, ("these modules load a model that backend/flow.py doesn't name (add it to its step, or to IGNORED here "
                     "with why): " + ", ".join(missing))
print(f"{len(loaders)} modules that load models OK")

# ---- README.md holds the diagrams as made now
text = flow.README.read_text()
assert flow.BEGIN in text and flow.END in text, "README.md has no place for flow.py's diagrams (its BEGIN and END markers)"
got = text[text.index(flow.BEGIN):text.index(flow.END) + len(flow.END)]
assert got == flow.render(), "README.md's diagrams aren't flow.py's now: python3 backend/flow.py --write"
assert flow.TOC_BEGIN in text and flow.TOC_END in text, "README.md has no place for its table of contents"
assert flow.made(text) == text, "README.md's table of contents isn't as its headings make it now: python3 backend/flow.py --write"
for doc in flow.TOC_ONLY:
    t = doc.read_text()
    assert flow.TOC_BEGIN in t and flow.made(t, diagrams=False) == t, \
        f"{doc.name}'s table of contents isn't as its headings make it now: python3 backend/flow.py --write"
print("README.md OK")
print("ALL FLOW TESTS PASSED")
