#!/usr/bin/env python3
"""One address fetching many meshes' GLBs, as a scraper would: counted per address over an hour (server.mesh_fetched()),
told of once a day with where it's from; this server's own and LAN addresses never.

    python3 tests/test_mesh_sprees.py
"""
from __future__ import annotations

import os
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp(prefix="bouldermesh-sprees-")
os.environ["DATA_DIR"] = tmp

import server  # noqa: E402

try:
    sent = []
    server.NOTIFIER.send = lambda *a, **k: sent.append(a)
    server.threading.Thread = lambda target, args=(), kwargs=None, daemon=None: type("T", (), {"start": lambda self: target(*args, **(kwargs or {}))})()
    headers = {"cf-ipcity": "Lyon", "cf-region": "Auvergne-Rhone-Alpes", "cf-ipcountry": "FR", "cf-iplatitude": "45.76",
               "cf-iplongitude": "4.83", "User-Agent": "python-requests/2.32"}
    t0, most = 1_800_000_000.0, server.MESH_SPREE[0]
    told = [server.mesh_fetched("8.8.8.8", f"{i:012x}", headers, now=t0 + i) for i in range(most)]
    assert told == [None] * most and not sent, "up to the limit: nothing"
    assert server.mesh_fetched("8.8.8.8", f"{0:012x}", headers, now=t0 + 30) is None and not sent, "the same mesh again isn't another"
    assert server.mesh_fetched("8.8.8.8", "f" * 12, headers, now=t0 + 60) == most + 1
    (title, text, actions, priority, tags), = sent
    assert "Lyon, Auvergne-Rhone-Alpes, FR" in text and "python-requests 2.32" in text and "8.8.8.8" in text, text
    assert actions[0]["label"] == "Map" and "45.7600" in actions[0]["url"], actions
    assert server.mesh_fetched("8.8.8.8", "e" * 12, headers, now=t0 + 120) is None and len(sent) == 1, "once a day"
    # spread over more than an hour: never more than the limit at once
    for i in range(3 * most):
        assert server.mesh_fetched("1.1.1.1", f"{i:012x}", {}, now=t0 + i * 3600 / most * 1.2) is None
    for ip in ("127.0.0.1", "10.0.0.5", "172.17.0.1", "203.0.113.9", "not an address", ""):
        assert all(server.mesh_fetched(ip, f"{i:012x}", {}, now=t0) is None for i in range(most + 5)), ip
    assert len(sent) == 1
    # told without a place when Cloudflare gives none, and not at all with the setting off
    for i in range(most + 1):
        server.mesh_fetched("2606:4700::1111", f"{i:012x}", {}, now=t0)
    assert "somewhere Cloudflare didn't say" in sent[-1][1] and sent[-1][2] is None, sent[-1]
    server.settings().update({"notify.mesh_sprees": False})
    for i in range(most + 1):
        server.mesh_fetched("9.9.9.9", f"{i:012x}", {}, now=t0)
    assert len(sent) == 2, "the setting off: logged, not told"
    server.settings().update({"notify.mesh_sprees": True})
    # a machine of ours (its thumbnails, rendered on the site's pages): not told of, unless it was last heard from long ago
    mid = server.MACHINES.add("worker")["id"]
    server.MACHINES.q("UPDATE machines SET last_ip=?, last_seen=? WHERE id=?", "18.191.255.103", t0 - 600, mid)
    assert all(server.mesh_fetched("18.191.255.103", f"{i:012x}", {}, now=t0) is None for i in range(most + 5)) and len(sent) == 2
    # nor its fetching the worker script, nor an EC2 machine's setting itself up (ec2fleet's user data), as someone's
    server.DOWNLOADS.last, server.DOWNLOADS.gap = 0.0, 0.0
    worker = server.script_downloaded("worker")
    worker({"ip": "18.191.255.103", "ua": "curl/8.5.0", "headers": {}})
    worker({"ip": "3.14.15.92", "ua": "bouldermesh-worker-setup", "headers": {}})
    assert len(sent) == 2, sent
    assert "-A bouldermesh-worker-setup" in server.ec2fleet.Fleet.user_data(None, "https://x.example", "bmw_t")
    worker({"ip": "3.14.15.93", "ua": "curl/8.5.0", "headers": {}})
    assert len(sent) == 3 and sent[-1][0] == "Someone downloaded the worker script", sent
    del sent[-1]
    server.MACHINES.q("UPDATE machines SET last_seen=? WHERE id=?", t0 - 2 * server.MACHINE_IP_KEPT, mid)
    server._spree_told.clear(); server._mesh_seen.clear()
    for i in range(most + 1):
        server.mesh_fetched("18.191.255.103", f"{i:012x}", {}, now=t0)
    assert len(sent) == 3, "a machine not heard from in days: told"
    print("sprees told OK")

    # who was signed in from there lately, named; ignore and block from the notification's buttons (notify_act())
    server.account_seen("8.8.4.4", "account Ana", now=t0 - 600)
    server.account_seen("8.8.4.4", "the editing token", now=t0 - 90000)    # over a day ago: not named
    server.settings().update({"notify.topic": "t", "notify.reply_topic": "r", "notify.enabled": True})
    for i in range(most + 1):
        server.mesh_fetched("8.8.4.4", f"{i:012x}", {}, now=t0)
    title, text, actions, _, _ = sent[-1]
    assert "Signed in from there lately: account Ana." in text and "editing token" not in text, text
    bodies = {a["label"]: a["body"] for a in actions if a["action"] == "http"}
    assert set(bodies) == {"Ignore", "Block"}, actions
    verb, kind, rid = server.NOTIFIER.verify(bodies["Ignore"])
    assert (verb, kind, rid) == ("ignore", "address", "8.8.4.4")
    assert "ignored" in server.notify_act(verb, kind, rid) and server.addresses().is_ignored("8.8.4.4")
    server._spree_told.clear()
    assert all(server.mesh_fetched("8.8.4.4", f"{i:012x}", {}, now=t0 + 5) is None for i in range(most + 5)), "ignored"
    assert "accounts" not in text and "No account" in sent[-2][1], sent[-2]

    # blocked: here, and at Cloudflare with a token (a stand-in for its API), its rule taken away on unblocking
    calls = []

    def cf(token, method, path, body=None):
        calls.append((method, path, body))
        if path.startswith("/zones?name="):
            return {"result": [{"id": "zone1"}] if path.endswith("=example.org") else []}
        return {"result": {"id": "rule9"}}
    marks = server.addresses()
    assert "here only (no Cloudflare token)" in server.notify_act("block", "address", "1.1.1.1") and marks.is_blocked("1.1.1.1")
    assert server.addresses().forget("1.1.1.1") == "1.1.1.1 unblocked" and not marks.is_blocked("1.1.1.1")
    marks.cf, marks.token, marks.zone_name = cf, lambda: "tok", lambda: "www.example.org"
    assert "here and at Cloudflare" in marks.mark("2606:4700:0::1111", "block") and marks.is_blocked("2606:4700::1111")
    assert calls[-1][1] == "/zones/zone1/firewall/access_rules/rules" and calls[-1][2]["configuration"] == {"target": "ip6", "value": "2606:4700::1111"}, calls
    row, = [r for r in marks.listing() if r["ip"] == "2606:4700::1111"]
    assert row["mark"] == "block" and row["at_cloudflare"], row
    assert "ignored" in marks.mark("2606:4700::1111", "ignore") and calls[-1][:2] == ("DELETE", "/zones/zone1/firewall/access_rules/rules/rule9")
    assert not marks.is_blocked("2606:4700::1111") and marks.is_ignored("2606:4700::1111")
    def failing(token, method, path, body=None):
        raise RuntimeError("Cloudflare said Authentication error")
    marks.cf = failing
    assert "here only (Cloudflare: Cloudflare said Authentication error)" in marks.mark("9.9.9.9", "block") and marks.is_blocked("9.9.9.9")
    marks.load()
    assert marks.is_blocked("9.9.9.9") and marks.is_ignored("8.8.4.4"), "kept in the database"
    for bad in ("", "nope", "1.2.3"):
        try:
            marks.mark(bad, "block")
            raise AssertionError(bad)
        except ValueError:
            pass
    print("ignore and block OK")
    print("ALL MESH SPREE TESTS PASSED")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
