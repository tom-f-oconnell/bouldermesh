"""After a restart, a machine busy with a job kept over it (which reports but doesn't ask for work) still counts as
taking what it said it took before (pullwork.Board.able()): until Dec 7, 2026, it didn't, so with every machine on a
body, meshes' copies were made on the server and the jobs kept for them waited a day to be dropped. Also, jobs kept
over a restart that nothing has taken up say so in running(), with when they're dropped. In-process, a few seconds."""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import pullwork  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="bm-able-"))
db, files = TMP / "compute" / "machines.sqlite", TMP / "compute" / "jobs"


class Ctl:
    def cancelled(self, *a):
        return False


def board() -> pullwork.Board:
    return pullwork.Board(db, files, lambda: "ghcr.io/me/bouldermesh:abc", Ctl(), log=lambda line: None)


b = board()
cpu, gpu, quiet = b.add("cpu-box"), b.add("gpu-box"), b.add("quiet-box")
asks = {"version": 47, "gpu": False, "memory_gb": 8}
b.work(b.machine(cpu["token"]), "10.0.0.1", {**asks, "tasks": ["pack", "thumb"]})
b.work(b.machine(gpu["token"]), "10.0.0.2", {**asks, "gpu": True})      # all kinds
assert b.able("pack") == 2 and b.able("body") == 1

(TMP / "in").mkdir()
(TMP / "in" / "mesh.glb").write_bytes(b"glb")
kept = b._new_job("pack", {"mesh": TMP / "in"}, {}, "copies: abc", "ghcr.io/me/bouldermesh:abc",
                  same={"rules": [35], "fingerprint": "f"})
kept.owner = 1
b._save(kept)

# the restart: both machines report on the jobs they're on, and none asks for work yet
b = board()
for m in (cpu, gpu):
    b._touch(b.machine(m["token"]))
assert not b.takes, "none has asked since"
assert b.able("pack") == 2, "both said they took copies before the restart"
assert b.able("body") == 1 and b.able("thumb") == 2
b._touch(b.machine(quiet["token"]))
assert b.able("filter") == 1, "one that never said what it takes isn't counted, unless it's on a job of the kind"

# once it asks again, what it says now counts, and is kept for the next restart
b.work(b.machine(gpu["token"]), "10.0.0.2", {**asks, "gpu": True, "tasks": ["body"]})
assert b.able("pack") == 1 and b.able("body") == 1
b = board()
b._touch(b.machine(gpu["token"]))
assert b.able("pack") == 0 and b.able("body") == 1, "as it said last"

r = [j for j in b.running() if j["label"] == "copies: abc"]
assert r and r[0]["owner"] == 0 and r[0]["drop_at"] and abs(r[0]["drop_at"] - time.time() - pullwork.ORPHAN_AFTER) < 60, r
print("able() after a restart OK")
