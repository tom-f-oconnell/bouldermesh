"""Accounts: invites, tokens, roles, the terms, pairing a second device, and what an account's token may change on a
running server (its own sets of beta, and nothing else).

    OMP_NUM_THREADS=4 venv/bin/python tests/test_accounts.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))
import accounts  # noqa: E402
import beta  # noqa: E402
import heading  # noqa: E402
from test_public import AUTH, Server, req  # noqa: E402


def refused(call, *args, **kw) -> str:
    try:
        call(*args, **kw)
    except accounts.Refused as e:
        return str(e)
    raise AssertionError("wasn't refused")


# --- the module ----------------------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    a = accounts.Accounts(Path(tmp) / "accounts.sqlite")
    inv = a.invite(note="for Ana", now=1000.0)
    assert len(inv["code"]) >= 20 and a.invites(now=1001.0)[0]["note"] == "for Ana" and "code" not in a.invites(now=1001.0)[0]
    assert "at least two" in refused(a.join, inv["code"], " ", now=1001.0) and "isn't good" in refused(a.join, "nope", "Ana", now=1001.0)
    ana = a.join(inv["code"], "  Ana   B ", "a browser", now=1002.0)
    assert ana["user"]["name"] == "Ana B" and ana["user"]["role"] == "user" and not ana["user"]["accepted"] and a.invites(now=1003.0) == []
    assert "isn't good" in refused(a.join, inv["code"], "Someone else", now=1003.0), "an invite works once"
    late = a.invite(now=1000.0, days=1)
    assert "isn't good" in refused(a.join, late["code"], "Late", now=1000.0 + 86401), "and not after it runs out"
    assert "taken" in refused(a.join, a.invite(now=1000.0)["code"], "ana b", now=1004.0)
    # an invite taken back: its link makes no account; one used, or a bad id, isn't there to take back
    back = a.invite(note="for Bo", now=1000.0)
    bid = next(i["id"] for i in a.invites(now=1001.0) if i["note"] == "for Bo")
    assert a.rescind(bid) and not a.rescind(bid) and not a.rescind("nothing!") and not a.rescind("x' OR 1")
    assert all(i["note"] != "for Bo" for i in a.invites(now=1001.0))
    assert "isn't good" in refused(a.join, back["code"], "Bo C", now=1002.0)
    assert a.user_for(ana["token"])["id"] == ana["user"]["id"] and a.user_for("x" + ana["token"]) is None and a.user_for(None) is None
    # the terms: this version or none
    assert "changed" in refused(a.accept, ana["user"]["id"], accounts.TERMS_VERSION + 1)
    assert a.accept(ana["user"]["id"], accounts.TERMS_VERSION)["accepted"] and a.user_for(ana["token"])["accepted"]
    # another device: a code good once, for ten minutes
    code = a.pair_code(ana["user"]["id"], now=2000.0)["code"]
    assert "isn't good" in refused(a.take_pair, code, now=2000.0 + accounts.PAIR_SECONDS + 1)
    code = a.pair_code(ana["user"]["id"], now=3000.0)["code"]
    phone = a.take_pair(code, "a phone", now=3001.0)
    assert phone["user"]["id"] == ana["user"]["id"] and phone["token"] != ana["token"] and "isn't good" in refused(a.take_pair, code, now=3002.0)
    assert a.users()[0]["devices"] == 2
    # signing out one device, then all; a closed account's tokens are no use
    assert a.sign_out(ana["user"]["id"], phone["token"]) == 1 and a.user_for(phone["token"]) is None and a.user_for(ana["token"])
    mod = a.join(a.invite("moderator", ["c1"], now=1000.0)["code"], "Mo", now=1005.0)["user"]
    assert accounts.may_moderate(mod, "c1") and not accounts.may_moderate(mod, "c2") and not accounts.may_moderate(a.get(ana["user"]["id"]), "c1")
    assert accounts.may_moderate(a.change(mod["id"], {"areas": ["*"]}), "c2") and accounts.may_moderate({"role": "owner", "areas": []}, None)
    assert a.change(ana["user"]["id"], {"quota_mb": 500})["quota_mb"] == 500 and "megabytes" in refused(a.change, ana["user"]["id"], {"quota_mb": -1})
    assert "role" in refused(a.change, ana["user"]["id"], {"role": "king"}) and "moderator" in refused(a.invite, "king")
    assert a.invite("owner", now=1000.0)["role"] == "owner", "an editor, from an invite"
    # george: a user whose phone apps draw only in the screen's top half; nothing more may it do
    geo = a.join(a.invite("george", now=1000.0)["code"], "George", now=1006.0)["user"]
    assert geo["role"] == "george" and accounts.RANK["george"] == accounts.RANK["user"] and not accounts.may_moderate(geo, "c1")
    # the gyms it climbs at: in its own order, each once, told back to it; so many at most
    assert a.get(ana["user"]["id"])["gyms"] == [] and a.change(ana["user"]["id"], {"gyms": ["bb", "aa", "bb"]})["gyms"] == ["bb", "aa"]
    assert accounts.public(a.get(ana["user"]["id"]))["gyms"] == ["bb", "aa"]
    assert "at most" in refused(a.change, ana["user"]["id"], {"gyms": [f"{i:08x}" for i in range(accounts.GYMS_MOST + 1)]})
    assert a.change(ana["user"]["id"], {"gyms": []})["gyms"] == []
    a.change(ana["user"]["id"], {"disabled": True})
    assert a.user_for(ana["token"]) is None and a.get(ana["user"]["id"])["disabled"]
    assert accounts.RANK["owner"] < accounts.RANK["moderator"] < accounts.RANK["user"] and "CC BY 4.0" in accounts.TERMS
print("accounts OK")

# --- groups: made by owners, editors and moderators; members added, a link many may join with, at most GROUP_MOST -------
with tempfile.TemporaryDirectory() as tmp:
    a = accounts.Accounts(Path(tmp) / "accounts.sqlite")
    mk = lambda role, name: a.join(a.invite(role, now=1000.0)["code"], name, now=1001.0)["user"]       # noqa: E731
    mo, ed, us = mk("moderator", "Mo"), mk("editor", "Ed"), mk("user", "Us")
    assert "made by" in refused(a.make_group, us, "Crew") and "two characters" in refused(a.make_group, mo, " x ")
    g = a.make_group(mo, "  Tuesday   crew ", now=1002.0)
    assert g["name"] == "Tuesday crew" and g["admin"] == mo["id"] and g["members"] == [mo["id"]] and g["link"] is None
    assert a.add_member(g["id"], us["id"], mo["id"], now=1002.5) is False and a.group(g["id"])["members"] == [mo["id"], us["id"]]
    assert "no such account" in refused(a.add_member, g["id"], "nope", mo["id"])
    assert [x["id"] for x in a.groups_of(us["id"])] == [g["id"]] and a.groups_of(ed["id"]) == [] and len(a.groups_of(None, every=True)) == 1
    assert "isn't good" in refused(a.linked_group, "anything", now=1003.0) and "isn't good" in refused(a.join, None, "Al", now=1003.0, group_link="x")
    code = a.group_link(g["id"], now=1003.0)["link"]
    assert a.linked_group(code, now=1004.0)["id"] == g["id"]
    al = a.join(None, "Al", now=1004.0, group_link=code)
    bea = a.join(None, "Bea", now=1005.0, group_link=code)
    assert al["user"]["role"] == "user" and al["group"]["id"] == g["id"] and al["full"] is False, "a link works more than once"
    assert a.group(g["id"])["members"][-2:] == [al["user"]["id"], bea["user"]["id"]] and al["user"]["invited_by"] == "group:" + g["id"]
    assert "isn't good" in refused(a.join, None, "Late", now=1003.0 + accounts.GROUP_LINK_DAYS * 86400 + 1, group_link=code), "until it runs out"
    new = a.group_link(g["id"], now=1006.0)["link"]
    assert new != code and "isn't good" in refused(a.linked_group, code, now=1007.0), "a new link: the one before no longer works"
    assert a.join_group(ed["id"], new, now=1007.0)[0]["members"][-1] == ed["id"]
    assert a.join_group(ed["id"], new, now=1008.0)[1] is False and a.group(g["id"])["members"].count(ed["id"]) == 1
    a.group_link(g["id"], on=False)
    assert "isn't good" in refused(a.linked_group, new, now=1009.0)
    # full: refused after GROUP_MOST, told once on filling, and again only after it had room
    most, accounts.GROUP_MOST = accounts.GROUP_MOST, 6
    try:
        code = a.group_link(g["id"], now=1010.0)["link"]
        assert len(a.group(g["id"])["members"]) == 5 and a.join(None, "Cy", now=1011.0, group_link=code)["full"] is True
        assert "full" in refused(a.join, None, "Di", now=1012.0, group_link=code) and not [u for u in a.users() if u["name"] == "Di"], "no account made"
        assert "full" in refused(a.add_member, g["id"], mk("user", "Di")["id"], mo["id"]) and "full" in refused(a.linked_group, code, now=1012.0)
        assert "admin stays" in refused(a.remove_member, g["id"], mo["id"])
        a.remove_member(g["id"], us["id"])
        assert a.add_member(g["id"], us["id"], mo["id"]) is True, "told again: it had room since"
    finally:
        accounts.GROUP_MOST = most
    # an account deleted leaves its groups, and the groups it ran go
    a.delete(bea["user"]["id"])
    assert bea["user"]["id"] not in a.group(g["id"])["members"]
    a.delete(mo["id"])
    assert a.group(g["id"]) is None and a.groups_of(us["id"]) == []
    assert len([a.make_group(ed, f"G{i}") for i in range(accounts.GROUPS_MOST)]) and "at most" in refused(a.make_group, ed, "One more")
# sharing with a group: everything (while the sharer is still in it), or one upload; and gyms' moderators
with tempfile.TemporaryDirectory() as tmp:
    a = accounts.Accounts(Path(tmp) / "accounts.sqlite")
    mk = lambda role, name: a.join(a.invite(role, now=1000.0)["code"], name, now=1001.0)["user"]       # noqa: E731
    mo, us, al, ot = mk("moderator", "Mo"), mk("user", "Us"), mk("user", "Al"), mk("user", "Ot")
    g = a.make_group(mo, "Crew")
    for u in (us, al):
        a.add_member(g["id"], u["id"], mo["id"])
    assert "no such group of yours" in refused(a.share_group, ot["id"], g["id"]), "only a member shares with it"
    a.share_group(us["id"], g["id"])
    assert a.group_shares_of(us["id"]) == [g["id"]] and us["id"] in a.sees(al["id"])[0] and us["id"] in a.sees(mo["id"])[0]
    assert us["id"] not in a.sees(ot["id"])[0] and us["id"] not in a.sees(us["id"])[0]
    a.add_member(g["id"], ot["id"], mo["id"])
    assert us["id"] in a.sees(ot["id"])[0], "one who joins sees it too"
    a.remove_member(g["id"], ot["id"])
    assert us["id"] not in a.sees(ot["id"])[0], "and one who leaves no longer"
    a.remove_member(g["id"], us["id"])
    assert us["id"] not in a.sees(al["id"])[0], "nor what one who left had shared"
    a.add_member(g["id"], us["id"], mo["id"])
    a.share_group(us["id"], g["id"], on=False)
    assert us["id"] not in a.sees(al["id"])[0] and a.group_shares_of(us["id"]) == []
    assert "no such group of yours" in refused(a.grant, "p1", "g:" + g["id"], ot["id"], owner=ot["id"])
    a.grant("p1", "g:" + g["id"], us["id"], owner=us["id"])
    assert a.group_grants_of("p1") == [g["id"]] and a.grants_of("p1") == [] and "p1" in a.sees(al["id"])[1] and "p1" not in a.sees(ot["id"])[1]
    a.drop_group_grants(g["id"], ["p1"])
    assert "p1" not in a.sees(al["id"])[1]
    a.grant("p1", "g:" + g["id"], us["id"], owner=us["id"])
    a.grant("p1", "g:" + g["id"], us["id"], on=False)
    assert a.group_grants_of("p1") == []
    a.grant("p1", "g:" + g["id"], us["id"], owner=us["id"])
    a.share_group(us["id"], g["id"])
    a.delete_group(g["id"])
    assert a.group_grants_of("p1") == [] and a.group_shares_of(us["id"]) == [] and a.sees(al["id"]) == (frozenset(), frozenset())
    # moderators of gyms
    assert not accounts.may_moderate_gym(mo, "g1") and accounts.may_moderate_gym(mk("editor", "Ed"), "g1")
    mo = a.change(mo["id"], {"mod_gyms": ["g1"]})
    assert mo["mod_gyms"] == ["g1"] and accounts.may_moderate_gym(mo, "g1") and not accounts.may_moderate_gym(mo, "g2")
    assert not accounts.may_moderate(mo, "g1"), "a gym isn't an area"
    assert accounts.may_moderate_gym(a.change(mo["id"], {"mod_gyms": ["*"]}), "g2") and not accounts.may_moderate_gym(a.change(us["id"], {"mod_gyms": ["*"]}), "g2")
print("groups OK")

# --- invites from an account's own page: the roles its role may give, who made them, at most INVITES_MOST open -------------
with tempfile.TemporaryDirectory() as tmp:
    a = accounts.Accounts(Path(tmp) / "accounts.sqlite")
    mk = lambda role, name: a.join(a.invite(role, now=1000.0)["code"], name, now=1000.0)["user"]     # noqa: E731
    ow, ed, mo, us = mk("owner", "Ow"), mk("editor", "Ed"), mk("moderator", "Mo"), mk("user", "Us")
    assert "owner, editors and moderators" in refused(a.invite, maker=us) and "user accounts" in refused(a.invite, "uploader", maker=mo)
    assert "or uploader" in refused(a.invite, "editor", maker=ed) and "or uploader" in refused(a.invite, "owner", maker=ow)
    up = a.invite("uploader", ["x"], "for Al", maker=ed, now=2000.0)
    al = a.join(up["code"], "Al", now=2001.0)["user"]
    assert al["role"] == "uploader" and al["areas"] == [] and al["invited_by"] == ed["id"], "made_by carried to invited_by, and no areas"
    assert a.invite(maker=mo, now=2000.0)["role"] == "user" and [i["made_by"] for i in a.invites(now=2002.0)] == [mo["id"]]
    assert a.invites(now=2002.0, made_by=ed["id"]) == [] and a.invites(now=2002.0, made_by=mo["id"])[0]["note"] is None
    made = [a.invite(maker=mo, now=2000.0) for _ in range(accounts.INVITES_MOST - 1)]
    assert made[-1].get("full") and not any(m.get("full") for m in made[:-1]), "the one that reaches the cap says so"
    assert "the most one account may" in refused(a.invite, maker=mo, now=2000.0) and a.invite(maker=ed, now=2000.0)
    assert len(a.invites(now=2000.0 + 15 * 86400, made_by=mo["id"])) == 0 and a.invite(maker=mo, now=2000.0 + 15 * 86400), "ones run out don't count"
    one = a.invites(now=2001.0, made_by=ed["id"])[0]["id"]
    assert not a.rescind(one, made_by=mo["id"]) and a.rescind(one, made_by=ed["id"]), "a maker takes back only its own"
    assert not [a.invite(maker=ow, now=2000.0) for _ in range(accounts.INVITES_MOST + 1)][-1].get("full"), "the owner has no cap"
    assert a.join(a.invite(now=3000.0)["code"], "Bo", now=3000.0)["user"]["invited_by"] and \
        len(a.get(a.join(a.invite(now=3000.0)["code"], "Cy", now=3000.0)["user"]["id"])["invited_by"]) == 8, "the admin page's: the invite's id"
print("invites OK")

# --- a set of beta's owner, and who sees it --------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    site = beta.new_set(d, name="Main")
    mine = [beta.new_set(d, owner="u1", author="Ana") for _ in range(beta.SETS_PER_USER)]
    assert site["owner"] is None and site["shared"] and mine[0]["owner"] == "u1" and mine[1]["name"] == "Beta 2"
    try:
        beta.new_set(d, owner="u1")
        raise AssertionError("an eleventh")
    except ValueError as e:
        assert "delete one first" in str(e)
    assert beta.new_set(d, owner="u2", shared=False)["shared"] is False, "another account has its own ten"
    seen = lambda *args, **kw: [s["name"] for s in beta.visible(beta.load_sets(d), *args, **kw)]       # noqa: E731
    assert len(seen()) == 11 and len(seen("u2")) == 12 and len(seen(every=True)) == 12
    try:
        beta.update_set(d, mine[0]["id"], {"holds": [{"p": [i, 0, 0], "role": "hand"} for i in range(beta.SET_HOLDS_MOST + 1)]})
        raise AssertionError("a hundred and one holds")
    except ValueError as e:
        assert "at most 100" in str(e)
    assert beta.update_set(d, mine[0]["id"], {"shared": False})["shared"] is False
print("sets' owners OK")

# --- on a running server ---------------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    mid = "ab" * 6
    (tmp / "data" / "meshes" / mid).mkdir(parents=True)
    srv = Server(tmp, EDIT_TOKEN="an-editing-token", READ_ONLY="auto", SITE_URL="https://rocks.example/")
    try:
        B, A = srv.url, f"http://127.0.0.1:{srv.admin_port}"
        admin = lambda name, body: req(A, "POST", f"/api/admin/actions/{name}", body)       # noqa: E731
        st, _, me = req(B, "GET", "/api/account")
        assert st == 200 and me["user"] is None and me["accounts"] and me["terms"]["version"] == accounts.TERMS_VERSION and me["limits"] == {"sets": 10, "holds": 100}
        st, _, made = admin("user-invite", {"note": "Ana"})
        assert st == 200 and made["invite"]["url"].startswith("https://rocks.example/?invite=") and made["users"]["invites"][0]["note"] == "Ana", made
        assert req(B, "POST", "/api/account/join", {"invite": "wrong", "name": "Ana"})[0] == 400
        st, _, ana = req(B, "POST", "/api/account/join", {"invite": made["invite"]["code"], "name": "Ana"})
        assert st == 201 and ana["user"]["name"] == "Ana" and ana["user"]["role"] == "user"
        ANA = {"Authorization": f"Bearer {ana['token']}"}
        assert req(B, "GET", "/api/account", headers=ANA)[2]["user"]["id"] == ana["user"]["id"] and req(B, "GET", "/api/account", headers=AUTH)[2]["owner"]
        # the phone apps' links, to accounts only: Android's latest build; the iPhone's TestFlight link once it's set
        apps = req(B, "GET", "/api/account", headers=ANA)[2]["apps"]
        assert apps["android"].endswith("/releases/download/android-latest/bouldermesh.apk") and apps["iphone"] is None, apps
        assert req(B, "GET", "/api/account")[2]["apps"] is None, "not to a browser with no account"
        assert req(A, "POST", "/api/admin/settings", {"apps.testflight_url": "https://testflight.apple.com/join/AbCd1234"})[0] == 200
        assert req(B, "GET", "/api/account", headers=ANA)[2]["apps"]["iphone"] == "https://testflight.apple.com/join/AbCd1234"
        assert req(A, "POST", "/api/admin/settings", {"apps.testflight_url": "https://example.com/x"})[0] == 400, "only a TestFlight link"
        # nothing before the terms are accepted; then its own sets of beta, and nothing else
        st, _, r = req(B, "POST", f"/api/meshes/{mid}/beta/sets", {"name": "Mine"}, ANA)
        assert st == 403 and "terms" in r["error"], r
        assert req(B, "POST", "/api/account/terms", {"version": 99}, ANA)[0] == 400
        assert req(B, "POST", "/api/account/terms", {"version": accounts.TERMS_VERSION}, ANA)[2]["user"]["accepted"]
        st, _, mine = req(B, "POST", f"/api/meshes/{mid}/beta/sets", {"name": "Mine", "author": "Somebody Else"}, ANA)
        assert st == 201 and mine["owner"] == ana["user"]["id"] and mine["author"] == "Ana" and mine["shared"], mine
        st, _, site = req(B, "POST", f"/api/meshes/{mid}/beta/sets", {"name": "The site's"}, AUTH)
        assert st == 201 and site["owner"] is None
        # its own gyms: one it can't see (or that isn't) is left out; and a climb set in a gym is an account's to ask for
        # (tests/test_replica_server.py has one made), where the gym is one it may see
        st, _, r = req(B, "POST", "/api/account/settings", {"gyms": ["00000000", "not a gym"]}, ANA)
        assert st == 200 and r["user"]["gyms"] == [], r
        assert req(B, "POST", "/api/gyms/00000000/replicas", {"mesh": mid, "set": "s"}, ANA)[0] == 404
        assert req(B, "POST", "/api/gyms/00000000/replicas", {"mesh": mid, "set": "s"})[0] == 401, "not a visitor's"
        hold = [{"p": [0, 1, 2], "role": "start"}]
        assert req(B, "PATCH", f"/api/meshes/{mid}/beta/sets/{mine['id']}", {"holds": hold, "author": "X"}, ANA)[2]["author"] == "Ana"
        assert req(B, "PATCH", f"/api/meshes/{mid}/beta/sets/{site['id']}", {"holds": hold}, ANA)[0] == 403
        assert req(B, "DELETE", f"/api/meshes/{mid}/beta/sets/{site['id']}", headers=ANA)[0] == 403
        for method, path in (("POST", f"/api/meshes/{mid}/holds"), ("POST", "/api/campaigns"), ("POST", "/api/projects/retry-interrupted"), ("DELETE", f"/api/meshes/{mid}"), ("PATCH", f"/api/meshes/{mid}")):
            assert req(B, method, path, {"holds": []}, ANA)[0] == 401, f"{method} {path} is the owner's"
        assert req(B, "POST", f"/api/meshes/{mid}/beta/sets", {"name": "x"})[0] == 401, "and nobody's without a token"
        # the owner's look at a video's beta beside it, and the video by a signed link, a range at a time
        beta.save(tmp / "data" / "meshes" / mid, {"status": "done", "videos": [{"url": "https://youtu.be/abcdefghijk", "tag": "0123abcd", "holds": [], "frames": 0}]})
        (tmp / "data" / "cache" / "videos").mkdir(parents=True, exist_ok=True)
        (tmp / "data" / "cache" / "videos" / "abcdefghijk.mp4").write_bytes(bytes(range(100)))
        dbg = f"/api/meshes/{mid}/beta/debug/0123abcd"
        assert req(B, "GET", dbg)[0] == 401 and req(B, "GET", dbg, headers=ANA)[0] == 403, "the owner's alone"
        st, _, seen = req(B, "GET", dbg, headers=AUTH)
        assert st == 200 and seen["poses"] == [] and seen["away"] is None and seen["video"].startswith(f"/api/meshes/{mid}/beta/video/0123abcd?"), seen
        assert req(B, "GET", f"/api/meshes/{mid}/beta/debug/ffffffff", headers=AUTH)[0] == 404
        st, h, body = req(B, "GET", seen["video"])
        assert st == 200 and body == bytes(range(100)) and h["Content-Type"] == "video/mp4" and h["Accept-Ranges"] == "bytes", (st, h)
        st, h, body = req(B, "GET", seen["video"], headers={"Range": "bytes=10-19"})
        assert st == 206 and body == bytes(range(10, 20)) and h["Content-Range"] == "bytes 10-19/100", (st, h)
        assert req(B, "GET", seen["video"], headers={"Range": "bytes=-5"})[2] == bytes(range(95, 100))
        assert req(B, "GET", seen["video"], headers={"Range": "bytes=200-"})[0] == 416
        assert req(B, "GET", seen["video"][:-4] + "0000")[0] == 403, "a link not signed here"
        assert req(B, "GET", seen["video"].replace("0123abcd", "0123abce"))[0] == 403, "nor for another video"
        # a set not shared: its owner's and the site's owner's to see; and not to copy by anyone else
        st, _, quiet = req(B, "POST", f"/api/meshes/{mid}/beta/sets", {"name": "Quiet", "shared": False}, AUTH)
        names = lambda h=None: [s["name"] for s in req(B, "GET", f"/api/meshes/{mid}/beta", headers=h)[2]["sets"]]     # noqa: E731
        assert names() == ["Mine", "The site's"] == names(ANA) and names(AUTH) == ["Mine", "The site's", "Quiet"]
        assert req(B, "POST", f"/api/meshes/{mid}/beta/sets", {"from": {"set": quiet["id"]}}, ANA)[0] == 400
        assert req(B, "PATCH", f"/api/meshes/{mid}/beta/sets/{mine['id']}", {"shared": False}, ANA)[2]["shared"] is False
        assert names() == ["The site's"] and names(ANA) == ["Mine", "The site's"]
        # one set each a climb: here, the mesh's (it has none); how new sets show, as the account says, and its others changed to that
        st, _, r = req(B, "POST", f"/api/meshes/{mid}/beta/sets", {"name": "Another"}, ANA)
        assert st == 409 and "already" in r["error"], (st, r)
        user = req(B, "GET", "/api/account", headers=ANA)[2]["user"]
        assert user["beta_vis"] == "named" and not user["beta_told"], user
        assert req(B, "POST", "/api/account/settings", {"beta_vis": "nobody"}, ANA)[0] == 400
        user = req(B, "POST", "/api/account/settings", {"beta_vis": "anon"}, ANA)[2]["user"]
        assert user["beta_vis"] == "anon" and user["beta_told"] and user["beta_anon"], user
        st, _, own = req(B, "GET", "/api/account/beta", headers=ANA)
        assert st == 200 and [(s["mesh"], s["name"], s["vis"]) for s in own["sets"]] == [(mid, "Mine", "private")], own
        assert names() == ["The site's"], "its private set stays so"
        other = "cd" * 6
        (tmp / "data" / "meshes" / other).mkdir()
        st, _, made = req(B, "POST", f"/api/meshes/{other}/beta/sets", {}, ANA)
        assert st == 201 and made["anon"] and made["shared"], made
        seen = req(B, "GET", f"/api/meshes/{other}/beta")[2]["sets"]
        assert seen[0]["anon_n"] == 1 and "author" not in seen[0] and "owner" not in seen[0], seen
        assert req(B, "GET", f"/api/meshes/{other}/beta", headers=ANA)[2]["sets"][0]["author"] == "Ana", "but to itself"
        st, _, r = req(B, "POST", "/api/account/beta", {"vis": "named", "sets": [[other, made["id"]]]}, ANA)
        assert st == 200 and r["changed"] == 1 and sorted(s["vis"] for s in r["sets"]) == ["named", "private"], r
        assert req(B, "GET", f"/api/meshes/{other}/beta")[2]["sets"][0]["author"] == "Ana"
        req(B, "POST", "/api/account/settings", {"beta_vis": "named"}, ANA)
        assert req(B, "DELETE", f"/api/meshes/{other}/beta/sets/{made['id']}", headers=ANA)[0] == 200
        # a set from before sets said whether they're anonymous: as its owner's beta_anon was, and stays so when that changes
        beta.save_sets(tmp / "data" / "meshes" / other, [{"id": "old1", "name": "Old", "holds": [], "owner": ana["user"]["id"], "shared": True, "created": 1}])
        assert "anon_n" not in req(B, "GET", f"/api/meshes/{other}/beta")[2]["sets"][0]
        req(B, "POST", "/api/account/settings", {"beta_vis": "anon"}, ANA)
        assert "anon_n" not in req(B, "GET", f"/api/meshes/{other}/beta")[2]["sets"][0], "changing the setting changes none of its sets"
        assert beta.load_sets(tmp / "data" / "meshes" / other)[0]["anon"] is False
        req(B, "POST", "/api/account/settings", {"beta_vis": "named"}, ANA)
        beta.save_sets(tmp / "data" / "meshes" / other, [])
        # another device, by a code; signing out; an account closed from the admin page
        made = req(B, "POST", "/api/account/pair", {}, ANA)[2]
        code = made["code"]
        assert made["link"].endswith(f"/#signin={code}") and "qr" in made, made     # the QR (with segno) a phone scans
        st, _, phone = req(B, "POST", "/api/account/pair/take", {"code": code, "label": "a phone"})
        PHONE = {"Authorization": f"Bearer {phone['token']}"}
        assert st == 201 and req(B, "GET", "/api/account", headers=PHONE)[2]["user"]["name"] == "Ana"
        assert req(B, "POST", "/api/account/pair/take", {"code": code})[0] == 400
        assert req(B, "POST", "/api/account/signout", {}, PHONE)[0] == 200 and req(B, "GET", "/api/account", headers=PHONE)[2]["user"] is None
        st, _, state = admin("user-change", {"id": ana["user"]["id"], "role": "moderator", "areas": ["*"], "quota_mb": 4000})
        assert st == 200 and state["users"]["list"][0]["role"] == "moderator" and state["users"]["list"][0]["quota_mb"] == 4000
        # an editor (the owner's role): whatever the editing token may change, from its account's own token
        assert not req(B, "GET", "/api/status", headers=ANA)[2]["editor"]
        admin("user-change", {"id": ana["user"]["id"], "role": "owner"})
        assert req(B, "GET", "/api/status", headers=ANA)[2]["editor"] and req(B, "GET", "/api/account", headers=ANA)[2]["owner"]
        assert req(B, "PATCH", f"/api/meshes/{mid}/beta/sets/{site['id']}", {"holds": hold}, ANA)[0] == 200
        assert req(B, "POST", "/api/projects/retry-interrupted", {}, ANA)[0] != 401
        assert req(B, "GET", "/api/status", headers=ANA)[2]["owner"] and req(B, "GET", "/api/status", headers=ANA)[2]["admin"]
        # an editor: as the owner, but for deleting, beta kept private, and where the admin page is
        admin("user-change", {"id": ana["user"]["id"], "role": "editor"})
        st = req(B, "GET", "/api/status", headers=ANA)[2]
        assert st["editor"] and not st["owner"] and st["admin"] is None and not req(B, "GET", "/api/account", headers=ANA)[2]["owner"]
        assert req(B, "GET", "/api/status", headers=AUTH)[2]["owner"] and req(B, "GET", "/api/status", headers=AUTH)[2]["admin"]
        assert req(B, "PATCH", f"/api/meshes/{mid}/beta/sets/{site['id']}", {"holds": hold}, ANA)[0] == 200, "another's shared set"
        assert req(B, "PATCH", f"/api/meshes/{mid}/beta/sets/{quiet['id']}", {"holds": hold}, ANA)[0] == 403, "but not one kept private"
        assert names(ANA) == ["Mine", "The site's"], "nor sees it"
        for path in (f"/api/meshes/{mid}", "/api/climbs/abcdef", "/api/campaigns/abcdef"):
            st, _, r = req(B, "DELETE", path, headers=ANA)
            assert st == 403 and "owner" in r["error"], (path, st, r)
        assert req(B, "DELETE", "/api/campaigns/abcdef", headers=AUTH)[0] == 200, "the owner may"
        theirs = req(B, "POST", "/api/projects", {"name": "the site's"}, AUTH)[2]["id"]
        own = req(B, "POST", "/api/projects", {"name": "Ana's"}, ANA)[2]["id"]
        st, _, r = req(B, "POST", f"/api/projects/{theirs}/reconstruct", {}, ANA)
        assert st == 403 and "owner" in r["error"], (st, r)
        assert req(B, "POST", f"/api/projects/{own}/reconstruct", {}, ANA)[0] != 403, "its own"
        assert req(B, "DELETE", f"/api/projects/{theirs}", headers=ANA)[0] == 403, "another's project is the owner's to delete"
        st, _, r = req(B, "DELETE", f"/api/projects/{own}", headers=ANA)
        assert st == 200 and req(B, "GET", f"/api/projects/{own}", headers=AUTH)[2].get("deleted_at"), "its own, only marked"
        st, _, r = req(B, "POST", "/api/debug/files?kind=a&session=b&name=c", b"x", ANA)
        assert st == 403, (st, r)
        for method, path in (("POST", "/api/campaigns"), ("POST", "/api/campaigns/abcdef/rebuild"), ("POST", "/api/campaigns/abcdef/pause"),
                             ("POST", "/api/campaigns/abcdef/options"), ("POST", "/api/climbs/abcdef/harvest"), ("POST", f"/api/meshes/{mid}/beta"),
                             ("POST", f"/api/meshes/{mid}/scale"), ("POST", "/api/meshes/beta-all"), ("POST", "/api/meshes/scale-all"),
                             ("POST", f"/api/meshes/{mid}/links"), ("DELETE", f"/api/meshes/{mid}/links/abcdef"), ("POST", f"/api/meshes/{mid}/prefer"),
                             ("POST", "/api/projects/retry-interrupted"), ("POST", "/api/projects/abcdef/retry"), ("POST", "/api/projects/abcdef/stop"),
                             ("POST", "/api/projects/abcdef/next")):
            st, _, r = req(B, method, path, {}, ANA)
            assert st == 403 and "owner" in r["error"], (method, path, st, r)
        # who changed what, and the owner putting it back: a facing, and a set of beta's holds
        assert req(B, "PATCH", f"/api/meshes/{mid}/heading", {"deg": 90}, ANA)[0] == 200
        before = req(B, "GET", f"/api/meshes/{mid}/beta", headers=AUTH)[2]["sets"]
        assert req(B, "PATCH", f"/api/meshes/{mid}/beta/sets/{site['id']}", {"holds": [{"p": [3, 3, 3], "role": "finish"}]}, ANA)[0] == 200
        st, _, log = admin("changes", {"who": "Ana"})
        kinds = [c["kind"] for c in log["changes"]]
        assert st == 200 and kinds[:2] == ["beta-set", "heading"] and all(c["who"] == "Ana" and c["revertable"] for c in log["changes"][:2]), log
        assert "Ana" in log["people"] and not any(c["kind"] == "request" for c in log["changes"])
        every = admin("changes", {"who": "Ana", "requests": True})[2]["changes"]
        assert any(c["kind"] == "request" and c["what"] == f"PATCH /api/meshes/{mid}/heading" for c in every)
        assert any(c["kind"] == "request" and c["status"] == 403 and c["what"] == "POST /api/campaigns" for c in every), "refused ones too"
        for c in log["changes"][:2]:
            st, _, r = admin("change-revert", {"id": c["id"]})
            assert st == 200 and r["reverted"] == c["id"], r
        assert (heading.load(tmp / "data" / "meshes" / mid) or {}).get("edited") is None, "facing as it was: not turned by hand"
        assert req(B, "GET", f"/api/meshes/{mid}/beta", headers=AUTH)[2]["sets"] == before, "the holds as they were"
        st, _, r = admin("change-revert", {"id": log["changes"][0]["id"]})
        assert st == 400, "nothing left to put back"
        log = admin("changes", {})[2]["changes"]
        assert [c["who"] for c in log[:2]] == ["the owner (admin page)"] * 2 and all(c["revertable"] for c in log[:2]), log[:4]
        assert {log[2]["reverted_by"], log[3]["reverted_by"]} == {log[0]["id"], log[1]["id"]}, "each says what put it back"
        # a video's beta as found, changed by an editor: renamed, a hold's role, a hold left out, hidden; each put back
        holds = [{"id": 0, "p": [0, 0, 0], "role": "start"}, {"id": 1, "p": [0, 1, 0], "role": "hand"}, {"id": 2, "p": [0, 2, 0], "role": "foot", "off": True}]
        beta.save(tmp / "data" / "meshes" / mid, {"status": "done", "videos": [{"url": "https://youtu.be/abcdefghijk", "tag": "0123abcd", "holds": holds, "frames": 1},
                                                                             {"url": "https://youtu.be/bbcdefghijk", "tag": "4567abcd", "holds": holds[:1], "frames": 1}]})
        vid = f"/api/meshes/{mid}/beta/videos/0123abcd"
        found = lambda h=None: {v["tag"]: v for v in req(B, "GET", f"/api/meshes/{mid}/beta", headers=h)[2]["found"]["videos"]}     # noqa: E731
        assert req(B, "POST", vid, {"name": "Ana Climber"}, ANA)[0] == 200
        assert req(B, "POST", vid, {"hold": {"id": 1, "role": "finish"}}, ANA)[0] == 200
        assert req(B, "POST", vid, {"hold": {"id": 0, "drop": True}}, ANA)[0] == 200
        assert req(B, "POST", vid, {"hold": {"id": 2, "keep": True}}, ANA)[0] == 200
        assert req(B, "POST", vid, {"hold": {"id": 9, "role": "hand"}}, ANA)[0] == 400
        assert req(B, "POST", vid, {"name": "x"}, {"Authorization": "Bearer nobody"})[0] == 401
        v = found()["0123abcd"]
        assert v["label"] == "Ana Climber" and [(h["id"], h["role"], bool(h.get("off"))) for h in v["holds"]] == [(1, "finish", False), (2, "foot", False)], v
        assert [h.get("dropped") for h in found(AUTH)["0123abcd"]["holds"]] == [True, None, None], "editors see what's left out"
        assert req(B, "POST", vid, {"hidden": True}, ANA)[0] == 200
        assert "0123abcd" not in found() and found(AUTH)["0123abcd"]["hidden"], "hidden from visitors, not editors"
        bv = [c for c in admin("changes", {"kind": "beta-video"})[2]["changes"]]
        assert len(bv) == 5 and all(c["who"] == "Ana" for c in bv) and "hidden" in bv[0]["what"], bv
        admin("change-revert", {"id": bv[0]["id"]})
        assert "0123abcd" in found(), "shown again"
        admin("change-revert", {"id": bv[-1]["id"]})
        assert "label" not in found()["0123abcd"] and found()["0123abcd"]["holds"] == holds, "back to before the rename: no edits at all"
        admin("user-change", {"id": ana["user"]["id"], "role": "moderator"})
        admin("user-change", {"id": ana["user"]["id"], "disabled": True})
        assert req(B, "GET", "/api/account", headers=ANA)[2]["user"] is None and req(B, "DELETE", f"/api/meshes/{mid}/beta/sets/{mine['id']}", headers=ANA)[0] == 401
        # guessing invites is slowed
        codes = [req(B, "POST", "/api/account/join", {"invite": f"guess{i}", "name": "Guess"})[0] for i in range(12)]
        assert codes[-1] == 429 and 400 in codes, codes
    finally:
        out = srv.stop()
    assert "account made: Ana (user)" in out
print("the server's accounts OK")

# --- groups on a running server ------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    srv = Server(tmp, EDIT_TOKEN="an-editing-token", READ_ONLY="auto", SITE_URL="https://rocks.example/")
    try:
        B, A = srv.url, f"http://127.0.0.1:{srv.admin_port}"
        admin = lambda name, body: req(A, "POST", f"/api/admin/actions/{name}", body)[2]       # noqa: E731

        def join(name: str, role: str = "user") -> tuple[dict, dict]:
            made = req(B, "POST", "/api/account/join", {"invite": admin("user-invite", {"role": role})["invite"]["code"], "name": name})[2]
            return made["user"], {"Authorization": f"Bearer {made['token']}"}
        mo, MO = join("Mo", "moderator")
        us, US = join("Us")
        ot, OT = join("Ot", "owner")
        # invites not tied to a group, from an account's own page
        assert req(B, "GET", "/api/account/invites", headers=US)[2]["roles"] == [] and req(B, "POST", "/api/account/invites", {}, US)[0] == 400
        assert req(B, "POST", "/api/account/invites", {"role": "uploader"}, MO)[0] == 400
        st, _, got = req(B, "POST", "/api/account/invites", {"role": "user", "note": " for Di "}, MO)
        assert st == 200 and got["invite"]["url"].startswith("https://rocks.example/?invite=") and got["roles"] == ["user"] and got["most"] == 20
        assert got["invites"][0]["note"] == "for Di" and got["invites"][0]["by"] is None and "code" not in got["invites"][0]
        assert req(B, "GET", "/api/account/invites", headers=OT)[2]["invites"][0]["by"] == "Mo" and \
            req(B, "GET", "/api/account/invites", headers=OT)[2]["most"] is None, "the owner sees everyone's, with no cap"
        assert [i["by"] for i in admin("user-invite", {})["users"]["invites"]][:2] == [None, "Mo"], "the admin page: who made each"
        di = req(B, "POST", "/api/account/join", {"invite": got["invite"]["url"].split("=")[1], "name": "Di"})[2]["user"]
        assert di["role"] == "user"
        iid = req(B, "POST", "/api/account/invites", {"role": "user"}, MO)[2]["invites"][0]["id"]
        assert req(B, "POST", f"/api/account/invites/{iid}/rescind", {}, US)[0] == 404
        assert req(B, "POST", f"/api/account/invites/{iid}/rescind", {}, MO)[2]["invites"] == []
        assert req(B, "POST", "/api/account/groups", {"name": "Crew"}, US)[0] == 400, "a user doesn't make groups"
        assert req(B, "GET", "/api/account/groups", headers=US)[2] == {"groups": [], "may_make": False, "most": 100}
        st, _, got = req(B, "POST", "/api/account/groups", {"name": "Crew"}, MO)
        g = got["groups"][0]
        assert st == 200 and got["may_make"] and g["manage"] and g["member"] and g["admin"]["name"] == "Mo" and g["link"] is None, got
        at = f"/api/account/groups/{g['id']}/"
        assert req(B, "POST", at + "link", {"on": True}, US)[0] == 403, "not Us's group to run"
        got = req(B, "POST", at + "link", {"on": True}, MO)[2]
        url = got["groups"][0]["link"]["url"]
        assert url.startswith("https://rocks.example/?group="), got
        code = url.split("=", 1)[1]
        assert req(B, "GET", "/api/groups/link?code=" + code)[2]["name"] == "Crew" and req(B, "GET", "/api/groups/link?code=nope")[0] == 404
        made = [req(B, "POST", "/api/account/join", {"group": code, "name": n})[2] for n in ("Al", "Bea")]
        assert all(m["user"]["role"] == "user" for m in made), made
        st, _, joined = req(B, "POST", "/api/account/groups/join", {"code": code}, US)
        assert st == 200 and joined["joined"] == "Crew"
        # a member sees the others, but runs nothing; the site's owner runs every group, in it or not
        seen = req(B, "GET", "/api/account/groups", headers=US)[2]["groups"][0]
        assert [u["name"] for u in seen["members"]] == ["Mo", "Al", "Bea", "Us"] and not seen["manage"] and seen["link"] is None, seen
        assert req(B, "POST", at + "members", {"user": made[0]["user"]["id"], "add": False}, US)[0] == 403
        owner = req(B, "GET", "/api/account/groups", headers=OT)[2]["groups"][0]
        assert owner["manage"] and not owner["member"] and owner["link"]["url"] == url
        assert req(B, "POST", at + "members", {"user": made[0]["user"]["id"], "add": False}, OT)[0] == 200
        assert req(B, "POST", at + "members", {"user": us["id"], "add": False}, US)[0] == 200, "leaving"
        assert req(B, "POST", at + "members", {"user": us["id"], "add": True}, MO)[0] == 200
        assert [u["name"] for u in req(B, "GET", "/api/account/groups", headers=MO)[2]["groups"][0]["members"]] == ["Mo", "Bea", "Us"]
        req(B, "POST", at + "link", {"on": False}, MO)
        assert req(B, "POST", "/api/account/join", {"group": code, "name": "Late"})[0] == 400
        # sharing with it: everything, or one upload; seen in the sharing of a member, and an upload's Shown to
        for h in (MO, US):
            req(B, "POST", "/api/account/terms", {"version": accounts.TERMS_VERSION}, h)
        pid = req(B, "POST", "/api/projects", {"name": "Us's rock"}, US)[2]["id"]
        assert req(B, "GET", f"/api/projects/{pid}", headers=MO)[0] in (403, 404), "not Mo's to see yet"
        st, _, got = req(B, "POST", f"/api/projects/{pid}/grants", {"group": g["id"], "grant": True}, US)
        assert st == 200 and got["group_grants"] == [{"id": g["id"], "name": "Crew"}] and got["group_shares"] == [{"id": g["id"], "name": "Crew", "shared": False}], got
        assert req(B, "GET", f"/api/projects/{pid}", headers=MO)[0] == 200, "shown to the group: Mo sees it"
        assert req(B, "POST", f"/api/projects/{pid}/grants", {"group": "0" * 12, "grant": True}, US)[0] == 400
        req(B, "POST", f"/api/projects/{pid}/grants", {"group": g["id"], "grant": False}, US)
        assert req(B, "GET", f"/api/projects/{pid}", headers=MO)[0] in (403, 404)
        assert req(B, "POST", "/api/account/shares", {"group": g["id"], "share": True}, US)[2]["group_shares"] == [{"id": g["id"], "name": "Crew"}]
        assert req(B, "GET", f"/api/projects/{pid}", headers=MO)[0] == 200 and "Us" in [u["name"] for u in req(B, "GET", "/api/account/sharing", headers=MO)[2]["shared_with_me"]]
        assert req(B, "GET", "/api/account/groups", headers=US)[2]["groups"][0]["shared"] is True
        assert req(B, "GET", f"/api/projects/{pid}", headers=US)[2]["group_shares"][0]["shared"] is True
        req(B, "POST", at + "members", {"user": us["id"], "add": False}, US)
        assert req(B, "GET", f"/api/projects/{pid}", headers=MO)[0] in (403, 404), "Us left: no longer shared"
        # a gym's moderator approves what's added to it, by the gym's name on the admin page
        import gyms as gyms_mod     # noqa: E402
        gyms_mod.assign(tmp / "data" / "gyms", pid, 37.0, -122.0, name="Crag Gym")
        gid = gyms_mod.of_project(tmp / "data" / "gyms", pid)["id"]
        assert pid not in [x["id"] for x in req(B, "GET", "/api/submissions", headers=MO)[2]["added"]]
        assert req(A, "POST", "/api/admin/actions/user-change", {"id": mo["id"], "mod_gyms": ["No Such Gym"]})[0] == 400
        st, _, ppl = req(A, "POST", "/api/admin/actions/user-change", {"id": mo["id"], "mod_gyms": ["crag gym"]})
        assert st == 200 and [u for u in ppl["users"]["list"] if u["name"] == "Mo"][0]["mod_gyms"] == [gid] and ppl["users"]["gym_names"][gid] == "Crag Gym", ppl
        assert pid in [x["id"] for x in req(B, "GET", "/api/submissions", headers=MO)[2]["added"]]
        assert req(B, "POST", f"/api/submissions/{pid}/approve", {}, MO)[0] == 200
        # it sees all of its gym, kept from others, and has an editor's say of its holds; it moves captures only to its other gyms
        gyms_mod.set_seen(tmp / "data" / "gyms", gid, "editors")
        other = gyms_mod.assign(tmp / "data" / "gyms", req(B, "POST", "/api/projects", {"name": "Us's other"}, US)[2]["id"], 10.0, 10.0, name="Elsewhere")["id"]
        BEA = {"Authorization": f"Bearer {made[1]['token']}"}
        gyms_mod.set_seen(tmp / "data" / "gyms", other, "editors")
        st, _, view = req(B, "GET", f"/api/gyms/{gid}", headers=MO)
        assert st == 200 and view["moderate"] is True and view["editor"] is True and "others" not in view, view
        assert req(B, "GET", f"/api/gyms/{gid}", headers=BEA)[0] == 404 and req(B, "GET", f"/api/gyms/{other}", headers=MO)[0] == 404
        assert [g["id"] for g in req(B, "GET", "/api/gyms", headers=MO)[2]["gyms"]] == [gid] and req(B, "GET", "/api/gyms", headers=BEA)[2]["gyms"] == []
        import json     # noqa: E402
        for g_ in (gid, other):
            (tmp / "data" / "gyms" / g_).mkdir(parents=True, exist_ok=True)
            (tmp / "data" / "gyms" / g_ / "library.json").write_text(json.dumps({"v": 4, "holds": [{"id": "abcdef12", "instances": []}]}))
        hold = lambda g_, body, h=MO: req(B, "POST", f"/api/gyms/{g_}/holds", {"ids": ["abcdef12"], **body}, h)[0]      # noqa: E731
        assert hold(gid, {"state": "hidden"}) == 200 and hold(gid, {"state": "shown"}) == 200
        assert hold(gid, {"state": "deleted"}) == 200 and hold(gid, {"state": "shown", "type": "jug"}) == 200
        assert hold(other, {"state": "hidden"}) == 401 and hold(gid, {"state": "hidden"}, BEA) == 401 and hold(gid, {"state": "deleted"}, AUTH) == 200
        move = lambda to: req(B, "POST", f"/api/gyms/{gid}/move", {"project": pid, "to": to}, MO)[0]     # noqa: E731
        assert move(other) == 403 and move("new") == 403 and req(B, "POST", f"/api/gyms/{gid}/again", {}, MO)[0] == 401
        req(A, "POST", "/api/admin/actions/user-change", {"id": mo["id"], "mod_gyms": [gid, other]})
        assert [o["id"] for o in req(B, "GET", f"/api/gyms/{gid}", headers=MO)[2]["others"]] == [other]
        assert move(other) == 200 and gyms_mod.of_project(tmp / "data" / "gyms", pid)["id"] == other, "to another gym it moderates"
        assert req(B, "POST", "/api/account/groups/" + g["id"] + "/delete", {}, MO)[0] == 200 and req(B, "GET", "/api/account/groups", headers=US)[2]["groups"] == []
    finally:
        out = srv.stop()
    assert "account made: Al (user) from" in out and "in group Crew" in out and "invite made by Mo (user)" in out
print("the server's groups OK")

# --- what an account adds: its own, within its quota, meshed last until approved, deleted only by marking -----------------
import io  # noqa: E402
import json  # noqa: E402
import sqlite3  # noqa: E402
import time  # noqa: E402
import zipfile  # noqa: E402
import urllib.request  # noqa: E402
from test_public import PNG  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    srv = Server(tmp, EDIT_TOKEN="an-editing-token", READ_ONLY="auto", CONTRIBUTION_PUMP_SECONDS="1", CAMPAIGN_MIN_FREE_GB="0")
    try:
        B, A = srv.url, f"http://127.0.0.1:{srv.admin_port}"
        admin = lambda name, body: req(A, "POST", f"/api/admin/actions/{name}", body)[2]       # noqa: E731

        def join(name: str) -> tuple[dict, dict]:
            made = req(B, "POST", "/api/account/join", {"invite": admin("user-invite", {})["invite"]["code"], "name": name})[2]
            h = {"Authorization": f"Bearer {made['token']}"}
            req(B, "POST", "/api/account/terms", {"version": accounts.TERMS_VERSION}, h)
            return made["user"], h
        ana, ANA = join("Ana")
        bo, BO = join("Bo")
        st, _, proj = req(B, "POST", "/api/projects", {"name": "Ana's rock"}, ANA)
        pid = proj["id"]
        photo = lambda i: ("files", f"p{i}.png", PNG + bytes([i]) * 2000)       # noqa: E731
        st, _, up = req(B, "POST", f"/api/projects/{pid}/photos", headers=ANA, files=[photo(i) for i in range(3)])
        assert st == 200 and len(up["saved"]) == 3, up
        mine = req(B, "GET", "/api/account/projects", headers=ANA)[2]
        assert [x["id"] for x in mine["projects"]] == [pid] and mine["projects"][0]["approved"] == 0 and 6000 < mine["used"] < 9000 and mine["quota"] == 4000 * 2**20, mine
        # it's Ana's: not Bo's to add to, mesh or delete; seen in the list by Ana and the owner, not by Bo or a visitor
        assert req(B, "POST", f"/api/projects/{pid}/photos", headers=BO, files=[photo(9)])[0] == 403
        assert req(B, "POST", f"/api/projects/{pid}/reconstruct", {}, BO)[0] == 403 and req(B, "DELETE", f"/api/projects/{pid}", headers=BO)[0] == 403
        listed = lambda h=None: [x["id"] for x in req(B, "GET", "/api/projects", headers=h)[2]]     # noqa: E731
        assert listed(ANA) == [pid] == listed(AUTH) and listed(BO) == [] == listed()
        geo = req(B, "POST", "/api/account/join", {"invite": admin("user-invite", {"role": "george"})["invite"]["code"], "name": "George"})[2]
        GEO = {"Authorization": f"Bearer {geo['token']}"}
        assert req(B, "GET", "/api/account", headers=GEO)[2]["user"]["role"] == "george" and req(B, "GET", "/api/submissions", headers=GEO)[0] == 401
        assert req(B, "GET", "/api/submissions", headers=ANA)[0] == 401 and [x["id"] for x in req(B, "GET", "/api/submissions", headers=AUTH)[2]["added"]] == [pid]
        # its quota: lowered by the owner, the next upload is refused; approved, it no longer counts
        admin("user-change", {"id": ana["id"], "quota_mb": 0.008})
        st, _, r = req(B, "POST", f"/api/projects/{pid}/photos", headers=ANA, files=[photo(4)])
        assert st == 413 and "MB you have left" in r["error"], r
        assert req(B, "POST", "/api/projects", {"name": "Another"}, ANA)[0] == 201, "under the limit still: a new one may start"
        # asked for a mesh: held, as nothing has approved it; the owner's phone would be told
        st, _, r = req(B, "POST", f"/api/projects/{pid}/reconstruct", {}, ANA)
        assert st == 202 and r["held"] and req(B, "POST", f"/api/projects/{pid}/reconstruct", {}, ANA)[0] == 409, r
        # how it stands, for the phone apps: Ana's and the owner's to see, not Bo's; ids that aren't anything are gone
        status = lambda h: req(B, "GET", f"/api/capture/status?ids={pid},abc123,x'y", headers=h)[2]      # noqa: E731
        seen = status(ANA)
        assert seen[pid]["status"] in ("held", "queued", "running", "failed") and not seen[pid]["approved"] and seen[pid]["mesh"] is None, seen
        assert seen["abc123"] == {"status": "gone"} and "x'y" not in seen and status(AUTH)[pid]["status"] == seen[pid]["status"], seen
        assert status(BO)[pid] == {"status": "gone"} == status(None)[pid]
        # how the capture went on the phone, and a crash's report: kept with it, and in its export
        log = b'{"t":0.0,"e":"start"}\n{"t":1.5,"e":"phase","to":"LEVEL"}\n'
        assert req(B, "POST", f"/api/projects/{pid}/capture/log", log, ANA)[2] == {"kept": "capture-log.jsonl", "lines": 2}
        assert req(B, "POST", f"/api/projects/{pid}/capture/crash", b"java.lang.IllegalStateException: boom\n at x", ANA)[2]["kept"].startswith("crashes/crash-")
        assert req(B, "POST", f"/api/projects/{pid}/capture/log", b"", ANA)[0] == 400 and req(B, "POST", f"/api/projects/{pid}/capture/log", log, BO)[0] == 403
        assert (tmp / "data" / "projects" / pid / "capture-log.jsonl").read_bytes() == log
        # frames of the scenery round the rock: kept apart from its photos, counted against its quota, and noted once all are sent
        admin("user-change", {"id": ana["id"], "quota_mb": 1})
        st, _, sc = req(B, "POST", f"/api/projects/{pid}/scenery", headers=ANA, files=[("files", "scn_x_001.jpg", b"\xff\xd8" + b"s" * 3000),
                                                                                       ("files", "../evil.jpg", b"x"), ("files", "note.txt", b"x")])
        assert st == 200 and sc["saved"] == ["scn_x_001.jpg", "evil.jpg"], sc
        assert (tmp / "data" / "projects" / pid / "scenery" / "scn_x_001.jpg").is_file() and not (tmp / "data" / "projects" / pid / "photos" / "scn_x_001.jpg").exists()
        assert req(B, "POST", f"/api/projects/{pid}/scenery", headers=BO, files=[("files", "x.jpg", b"x")])[0] == 403
        assert req(B, "POST", f"/api/projects/{pid}/scenery/done", {}, ANA)[2] == {"frames": 2, "queued": False}, "no mesh yet: fitted once it's made"
        # its mesh's splat and panorama: hidden for everyone by Ana or an editor, not by Bo, nor once its photos were put in
        # with another mesh's
        db = sqlite3.connect(tmp / "data" / "bouldermesh.sqlite")
        own, joined, pooled = "ab" * 6, "ac" * 6, "ad" * 6
        for m, more in ((own, {}), (joined, {"adds_to": own}), (pooled, {"boulder": "x"})):
            (tmp / "data" / "meshes" / m).mkdir(parents=True)
            row = {"id": m, "name": m, "filename": "mesh.glb", "source": f"project:{pid}", "created": time.time(), **more}
            db.execute(f"INSERT INTO meshes({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))
        db.commit()
        hide = lambda m, h, body={"splat": True}: req(B, "POST", f"/api/meshes/{m}/scene", body, h)     # noqa: E731
        st, _, r = hide(own, ANA)
        assert st == 200 and r == {"scene_hidden": {"splat": True, "panorama": False}}, (st, r)
        assert hide(own, ANA, {"panorama": True})[2] == {"scene_hidden": {"splat": True, "panorama": True}}
        assert hide(own, BO)[0] in (403, 404) and hide(own, None)[0] == 401
        assert hide(joined, ANA)[0] == 403 and hide(pooled, ANA)[0] == 403 and hide(joined, AUTH)[0] == 200
        assert hide(own, ANA, {"rock": True})[0] == 400 and hide(own, ANA, {"splat": 1})[0] == 400 and hide(own, ANA, {})[0] == 400
        # its stray pieces, facing, climbs' lines and climbs: edited by Ana as an editor may, on hers alone (Dec 3, 2026)
        edits = (("PATCH", "heading", {"deg": 90}), ("POST", "cleanup", {}), ("POST", "cleanup/undo", {}), ("PATCH", "cleanup", {"removed": []}),
                 ("DELETE", "cleanup", None), ("POST", f"lines/{'c' * 12}", {"hidden": True}), ("DELETE", f"lines/{'c' * 12}", None),
                 # and which climbs it's of (Dec 3, 2026: a Mountain Project route's link, read and added if it's not here)
                 ("POST", "links", {"climb_id": "c" * 12}), ("DELETE", f"links/{'c' * 12}", None))
        for method, what, body in edits:
            assert req(B, method, f"/api/meshes/{own}/{what}", body, ANA)[0] not in (401, 403), (method, what)
            for other in (joined, pooled):
                assert req(B, method, f"/api/meshes/{other}/{what}", body, ANA)[0] == 403, (method, what, other)
            assert req(B, method, f"/api/meshes/{own}/{what}", body, BO)[0] == 403 and req(B, method, f"/api/meshes/{own}/{what}", body, None)[0] == 401
        assert req(B, "PATCH", f"/api/meshes/{own}", {"name": "x"}, ANA)[0] in (401, 403), "not its name: that's an editor's still"
        assert req(B, "GET", f"/api/meshes/{own}/heading", headers=ANA)[0] == 200
        # comparing two of its own uploads' meshes: its, as an editor's; not another's
        for key in (own, joined):
            assert req(B, "GET", f"/api/compare/{key}", headers=ANA)[0] not in (401, 403), key
            assert req(B, "GET", f"/api/compare/{key}", headers=BO)[0] == 403 and req(B, "GET", f"/api/compare/{key}")[0] == 403
        (tmp / "data" / "meshes" / own / "scene.splat").write_bytes(b"x" * 32)
        st, _, e = req(B, "GET", f"/meshes/{own}/scene.splat", headers=AUTH)
        assert st == 403 and "hidden for this mesh" in e["error"], (st, e)
        # each change is noted, by whom, and can be put back, as can the putting back; hiding what's hidden isn't one
        noted = lambda: [c for c in admin("changes", {})["changes"] if c["kind"] == "scene" and c["mesh_id"] == own]     # noqa: E731
        state = lambda: json.loads((tmp / "data" / "meshes" / own / "scene_hidden.json").read_text())     # noqa: E731

        def listed_as(want: dict) -> None:      # in the list too, once it's been made again in the background
            for _ in range(100):
                got = {m["id"]: m for m in req(B, "GET", "/api/meshes?current=1", headers=AUTH)[2]}[own]["scene_hidden"]
                if got == want:
                    return
                time.sleep(0.1)
            raise AssertionError((got, want))
        db.execute("DELETE FROM meshes WHERE id=?", (pooled,))      # of no boulder there is: the list can't be made with it
        db.commit()
        n = len(noted())
        assert n == 2 and all(c["who"] == "Ana" and c["revertable"] for c in noted()), noted()
        assert hide(own, ANA)[0] == 200 and len(noted()) == n
        last = max(noted(), key=lambda c: c["id"])
        assert last["what"] == "panorama hidden" and state() == {"splat": True, "panorama": True}, last
        assert admin("change-revert", {"id": last["id"]})["reverted"] == last["id"] and state() == {"splat": True, "panorama": False}
        listed_as({"splat": True, "panorama": False})
        again = max(noted(), key=lambda c: c["id"])
        assert again["id"] != last["id"] and "put back" in again["what"] and len(noted()) == n + 1, again
        admin("change-revert", {"id": again["id"]})
        assert state() == {"splat": True, "panorama": True}, "and that put back in turn"
        first = min(noted(), key=lambda c: c["id"])
        admin("change-revert", {"id": first["id"]})
        assert state() == {"splat": False, "panorama": False}, "as before the first: both shown"
        listed_as({"splat": False, "panorama": False})
        st, _, e = req(A, "POST", "/api/admin/actions/change-revert", {"id": first["id"]})
        assert st == 400 and "nothing to put back" in e["error"], e
        assert hide(own, ANA, {"splat": True, "panorama": True})[0] == 200
        (tmp / "data" / "projects" / pid / "merged.json").write_text("{}")
        assert hide(own, ANA)[0] == 403 and hide(own, AUTH, {"splat": False})[2]["scene_hidden"]["splat"] is False
        (tmp / "data" / "projects" / pid / "merged.json").unlink()
        st, _, listing = req(B, "GET", "/api/meshes?current=1", headers=ANA)
        assert st == 200, listing
        rows = {m["id"]: m for m in listing}
        assert rows[own]["scene_may"] and rows[own]["scene_hidden"] == {"splat": False, "panorama": True} and not rows[joined].get("scene_may"), rows
        db.execute("DELETE FROM meshes WHERE id IN (?, ?, ?)", (own, joined, pooled))
        db.commit()
        db.close()
        # the export: its own files, as a zip
        with urllib.request.urlopen(urllib.request.Request(B + f"/api/account/projects/{pid}/export", headers=ANA)) as z:
            names = zipfile.ZipFile(io.BytesIO(z.read())).namelist()
        assert names[:6] == ["photos/p0.png", "photos/p1.png", "photos/p2.png", "scenery/DONE", "scenery/evil.jpg", "scenery/scn_x_001.jpg"], names
        assert names[6] == "capture-log.jsonl" and names[7].startswith("crashes/crash-"), names
        assert req(B, "GET", f"/api/account/projects/{pid}/export", headers=BO)[0] == 404
        # approved by the owner: counted against Ana no more, and Bo can't approve anything
        assert req(B, "POST", f"/api/submissions/{pid}/approve", {}, BO)[0] == 403
        st, _, done = req(B, "POST", f"/api/submissions/{pid}/approve", {}, AUTH)
        assert st == 200 and done["approved"] == 1 and done["approved_by"] == "the owner", done
        assert req(B, "GET", "/api/account/projects", headers=ANA)[2]["used"] == 0
        assert pid in listed(ANA) and pid in listed(AUTH) and pid not in listed() and pid not in listed(BO), "of no climbing area: editors' and Ana's"
        # deleting marks: gone from Ana's list and her quota, still the owner's to see, keep or remove
        other = req(B, "GET", "/api/account/projects", headers=ANA)[2]["projects"][0]["id"]
        assert other != pid and req(B, "DELETE", f"/api/projects/{other}", headers=ANA)[2] == {"deleted": other, "kept_for_now": True}
        assert [x["id"] for x in req(B, "GET", "/api/account/projects", headers=ANA)[2]["projects"]] == [pid]
        assert (tmp / "data" / "projects" / other).is_dir() and req(B, "POST", f"/api/projects/{other}/photos", headers=ANA, files=[photo(5)])[0] == 403
        state = admin("submission", {"id": other, "do": "keep"})
        kept = next(x for x in state["users"]["added"] if x["id"] == other)
        assert kept["deleted_at"] is None and kept["approved"] == 1 and state["users"]["list"][0]["used"] == 0
        admin("submission", {"id": other, "do": "remove"})
        assert not (tmp / "data" / "projects" / other).exists()

        # the People section: a sign-in link for an account (once), renaming it, and deleting one that added nothing
        bad = lambda name, body: req(A, "POST", f"/api/admin/actions/{name}", body)      # noqa: E731
        sg = admin("user-signin", {"id": bo["id"]})["signin"]
        took = req(B, "POST", "/api/account/pair/take", {"code": sg["code"], "label": "a phone"})
        assert took[0] == 201 and took[2]["user"]["name"] == "Bo", took
        assert req(B, "POST", "/api/account/pair/take", {"code": sg["code"]})[0] == 400, "once"
        admin("user-change", {"id": bo["id"], "disabled": True})
        assert bad("user-signin", {"id": bo["id"]})[0] == 400, "a closed account: reopened first"
        admin("user-change", {"id": bo["id"], "disabled": False, "name": "Bo Two"})
        assert next(x for x in admin("user-signin", {"id": bo["id"]})["users"]["list"] if x["id"] == bo["id"])["name"] == "Bo Two"
        st, _, e = bad("user-delete", {"id": ana["id"]})
        assert st == 400 and "project(s)" in e["error"], e        # Ana's projects keep her
        state = admin("user-delete", {"id": bo["id"]})
        assert bo["id"] not in [x["id"] for x in state["users"]["list"]]
        assert req(B, "GET", "/api/account", headers=BO)[2]["user"] is None, "its devices are signed out"
        again = req(B, "POST", "/api/account/join", {"invite": admin("user-invite", {})["invite"]["code"], "name": "Bo Two"})
        assert again[0] == 201, again        # its name free again

        # an editor: no quota, what it adds approved as it comes, and anyone's to change or delete
        ed, ED = join("Ed")
        admin("user-change", {"id": ed["id"], "role": "owner", "quota_mb": 0})
        st, _, theirs = req(B, "POST", "/api/projects", {"name": "Ed's rock"}, ED)
        assert st == 201 and req(B, "POST", f"/api/projects/{theirs['id']}/photos", headers=ED, files=[photo(i) for i in range(3)])[0] == 200
        mine = req(B, "GET", "/api/account/projects", headers=ED)[2]
        assert mine["quota"] is None and mine["projects"][0]["approved"] == 1, mine
        assert next(x for x in admin("user-signin", {"id": ed["id"]})["users"]["list"] if x["id"] == ed["id"])["quota"] is None
        assert req(B, "POST", f"/api/projects/{pid}/photos", headers=ED, files=[photo(7)])[0] == 200, "Ana's, which an editor may add to"
        assert req(B, "DELETE", f"/api/projects/{theirs['id']}", headers=ED)[2] == {"deleted": theirs["id"]}, "deleted, not only marked"

        # an uploader: a user whose uploads are approved as they come, and queued, not held
        up, UP = join("Uma")
        admin("user-change", {"id": up["id"], "role": "uploader"})
        st, _, made = req(B, "POST", "/api/projects", {"name": "Uma's rock"}, UP)
        req(B, "POST", f"/api/projects/{made['id']}/photos", headers=UP, files=[photo(i) for i in range(3)])
        row = next(x for x in req(B, "GET", "/api/submissions", headers=AUTH)[2]["added"] if x["id"] == made["id"])
        assert row["approved"] == 1 and row["approved_by"] == "pre-approved", row
        assert req(B, "POST", f"/api/projects/{made['id']}/reconstruct", {}, UP)[2] == {"queued": True}
        assert req(B, "POST", "/api/projects", {"name": "x"}, UP)[0] == 201 and bad("user-change", {"id": up["id"], "role": "boss"})[0] == 400
        # Mesh next for an account: an uploader's at once; a user's once it's approved
        st, _, state = req(A, "POST", "/api/admin/actions/user-change", {"id": up["id"], "mesh_next": True})
        assert st == 200 and next(x for x in state["users"]["list"] if x["id"] == up["id"])["mesh_next"] is True
        st, _, again = req(B, "POST", "/api/projects", {"name": "Uma's other"}, UP)
        req(B, "POST", f"/api/projects/{again['id']}/photos", headers=UP, files=[photo(i) for i in range(3)])
        st, _, r = req(B, "POST", f"/api/projects/{again['id']}/reconstruct", {}, UP)
        assert st == 202 and r["queued"] and "next" in r, r
        # meshed once: not also queued here, where another worker could take it up as well
        for _ in range(240):
            if req(B, "GET", f"/api/projects/{again['id']}", headers=AUTH)[2]["status"] not in ("queued", "running"):
                break
            time.sleep(0.5)
        made_from = [m for m in req(B, "GET", "/api/meshes", headers=AUTH)[2] if m["source"] == f"project:{again['id']}"]
        assert len(made_from) <= 1, made_from
        ana_next = req(B, "POST", "/api/projects", {"name": "Ana's next"}, ANA)[2]["id"]
        req(B, "POST", f"/api/projects/{ana_next}/photos", headers=ANA, files=[photo(i) for i in range(3)])
        admin("user-change", {"id": ana["id"], "mesh_next": True, "quota_mb": 100})
        assert req(B, "POST", f"/api/projects/{ana_next}/reconstruct", {}, ANA)[2]["held"], "not approved: held still"
        req(B, "POST", f"/api/submissions/{ana_next}/approve", {}, AUTH)
        assert "meshed next, as its account is set to be" in (tmp / "data" / "projects" / ana_next / "job.log").read_text()
        # its page of photos, for the owner's phone from the notification
        assert req(B, "GET", f"/added/{ana_next}")[0] == 404, "of no climbing area: by its signed link, or whoever may see it"
        st, _, page = req(B, "GET", f"/added/{ana_next}", headers=AUTH)
        page = page.decode()
        assert st == 200 and page.count(f'src="/photos/{ana_next}/') == 3 and "Added by Ana" in page, page
        assert req(B, "GET", "/added/0123456789ab")[0] == 404
    finally:
        out = srv.stop()
print("what accounts add OK")


# the apps carry the same terms, to show with no signal
kt = (ROOT / "app/shared/src/commonMain/kotlin/sh/boulderme/core/Terms.kt").read_text()
assert f"const val TERMS_VERSION = {accounts.TERMS_VERSION}\n" in kt and all(para.replace('"', '\\"') in kt for para in accounts.TERMS.split("\n\n")), "app/shared Terms.kt isn't the server's terms"
print("the apps' terms are the server's OK")
print("ALL ACCOUNTS TESTS PASSED")
