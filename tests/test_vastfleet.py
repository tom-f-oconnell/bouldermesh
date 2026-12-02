#!/usr/bin/env python3
"""vast.ai machines that connect here for work, started and ended from the admin page (vastfleet.py), against a
stand-in for vast.ai's API and a real board of machines: renting the cheapest offer within the limits with a token of
its own, the next when one's taken, its command, a balance of its own, vast.ai ending one, one that never comes up, a
newer image ending them once their climb is done, and the board giving such a machine only its image's jobs. Offline.

    python3 tests/test_vastfleet.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import ec2fleet  # noqa: E402
import pullwork  # noqa: E402
import settings as settings_mod  # noqa: E402
import vastfleet  # noqa: E402
from climbs.common import JobControl  # noqa: E402

IMAGE = "ghcr.io/me/bouldermesh:abc-gpu"


class FakeVast:
    def __init__(self):
        self.offers_now = [
            {"id": 10, "gpu_name": "RTX 3090", "num_gpus": 1, "dph_total": 0.15, "gpu_ram": 24576, "reliability": 0.99,
             "inet_down_cost": 0.05, "inet_up_cost": 0.05},    # cheap an hour, dear a GB
            {"id": 11, "gpu_name": "RTX 3090", "num_gpus": 1, "dph_total": 0.22, "gpu_ram": 24576, "reliability": 0.99, "geolocation": "Texas, US",
             "inet_down_cost": 0.004, "inet_up_cost": 0.002},
            {"id": 12, "gpu_name": "RTX_4090", "num_gpus": 1, "dph_total": 0.35, "gpu_ram": 24576, "reliability": 0.98, "geolocation": "Ontario, CA"},
            {"id": 13, "gpu_name": "RTX 3090", "num_gpus": 1, "dph_total": 0.90, "gpu_ram": 24576, "reliability": 0.99},   # dearer than allowed
            {"id": 14, "gpu_name": "RTX 3060", "num_gpus": 1, "dph_total": 0.08, "gpu_ram": 12288, "reliability": 0.99},   # too small
        ]
        self.taken, self.rented, self.queries, self.destroyed, self.n = set(), {}, [], [], 100

    def offers(self, query):
        self.queries.append(query)
        return list(self.offers_now)

    def rent(self, offer_id, body):
        if offer_id in self.taken:
            raise RuntimeError("vast.ai said 404: no_such_ask")
        self.n += 1
        self.rented[str(self.n)] = {"id": self.n, "label": body["label"], "actual_status": "loading", "dph_total": 0.23,
                                    "public_ipaddr": "198.51.100.7", "body": body, "offer": offer_id}
        return str(self.n)

    def instances(self):
        return [i for i in self.rented.values() if not i.get("destroyed")]

    def destroy(self, iid):
        self.destroyed.append(iid)
        if iid in self.rented:
            self.rented[iid]["destroyed"] = True

    def credit(self):
        return 12.5


TMP = Path(tempfile.mkdtemp(prefix="bouldermesh-vast-"))
board = pullwork.Board(TMP / "machines.sqlite", TMP / "jobs", lambda: IMAGE, JobControl())
vast = FakeVast()
s = {**settings_mod.DEFAULTS, "compute.provider": "pull", "compute.image": IMAGE}
key = ["vk_123"]
told = []
fleet = vastfleet.Fleet(TMP / "vast.sqlite", board, lambda: s, lambda: key[0], lambda: "srv1", lambda: "https://boulders.example",
                        notify=lambda title, text: told.append((title, text)), log=lambda line: None, api=lambda k: vast)
ec2 = ec2fleet.Fleet(TMP / "ec2.sqlite", board, lambda: s, lambda: {}, lambda: "srv1", lambda: "https://boulders.example",
                     log=lambda line: None, client=lambda name: None)

# --- checking, and what it asks vast.ai for ----------------------------------------------------------------------------
out = fleet.test()
assert "$12.50 of vast.ai credit" in out and "RTX 3090 in Texas, US at $0.220" in out and "2 offer(s)" in out and IMAGE in out, out
assert "$4.00/$2.00 a TB in/out" in out and "first 24 GB in: $0.10" in out, out
q = vast.queries[-1]
assert "RTX 3090" in q["gpu_name"]["in"] and "RTX_3090" in q["gpu_name"]["in"] and q["type"] == "ondemand"
assert q["gpu_ram"]["gte"] == 20 * 1024 and q["dph_total"]["lte"] == 0.5 and q["order"] == [["dph_total", "asc"]]
assert q["inet_down_cost"]["lte"] == 0.01 and q["inet_up_cost"]["lte"] == 0.01
key[0] = ""
try:
    fleet.test()
    raise AssertionError("should have refused")
except ValueError as e:
    assert "no vast.ai API key" in str(e)
key[0] = "vk_123"
print("checking OK")

# --- renting one: a balance of its own, the cheapest offer, its command -------------------------------------------------
try:
    fleet.start()
    raise AssertionError("should have refused")
except ValueError as e:
    assert "top it up first" in str(e) and "vast.ai balance" in str(e), e
assert not board.q("SELECT * FROM machines"), "nothing made"
fleet.top_up(10)
assert ec2.balance()["left"] == 0, "EC2's balance is its own"
r = fleet.start()
assert r["instance_id"] == "101" and r["instance_type"] == "RTX 3090" and r["price"] == 0.22 and r["image"] == IMAGE, r
assert r["region"] == "Texas, US" and r["state"] == "loading"
assert abs(r["cost"] - 24 * 0.004) < 1e-9 and r["down_cost"] == 0.004 and r["up_cost"] == 0.002, "its first download charged"
board.q("UPDATE machines SET sent_bytes=?, got_bytes=? WHERE id=?", 3 * 10**9, 10**9, r["machine_id"])
fleet.balance()
assert abs(fleet.row("101")["cost"] - (24 + 3) * 0.004 - 0.002) < 1e-4, fleet.row("101")
fleet.balance()
assert abs(fleet.row("101")["cost"] - (24 + 3) * 0.004 - 0.002) < 1e-4, "charged once"
m = board.get(r["machine_id"])
assert m["name"] == "vast.ai RTX 3090" and not m["revoked"]
body = vast.rented["101"]["body"]
assert body["image"] == IMAGE and body["runtype"] == "args" and body["disk"] == 80 and body["label"] == f"bouldermesh srv1 {m['id']}"
cmd = body["args"]
assert cmd[:2] == ["bash", "-c"]
token = board.token(m["id"])["token"]
assert f"--token {token}" in cmd[2] and f"--in-image {IMAGE}" in cmd[2] and "https://boulders.example/worker/bouldermesh_worker.py" in cmd[2]
script = TMP / "cmd.sh"
script.write_text(cmd[2])
assert subprocess.run(["bash", "-n", str(script)]).returncode == 0, "its command parses"
assert fleet.rate(0.22, 80) == 0.22, "vast.ai's price has its disk in it"
s["compute.vast.max_machines"] = 1
try:
    fleet.start()
    raise AssertionError("should have refused")
except ValueError as e:
    assert "1 vast.ai machine already running" in str(e) and "at most 1" in str(e), e
s["compute.vast.max_machines"] = 3
vast.taken = {11}
r2 = fleet.start()
assert vast.rented[r2["instance_id"]]["offer"] == 12 and r2["instance_type"] == "RTX 4090", "the first taken: the next"
vast.taken = {11, 12}
before = len(board.q("SELECT * FROM machines"))
try:
    fleet.start()
    raise AssertionError("should have failed")
except ValueError as e:
    assert "wouldn't rent one" in str(e) and "no_such_ask" in str(e), e
assert len(board.q("SELECT * FROM machines")) == before, "no machine left behind"
vast.offers_now = []
try:
    fleet.start()
    raise AssertionError("should have refused")
except ValueError as e:
    assert "no offer now" in str(e), e
print("renting OK")

# --- noticing them -------------------------------------------------------------------------------------------------------
fleet.sweep()
assert fleet.row("101")["state"] == "loading" and fleet.row("101")["address"] == "198.51.100.7"
board.q("UPDATE machines SET last_seen=? WHERE id=?", time.time(), r["machine_id"])
fleet.q("UPDATE ec2 SET started=? WHERE instance_id IN ('101', ?)", time.time() - vastfleet.LOADING - 60, r2["instance_id"])
vast.rented["101"]["actual_status"] = "running"
fleet.sweep()
assert not fleet.row("101")["ended"] and fleet.row("101")["state"] == "running", "it asked for work: kept"
r2 = fleet.row(r2["instance_id"])
assert r2["ended"] and "never asked for work" in r2["ended_why"] and board.get(r2["machine_id"])["revoked"]
assert r2["instance_id"] in vast.destroyed and "never came up" in told[-1][0], told[-1]

vast.taken, vast.offers_now = set(), FakeVast().offers_now
r3 = fleet.start()
board.q("UPDATE machines SET last_seen=? WHERE id=?", time.time(), r3["machine_id"])
vast.rented[r3["instance_id"]]["actual_status"] = "exited"
fleet.q("UPDATE ec2 SET started=? WHERE instance_id=?", time.time() - 3600, r3["instance_id"])
fleet.sweep()
assert not fleet.row(r3["instance_id"])["ended"], "exited only just now: given a while"
fleet._gone_since[r3["instance_id"]] -= vastfleet.GONE_FOR + 1
fleet.sweep()
r3 = fleet.row(r3["instance_id"])
assert r3["ended"] and "ended by vast.ai (exited" in r3["ended_why"] and "vast.ai machine" in told[-1][0], (r3, told[-1])
print("noticing OK")

# --- a newer image: given no new climb, and ended once its climb is done ---------------------------------------------------
s["compute.image"] = "ghcr.io/me/bouldermesh:def-gpu"
fleet.sweep()
r1 = fleet.row("101")
assert r1["stop_why"] == "image" and board.parked.get(r1["machine_id"]), r1
fleet.sweep()
r1 = fleet.row("101")
assert r1["ended"] and "newer image" in r1["ended_why"], r1
print("newer image OK")

# --- the board gives a machine in an image only its jobs --------------------------------------------------------------------
for j in list(board.jobs.values()):
    board.jobs.pop(j.id)
old = board._new_job("reconstruct", {}, {}, "old climb", IMAGE)
m = board.get(board.add("vast.ai test")["id"])
said = board.work(m, "203.0.113.9", {"client": "test", "in_image": "ghcr.io/me/bouldermesh:def-gpu", "version": 38})
assert "job" not in said and "runs only in ghcr.io/me/bouldermesh:def-gpu" in said["why"], said
said = board.work(m, "203.0.113.9", {"client": "test", "in_image": IMAGE, "version": 38})
assert said["job"]["id"] == old.id and said["job"]["image"] == IMAGE, said
print("board OK")
print("ALL VAST FLEET TESTS PASSED")
