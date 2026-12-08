"""People with accounts on the site: who they are, what they may do, and how a browser or phone shows it's theirs.

An account is made from an invite (a link the admin page gives, good once, for a while): whoever opens it picks a name
and their browser is given a token, kept there and sent as "Authorization: Bearer <token>", as the site's own editing
token is. No passwords and no email. Another device (the phone app) gets a token of its own from a pairing code a
signed-in one asks for. Only hashes of tokens, invites and codes are kept.

Roles: "owner" (everything; whoever holds the site's EDIT_TOKEN is the owner too, with no account), "editor" (what the
owner may change on the main site but for a few things the owner alone does, OWNER_ONLY in server.py), "moderator" (may
approve what's added to the areas they're given, `areas`: campaign ids, or "*" for all, and to the gyms they're given,
`mod_gyms`: gym ids, or "*"), "user", "uploader": a user whose
uploads are approved as they come (pre-approved: queued to mesh in a user's turn, with nothing for the owner to decide),
and "george": a user whose phone apps draw only in the top half of the screen (for a phone whose screen's lower half is
broken). What a user's token may do is a short list of routes in server.py (ALLOWED there): anything not on it still
needs the owner.

Any account may also be set to have what it adds meshed next (`mesh_next`), as the admin page's "Mesh next" would do
for each: once it's approved, or at once for those approved as they come.

The terms are accepted once, before anything is sent (TERMS, TERMS_VERSION): an account that hasn't accepted the
current version is refused uploads, and the apps don't go past their first screen without it.

A profile is an account's name, its height and wingspan (anyone's to see, and used to size meshes from videos it climbs
in) and its icon. An account may share everything it adds with others it picks by name (`shares`): they see its uploads
kept from visitors, their photos and videos, and its beta set to show to it alone. It may also let others see one
project of its own (`grants`): that upload's mesh, photos and videos, and their beta.

Groups: an owner, editor or moderator may make one, and is its admin (as the site's owner is of every group): they add
and remove its members, and may give it a link (GROUP_LINK_DAYS, until a new one or none takes its place) that anyone
may use, more than once: it makes an account and puts it in the group, or puts an account already signed in there. A
group has GROUP_MOST members at most. Its members see who else is in it. A member may share everything it adds with a
group (`group_shares`), as with one account, or show one upload to it (a grant to "g:<group id>"): every member then
sees it, for as long as both are in the group.

Kept in its own database (data/accounts.sqlite), as machines' and volunteers' are.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
from pathlib import Path

import pacer

ROLES = ("owner", "editor", "moderator", "user", "uploader", "george")
EDITORS = ("owner", "editor")       # roles that may change what the editing token may (but for OWNER_ONLY, the owner's alone)
PRE_APPROVED = ("owner", "editor", "moderator", "uploader")     # roles whose uploads are approved as they come
RANK = {"owner": 0, "editor": 1, "moderator": 1, "user": 2, "uploader": 2, "george": 2}      # whose work goes first: the owner's, moderators', then users'
NAME_MAX = 40
GYMS_MOST = 12      # gyms an account may list as its own
BETA_VIS = ("named", "anon", "private")      # how a set of beta shows: to everyone under its owner's name, to everyone anonymously, to its owner and those it shares with (shares)
INVITE_DAYS = 14
GROUP_MOST = 100            # members of one group, its admin among them
GROUPS_MOST = 20            # groups one account may make
GROUP_LINK_DAYS = 30
GROUP_MAKERS = ("owner", "editor", "moderator")
INVITE_MAKERS = {"owner": ("user", "uploader"), "editor": ("user", "uploader"), "moderator": ("user",)}     # roles an account's invites may give, from its own page
INVITES_MOST = 20           # open invites one account but the owner may have made from its own page
PAIR_SECONDS = 600
HEIGHT_CM = (100, 230)      # an account's height and wingspan as it may give them, cm
SPAN_CM = (100, 250)
SEARCH_MOST = 10            # names found by one search
SHARES_MOST = 200           # accounts one may share everything with
GRANTS_MOST = 50            # accounts one upload may be shown to
TOKENS_MOST = 8             # devices an account may have signed in at once: the oldest goes when another joins
LICENCE = "CC-BY-4.0"
TERMS_VERSION = 1
TERMS = (
    "BoulderMesh is a community project: using it to capture or add to a rock means sharing what you add.\n\n"
    "Everything you capture with the app or upload to the site (photos, videos, the readings stored with them, and beta "
    "you choose to share), and whatever is made from it alone (meshes, textures, models of holds), is published under "
    "the Creative Commons Attribution 4.0 International licence (CC BY 4.0): the site and anyone else may copy, change "
    "and reuse it, for any purpose, as long as they credit you by the name you give.\n\n"
    "Only add what is yours to license this way. What you add is reviewed before it is shown, and may be declined or "
    "removed. Meshes that also draw on other people's photos stay under those photos' own terms."
)


class Refused(Exception):
    """An invite, a code or a change that isn't taken: the message is for whoever asked."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def clean_name(raw) -> str:
    name = " ".join(str(raw or "").split())[:NAME_MAX]
    if len(name) < 2:
        raise Refused("a name of at least two characters is needed: it's what your photos are credited to")
    return name


class Accounts:
    """The accounts database. Safe to use from several threads."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = pacer.Lock()     # never waits for visitors while held: they may be waiting for it
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._con() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT UNIQUE, role TEXT, areas TEXT, created REAL,
                    invited_by TEXT, quota_mb REAL, terms INTEGER, terms_at REAL, disabled INTEGER DEFAULT 0, last_seen REAL);
                CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY, user_id TEXT, label TEXT, created REAL, last_seen REAL);
                CREATE TABLE IF NOT EXISTS invites(hash TEXT PRIMARY KEY, role TEXT, areas TEXT, note TEXT, created REAL,
                    expires REAL, used_by TEXT, used_at REAL);
                CREATE TABLE IF NOT EXISTS pairings(hash TEXT PRIMARY KEY, user_id TEXT, expires REAL);
                -- owner shares everything it adds with with_id
                CREATE TABLE IF NOT EXISTS shares(owner TEXT, with_id TEXT, created REAL, PRIMARY KEY(owner, with_id));
                -- user_id may see one project (an upload) of another's, as its account (or an editor, by) said
                CREATE TABLE IF NOT EXISTS grants(project TEXT, user_id TEXT, by TEXT, created REAL, PRIMARY KEY(project, user_id));
                -- link: a code anyone may join with, until link_expires (kept as it is, to be shown to its admin again);
                -- full_told: the site's owner was told it filled, since it last had room
                CREATE TABLE IF NOT EXISTS groups(id TEXT PRIMARY KEY, name TEXT, admin TEXT, created REAL, link TEXT UNIQUE,
                    link_expires REAL, full_told INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS group_members(group_id TEXT, user_id TEXT, added_by TEXT, created REAL,
                    PRIMARY KEY(group_id, user_id));
                -- owner shares everything it adds with the group's members (while it's one of them)
                CREATE TABLE IF NOT EXISTS group_shares(owner TEXT, group_id TEXT, created REAL, PRIMARY KEY(owner, group_id));
                -- who's (an account's id, or "owner": the editing token's) settings in the page, as last changed on any of
                -- its devices: a new sign-in's defaults (prefs())
                CREATE TABLE IF NOT EXISTS prefs(who TEXT PRIMARY KEY, data TEXT, updated REAL);
            """)
            have = {r[1] for r in con.execute("PRAGMA table_info(users)")}
            if "mesh_next" not in have:
                con.execute("ALTER TABLE users ADD COLUMN mesh_next INTEGER DEFAULT 0")
            if "uploads_anon" not in have:     # its uploads shown to others as anonymous (1; and while null) or under its name (0)
                con.execute("ALTER TABLE users ADD COLUMN uploads_anon INTEGER")
            if "beta_anon" not in have:     # its beta shown to others as anonymous (1) or under its name (0); null: not asked yet
                con.execute("ALTER TABLE users ADD COLUMN beta_anon INTEGER")
            if "beta_vis" not in have:     # how its new sets of beta show (BETA_VIS); null: as beta_anon says, and not yet told it may change that
                con.execute("ALTER TABLE users ADD COLUMN beta_vis TEXT")
            if "gyms" not in have:     # the gyms it climbs at (ids, as JSON), offered first where a gym is to be picked
                con.execute("ALTER TABLE users ADD COLUMN gyms TEXT")
            if "mod_gyms" not in have:     # the gyms a moderator may approve what's added to (ids, as JSON; "*": all)
                con.execute("ALTER TABLE users ADD COLUMN mod_gyms TEXT")
            for col in ("height_cm", "wingspan_cm", "icon"):     # its profile: cm, and when its icon was last set (null: none)
                if col not in have:
                    con.execute(f"ALTER TABLE users ADD COLUMN {col} REAL")
            if "made_by" not in {r[1] for r in con.execute("PRAGMA table_info(invites)")}:   # the account that made it (null: the admin page)
                con.execute("ALTER TABLE invites ADD COLUMN made_by TEXT")
        self._seen: dict[str, tuple[frozenset, frozenset]] = {}     # sees()'s, by account, until shares or grants change

    def _con(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        return con

    def _q(self, sql: str, *args, one=False):
        with self.lock, self._con() as con:
            rows = [dict(r) for r in con.execute(sql, args).fetchall()]
        return (rows[0] if rows else None) if one else rows

    def prefs(self, who: str) -> dict | None:
        """The page's settings last kept for who (an account's id, or "owner"): {prefs: {key: value}, updated}, or None."""
        row = self._q("SELECT data, updated FROM prefs WHERE who=?", who, one=True)
        return {"prefs": json.loads(row["data"]), "updated": row["updated"]} if row else None

    def set_prefs(self, who: str, prefs) -> dict:
        """Keep the page's settings for who, as clean_prefs() leaves them. Raises Refused if they aren't settings."""
        prefs = clean_prefs(prefs)
        now = time.time()
        self._q("INSERT INTO prefs(who, data, updated) VALUES(?,?,?) ON CONFLICT(who) DO UPDATE SET data=excluded.data, updated=excluded.updated",
                who, json.dumps(prefs, sort_keys=True), now)
        return {"prefs": prefs, "updated": now}

    @staticmethod
    def _user(row: dict | None) -> dict | None:
        if row is None:
            return None
        return {**row, "areas": json.loads(row["areas"]) if row.get("areas") else [], "disabled": bool(row["disabled"]),
                "mesh_next": bool(row.get("mesh_next")), "accepted": row.get("terms") == TERMS_VERSION,
                "beta_anon": None if row.get("beta_anon") is None else bool(row["beta_anon"]),
                "beta_vis": row.get("beta_vis") or ("anon" if row.get("beta_anon") else "named"), "beta_told": row.get("beta_vis") is not None,
                "uploads_anon": None if row.get("uploads_anon") is None else bool(row["uploads_anon"]),
                "gyms": json.loads(row["gyms"]) if row.get("gyms") else [],
                "mod_gyms": json.loads(row["mod_gyms"]) if row.get("mod_gyms") else []}

    # ---- invites -------------------------------------------------------------------------------------------------------
    def invite(self, role: str = "user", areas: list | None = None, note: str | None = None, days: float = INVITE_DAYS,
               now: float | None = None, maker: dict | None = None) -> dict:
        """A new invite: {code, expires, role}. The code is shown once and not kept.

        Args:
            maker: the account making it from its own page (None: the admin page, which may give any role). It gives
                only the roles INVITE_MAKERS lets that account's role give, and areas none. An account but the owner's
                may have INVITES_MOST open at once; the invite that reaches that has {full: True}, for the site's owner
                to be told.

        Raises:
            Refused: a role it may not give, or the maker has INVITES_MOST open already.
        """
        if role not in ROLES:
            raise Refused("an invite's role is one of " + ", ".join(ROLES))
        if maker is not None:
            may = INVITE_MAKERS.get(maker.get("role"), ())
            if not may or maker.get("id") is None:
                raise Refused("invites are made by the site's owner, editors and moderators")
            if role not in may:
                raise Refused("your invites make " + " or ".join(f"{r} accounts" for r in may))
            areas = None
        now = time.time() if now is None else now
        code = secrets.token_urlsafe(16)
        full = False
        with self.lock, self._con() as con:
            if maker is not None and maker["role"] != "owner":
                open_ = con.execute("SELECT COUNT(*) FROM invites WHERE made_by=? AND used_by IS NULL AND expires > ?",
                                    (maker["id"], now)).fetchone()[0]
                if open_ >= INVITES_MOST:
                    raise Refused(f"you have {INVITES_MOST} invites not yet used, the most one account may: take back one "
                                  "that won't be, or wait for some to be used or run out")
                full = open_ + 1 >= INVITES_MOST
            con.execute("INSERT INTO invites(hash, role, areas, note, created, expires, made_by) VALUES(?,?,?,?,?,?,?)",
                        (_hash(code), role, json.dumps(sorted({str(a) for a in areas or []})), (note or "")[:80] or None,
                         now, now + days * 86400, maker["id"] if maker else None))
        return {"code": code, "expires": now + days * 86400, "role": role, **({"full": True} if full else {})}

    def invites(self, now: float | None = None, made_by: str | None = None) -> list[dict]:
        """Invites not yet used or run out (only those made_by an account made, if given), newest first, without their
        codes: {id, role, areas, note, created, expires, made_by}."""
        now = time.time() if now is None else now
        return self._q("SELECT substr(hash, 1, 8) AS id, role, areas, note, created, expires, made_by FROM invites "
                       "WHERE used_by IS NULL AND expires > ?" + (" AND made_by=?" if made_by else "") + " ORDER BY created DESC",
                       now, *([made_by] if made_by else []))

    def rescind(self, invite_id: str, made_by: str | None = None) -> bool:
        """Take back an invite not yet used, by its id (invites()'s: the start of its code's hash): its link no longer
        makes an account. Only one made_by that account, if given. Whether there was one to take back."""
        if not (isinstance(invite_id, str) and len(invite_id) == 8 and all(c in "0123456789abcdef" for c in invite_id)):
            return False
        with self.lock, self._con() as con:
            return con.execute("DELETE FROM invites WHERE substr(hash, 1, 8)=? AND used_by IS NULL"
                               + (" AND made_by=?" if made_by else ""), (invite_id, *([made_by] if made_by else []))).rowcount > 0

    def join(self, code, name, label: str | None = None, now: float | None = None, group_link=None) -> dict:
        """Make an account from an invite, or from a group's link (group_link, instead of code). Returns {token, user},
        and with a group's link {group: group_of()'s, full: whether this filled it}.

        Raises:
            Refused: the invite isn't one, was used or has run out (or the group's link, or its group is full); or the
                name is too short or taken.
        """
        now = time.time() if now is None else now
        name = clean_name(name)
        token, uid = secrets.token_urlsafe(32), secrets.token_hex(6)
        group = full = None
        with self.lock, self._con() as con:
            if group_link is not None:
                group = self._linked(con, group_link, now)
                inv = {"role": "user", "areas": None, "hash": "group:" + group["id"]}
            else:
                inv = con.execute("SELECT * FROM invites WHERE hash=?", (_hash(str(code or "")),)).fetchone()
                if inv is None or inv["used_by"] or inv["expires"] <= now:
                    raise Refused("that invite isn't good: it was used already, has run out, or was mistyped")
            if con.execute("SELECT 1 FROM users WHERE lower(name)=lower(?)", (name,)).fetchone():
                raise Refused("that name is taken. If it's yours, you have an account already, and this invite isn't needed: "
                              "sign in instead, with a code from a device where you're signed in (your name at the top of "
                              "the site, then Sign in another device). Otherwise, pick another name")
            con.execute("INSERT INTO users(id, name, role, areas, created, invited_by, last_seen) VALUES(?,?,?,?,?,?,?)",
                        (uid, name, inv["role"], inv["areas"], now, inv["hash"] if group is not None else inv["made_by"] or inv["hash"][:8], now))
            if group is None:
                con.execute("UPDATE invites SET used_by=?, used_at=? WHERE hash=?", (uid, now, inv["hash"]))
            else:
                full = self._add(con, group["id"], uid, None, now)
            con.execute("INSERT INTO tokens(hash, user_id, label, created, last_seen) VALUES(?,?,?,?,?)", (_hash(token), uid, (label or "")[:60] or None, now, now))
        made = {"token": token, "user": self.get(uid)}
        self._seen.clear()
        return made if group is None else {**made, "group": self.group(group["id"]), "full": full}

    # ---- who a request is from -----------------------------------------------------------------------------------------
    def get(self, uid: str) -> dict | None:
        return self._user(self._q("SELECT * FROM users WHERE id=?", uid, one=True))

    def user_for(self, token: str | None, now: float | None = None) -> dict | None:
        """The account a token is for, if it's one and the account isn't disabled."""
        if not token:
            return None
        now = time.time() if now is None else now
        h = _hash(token)
        row = self._q("SELECT u.*, t.last_seen AS token_seen FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.hash=?", h, one=True)
        if row is None or row["disabled"]:
            return None
        if now - (row.pop("token_seen") or 0) > 60:
            self._q("UPDATE tokens SET last_seen=? WHERE hash=?", now, h)
            self._q("UPDATE users SET last_seen=? WHERE id=?", now, row["id"])
        return self._user(row)

    def users(self) -> list[dict]:
        rows = self._q("SELECT u.*, (SELECT COUNT(*) FROM tokens t WHERE t.user_id = u.id) AS devices FROM users u ORDER BY u.created")
        return [self._user(r) for r in rows]

    # ---- changing one --------------------------------------------------------------------------------------------------
    def change(self, uid: str, changes: dict) -> dict:
        """Change an account's role, areas, mod_gyms (gym ids, or "*"), quota_mb (None: the site's default), disabled, mesh_next, name, gyms (ids,
        in its own order, GYMS_MOST at most) or beta_vis (one of BETA_VIS: how its new sets of beta show): those given."""
        user = self.get(uid)
        if user is None:
            raise Refused("there's no such account")
        if "role" in changes:
            if changes["role"] not in ROLES:
                raise Refused("a role is one of " + ", ".join(ROLES))
            self._q("UPDATE users SET role=? WHERE id=?", changes["role"], uid)
        if "areas" in changes:
            self._q("UPDATE users SET areas=? WHERE id=?", json.dumps(sorted({str(a) for a in changes["areas"] or []})), uid)
        if "mod_gyms" in changes:
            self._q("UPDATE users SET mod_gyms=? WHERE id=?", json.dumps(sorted({str(g) for g in changes["mod_gyms"] or []})), uid)
        if "quota_mb" in changes:
            quota = changes["quota_mb"]
            if quota is not None and (isinstance(quota, bool) or not isinstance(quota, (int, float)) or quota < 0):
                raise Refused("a quota is megabytes, or nothing for the site's own")
            self._q("UPDATE users SET quota_mb=? WHERE id=?", quota, uid)
        if "mesh_next" in changes:
            self._q("UPDATE users SET mesh_next=? WHERE id=?", int(bool(changes["mesh_next"])), uid)
        if "uploads_anon" in changes:
            self._q("UPDATE users SET uploads_anon=? WHERE id=?", int(bool(changes["uploads_anon"])), uid)
        if "beta_anon" in changes:
            self._q("UPDATE users SET beta_anon=? WHERE id=?", int(bool(changes["beta_anon"])), uid)
        if "beta_vis" in changes:
            if changes["beta_vis"] not in BETA_VIS:
                raise Refused("beta shows as one of " + ", ".join(BETA_VIS))
            self._q("UPDATE users SET beta_vis=?, beta_anon=? WHERE id=?", changes["beta_vis"], int(changes["beta_vis"] == "anon"), uid)
        if "gyms" in changes:
            gyms = list(dict.fromkeys(str(g) for g in changes["gyms"] or []))
            if len(gyms) > GYMS_MOST:
                raise Refused(f"{GYMS_MOST} gyms at most")
            self._q("UPDATE users SET gyms=? WHERE id=?", json.dumps(gyms), uid)
        if "disabled" in changes:
            self._q("UPDATE users SET disabled=? WHERE id=?", int(bool(changes["disabled"])), uid)
            if changes["disabled"]:
                self.sign_out(uid)
        for key, (low, high) in (("height_cm", HEIGHT_CM), ("wingspan_cm", SPAN_CM)):
            if key in changes:
                cm = changes[key]
                if cm is not None and (isinstance(cm, bool) or not isinstance(cm, (int, float)) or not low <= cm <= high):
                    raise Refused(f"{'height' if key == 'height_cm' else 'wingspan'} is in cm, from {low} to {high}, or nothing")
                self._q(f"UPDATE users SET {key}=? WHERE id=?", None if cm is None else round(float(cm), 1), uid)
        if "icon" in changes:
            self._q("UPDATE users SET icon=? WHERE id=?", changes["icon"], uid)
        if "name" in changes:
            name = clean_name(changes["name"])
            if self._q("SELECT 1 FROM users WHERE lower(name)=lower(?) AND id<>?", name, uid):
                raise Refused("that name is taken: pick another")
            self._q("UPDATE users SET name=? WHERE id=?", name, uid)
        return self.get(uid)

    def delete(self, uid: str) -> dict:
        """Remove an account for good, its devices' tokens and sign-in codes with it, freeing its name. Whether it added
        anything is for the caller to have checked (the server's admin_user_delete()). Returns it as it was."""
        user = self.get(uid)
        if user is None:
            raise Refused("there's no such account")
        with self.lock, self._con() as con:
            for table in ("tokens", "pairings", "grants", "group_members"):
                con.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
            con.execute("DELETE FROM group_shares WHERE owner=?", (uid,))
            for (gid,) in con.execute("SELECT id FROM groups WHERE admin=?", (uid,)).fetchall():
                for sql in ("DELETE FROM group_members WHERE group_id=?", "DELETE FROM group_shares WHERE group_id=?",
                            "DELETE FROM grants WHERE user_id='g:' || ?", "DELETE FROM groups WHERE id=?"):
                    con.execute(sql, (gid,))
            con.execute("DELETE FROM shares WHERE owner=? OR with_id=?", (uid, uid))
            con.execute("DELETE FROM users WHERE id=?", (uid,))
            self._seen.clear()
        return user

    def accept(self, uid: str, version, now: float | None = None) -> dict:
        """The account accepts the terms as they stand. Raises Refused for any other version: they've changed since it read them."""
        if version != TERMS_VERSION:
            raise Refused("the terms have changed: read them again")
        self._q("UPDATE users SET terms=?, terms_at=? WHERE id=?", TERMS_VERSION, time.time() if now is None else now, uid)
        return self.get(uid)

    def sign_out(self, uid: str, token: str | None = None) -> int:
        """Forget an account's tokens: the one given, or all of them. Returns how many."""
        before = len(self._q("SELECT 1 FROM tokens WHERE user_id=?", uid))
        if token:
            self._q("DELETE FROM tokens WHERE user_id=? AND hash=?", uid, _hash(token))
        else:
            self._q("DELETE FROM tokens WHERE user_id=?", uid)
        return before - len(self._q("SELECT 1 FROM tokens WHERE user_id=?", uid))

    # ---- another device ------------------------------------------------------------------------------------------------
    def pair_code(self, uid: str, now: float | None = None) -> dict:
        """A code a signed-in device asks for, for another to sign in with: good once, for PAIR_SECONDS."""
        now = time.time() if now is None else now
        code = secrets.token_urlsafe(9)
        self._q("DELETE FROM pairings WHERE user_id=? OR expires<=?", uid, now)
        self._q("INSERT INTO pairings(hash, user_id, expires) VALUES(?,?,?)", _hash(code), uid, now + PAIR_SECONDS)
        return {"code": code, "expires": now + PAIR_SECONDS}

    def take_pair(self, code, label: str | None = None, now: float | None = None) -> dict:
        """Sign a device in with a pairing code. Returns {token, user}. Raises Refused if the code isn't good."""
        now = time.time() if now is None else now
        h = _hash(str(code or ""))
        with self.lock, self._con() as con:
            row = con.execute("SELECT * FROM pairings WHERE hash=?", (h,)).fetchone()
            con.execute("DELETE FROM pairings WHERE hash=? OR expires<=?", (h, now))
            if row is None or row["expires"] <= now:
                raise Refused("that code isn't good: it was used already or has run out")
            user = con.execute("SELECT disabled FROM users WHERE id=?", (row["user_id"],)).fetchone()
            if user is None or user["disabled"]:
                raise Refused("that account is closed")
            token = secrets.token_urlsafe(32)
            con.execute("INSERT INTO tokens(hash, user_id, label, created, last_seen) VALUES(?,?,?,?,?)", (_hash(token), row["user_id"], (label or "")[:60] or None, now, now))
            old = con.execute("SELECT hash FROM tokens WHERE user_id=? ORDER BY created DESC LIMIT -1 OFFSET ?", (row["user_id"], TOKENS_MOST)).fetchall()
            con.executemany("DELETE FROM tokens WHERE hash=?", [(o["hash"],) for o in old])
        return {"token": token, "user": self.get(row["user_id"])}


    # ---- profiles, and sharing -------------------------------------------------------------------------------------------
    def search(self, text, exclude: str | None = None) -> list[dict]:
        """Accounts whose name has text in it (two characters at least), those starting with it first: profile()s."""
        text = " ".join(str(text or "").split()).lower()
        if len(text) < 2:
            return []
        like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = self._q("SELECT * FROM users WHERE disabled=0 AND lower(name) LIKE ? ESCAPE '\\' AND id<>? "
                       "ORDER BY instr(lower(name), ?) <> 1, lower(name) LIMIT ?", like, exclude or "", text, SEARCH_MOST)
        return [profile(self._user(r)) for r in rows]

    def profiles(self, uids) -> list[dict]:
        """profile()s of these accounts, in their order, leaving out any not here (or closed)."""
        users = [self.get(u) for u in dict.fromkeys(uids)]
        return [profile(u) for u in users if u and not u["disabled"]]

    def share(self, owner: str, with_id: str, on: bool = True, now: float | None = None) -> None:
        """Share everything owner adds with another account, or stop."""
        if on:
            other = self.get(with_id)
            if other is None or other["disabled"] or with_id == owner:
                raise Refused("there's no such account to share with")
            if len(self.shares_of(owner)) >= SHARES_MOST and with_id not in self.shares_of(owner):
                raise Refused(f"{SHARES_MOST} people at most")
            self._q("INSERT OR IGNORE INTO shares(owner, with_id, created) VALUES(?,?,?)", owner, with_id, time.time() if now is None else now)
        else:
            self._q("DELETE FROM shares WHERE owner=? AND with_id=?", owner, with_id)
        self._seen.clear()

    def shares_of(self, owner: str) -> list[str]:
        """Those an account shares everything with, as it added them."""
        return [r["with_id"] for r in self._q("SELECT with_id FROM shares WHERE owner=? ORDER BY created", owner)]

    def shared_with(self, uid: str) -> list[str]:
        """Those who share everything with an account."""
        return [r["owner"] for r in self._q("SELECT owner FROM shares WHERE with_id=? ORDER BY created", uid)]

    def grant(self, project: str, uid: str, by: str | None, on: bool = True, now: float | None = None,
              owner: str | None = None) -> None:
        """Let an account see one project (an upload), or stop; or a group's members ("g:<group id>"), where owner (the
        upload's account) is one of them."""
        if on and uid.startswith("g:"):
            group = self.group(uid[2:])
            if group is None or owner not in group["members"]:
                raise Refused("there's no such group of yours")
            if len(self.group_grants_of(project)) >= GRANTS_MOST:
                raise Refused(f"{GRANTS_MOST} groups at most")
        elif on:
            other = self.get(uid)
            if other is None or other["disabled"]:
                raise Refused("there's no such account")
            if len(self.grants_of(project)) >= GRANTS_MOST and uid not in self.grants_of(project):
                raise Refused(f"{GRANTS_MOST} people at most")
        if on:
            self._q("INSERT OR IGNORE INTO grants(project, user_id, by, created) VALUES(?,?,?,?)", project, uid, by, time.time() if now is None else now)
        else:
            self._q("DELETE FROM grants WHERE project=? AND user_id=?", project, uid)
        self._seen.clear()

    def grants_of(self, project: str) -> list[str]:
        """Those a project is shown to, beyond whoever else sees it."""
        return [r["user_id"] for r in self._q("SELECT user_id FROM grants WHERE project=? AND user_id NOT LIKE 'g:%' ORDER BY created", project)]

    def drop_group_grants(self, gid: str, projects: list[str]) -> None:
        """Those of these projects shown to a group no longer are (their account left it)."""
        for pid in projects:
            self._q("DELETE FROM grants WHERE project=? AND user_id=?", pid, "g:" + gid)
        self._seen.clear()

    def group_grants_of(self, project: str) -> list[str]:
        """The groups a project is shown to (their ids)."""
        return [r["user_id"][2:] for r in self._q("SELECT user_id FROM grants WHERE project=? AND user_id LIKE 'g:%' ORDER BY created", project)]

    def forget_project(self, project: str) -> None:
        """A project that's gone: whom it was shown to."""
        self._q("DELETE FROM grants WHERE project=?", project)
        self._seen.clear()

    def sees(self, uid: str | None) -> tuple[frozenset, frozenset]:
        """What others let an account see: (the accounts that share everything with it, the projects shown to it). Kept
        until a share or grant changes, as it's asked for each mesh of a list."""
        if not uid:
            return frozenset(), frozenset()
        got = self._seen.get(uid)
        if got is None:
            groups = [r["group_id"] for r in self._q("SELECT group_id FROM group_members WHERE user_id=?", uid)]
            mark = ",".join("?" * len(groups))
            by = set(self.shared_with(uid))
            projects = {r["project"] for r in self._q("SELECT project FROM grants WHERE user_id=?", uid)}
            if groups:      # what's shared with its groups, by those still in them
                by |= {r["owner"] for r in self._q(f"SELECT s.owner FROM group_shares s JOIN group_members m ON m.group_id = s.group_id "
                                                   f"AND m.user_id = s.owner WHERE s.group_id IN ({mark}) AND s.owner<>?", *groups, uid)}
                projects |= {r["project"] for r in self._q(f"SELECT project FROM grants WHERE user_id IN ({mark})", *("g:" + g for g in groups))}
            got = self._seen[uid] = (frozenset(by), frozenset(projects))
        return got

    def share_group(self, owner: str, gid: str, on: bool = True, now: float | None = None) -> None:
        """Share everything owner adds with a group it's in, or stop."""
        if on:
            group = self.group(gid)
            if group is None or owner not in group["members"]:
                raise Refused("there's no such group of yours")
            self._q("INSERT OR IGNORE INTO group_shares(owner, group_id, created) VALUES(?,?,?)", owner, gid, time.time() if now is None else now)
        else:
            self._q("DELETE FROM group_shares WHERE owner=? AND group_id=?", owner, gid)
        self._seen.clear()

    def group_shares_of(self, owner: str) -> list[str]:
        """The groups an account shares everything with (their ids)."""
        return [r["group_id"] for r in self._q("SELECT group_id FROM group_shares WHERE owner=? ORDER BY created", owner)]

    # ---- groups ---------------------------------------------------------------------------------------------------------
    def make_group(self, admin: dict, name, now: float | None = None) -> dict:
        """A new group, of which admin (an owner's, editor's or moderator's account) is the admin and first member."""
        if not admin or admin.get("id") is None or admin.get("role") not in GROUP_MAKERS:
            raise Refused("groups are made by the site's owner, editors and moderators")
        name = " ".join(str(name or "").split())[:NAME_MAX]
        if len(name) < 2:
            raise Refused("a group's name is two characters at least")
        now = time.time() if now is None else now
        gid = secrets.token_hex(6)
        with self.lock, self._con() as con:
            if con.execute("SELECT COUNT(*) FROM groups WHERE admin=?", (admin["id"],)).fetchone()[0] >= GROUPS_MOST:
                raise Refused(f"{GROUPS_MOST} groups at most, for one account")
            con.execute("INSERT INTO groups(id, name, admin, created) VALUES(?,?,?,?)", (gid, name, admin["id"], now))
            self._add(con, gid, admin["id"], admin["id"], now)
        return self.group(gid)

    def group(self, gid) -> dict | None:
        """A group: {id, name, admin, created, link, link_expires, members (ids, in the order they joined)}."""
        row = self._q("SELECT * FROM groups WHERE id=?", str(gid or ""), one=True)
        if row is None:
            return None
        row["members"] = [r["user_id"] for r in self._q("SELECT user_id FROM group_members WHERE group_id=? ORDER BY created", row["id"])]
        return row

    def groups_of(self, uid: str | None, every: bool = False) -> list[dict]:
        """The groups an account is in or is the admin of (or every one), newest first: group()s."""
        rows = self._q("SELECT id FROM groups ORDER BY created DESC") if every else self._q(
            "SELECT id FROM groups WHERE admin=? OR id IN (SELECT group_id FROM group_members WHERE user_id=?) ORDER BY created DESC", uid, uid)
        return [g for g in (self.group(r["id"]) for r in rows) if g]

    def _add(self, con, gid: str, uid: str, by: str | None, now: float) -> bool:
        """Put an account in a group (in con's transaction). Whether that filled it, for the first time since it last
        had room: the site's owner is to be told. Raises Refused if it's full."""
        if con.execute("SELECT 1 FROM group_members WHERE group_id=? AND user_id=?", (gid, uid)).fetchone():
            return False
        if con.execute("SELECT COUNT(*) FROM group_members WHERE group_id=?", (gid,)).fetchone()[0] >= GROUP_MOST:
            raise Refused(f"that group is full ({GROUP_MOST} people): ask whoever runs it")
        con.execute("INSERT INTO group_members(group_id, user_id, added_by, created) VALUES(?,?,?,?)", (gid, uid, by, now))
        if con.execute("SELECT COUNT(*) FROM group_members WHERE group_id=?", (gid,)).fetchone()[0] < GROUP_MOST:
            return False
        return con.execute("UPDATE groups SET full_told=1 WHERE id=? AND full_told=0", (gid,)).rowcount > 0

    def add_member(self, gid: str, uid: str, by: str | None, now: float | None = None) -> bool:
        """Put an account in a group: whether that filled it (_add())."""
        other = self.get(uid)
        if other is None or other["disabled"]:
            raise Refused("there's no such account")
        with self.lock, self._con() as con:
            if not con.execute("SELECT 1 FROM groups WHERE id=?", (gid,)).fetchone():
                raise Refused("there's no such group")
            full = self._add(con, gid, uid, by, time.time() if now is None else now)
        self._seen.clear()
        return full

    def remove_member(self, gid: str, uid: str) -> None:
        """Take an account out of a group. Its admin stays: the group is deleted instead."""
        group = self.group(gid)
        if group is None:
            raise Refused("there's no such group")
        if group["admin"] == uid:
            raise Refused("a group's admin stays in it: delete the group instead")
        with self.lock, self._con() as con:
            con.execute("DELETE FROM group_members WHERE group_id=? AND user_id=?", (gid, uid))
            if con.execute("SELECT COUNT(*) FROM group_members WHERE group_id=?", (gid,)).fetchone()[0] < GROUP_MOST:
                con.execute("UPDATE groups SET full_told=0 WHERE id=?", (gid,))
        self._seen.clear()

    def delete_group(self, gid: str) -> None:
        with self.lock, self._con() as con:
            for sql in ("DELETE FROM group_members WHERE group_id=?", "DELETE FROM group_shares WHERE group_id=?",
                        "DELETE FROM grants WHERE user_id='g:' || ?", "DELETE FROM groups WHERE id=?"):
                con.execute(sql, (gid,))
        self._seen.clear()

    def group_link(self, gid: str, on: bool = True, days: float = GROUP_LINK_DAYS, now: float | None = None) -> dict | None:
        """A new link for a group (the one before it no longer works), or none: the group as it is then."""
        now = time.time() if now is None else now
        self._q("UPDATE groups SET link=?, link_expires=? WHERE id=?", secrets.token_urlsafe(12) if on else None,
                now + days * 86400 if on else None, gid)
        return self.group(gid)

    def _linked(self, con, code, now: float) -> dict:
        """The group a link is for (in con's transaction). Raises Refused if it isn't one now, or its group is full."""
        row = con.execute("SELECT * FROM groups WHERE link=?", (str(code or ""),)).fetchone() if code else None
        if row is None or (row["link_expires"] or 0) <= now:
            raise Refused("that group's link isn't good: a new one was made, it has run out, or it was mistyped")
        if con.execute("SELECT COUNT(*) FROM group_members WHERE group_id=?", (row["id"],)).fetchone()[0] >= GROUP_MOST:
            raise Refused(f"that group is full ({GROUP_MOST} people): ask whoever runs it")
        return dict(row)

    def linked_group(self, code, now: float | None = None) -> dict:
        """The group a link is for, if it's good now (group()). Raises Refused as _linked()."""
        with self.lock, self._con() as con:
            gid = self._linked(con, code, time.time() if now is None else now)["id"]
        return self.group(gid)

    def join_group(self, uid: str, code, now: float | None = None) -> tuple[dict, bool]:
        """An account already signed in uses a group's link: (the group, whether that filled it)."""
        now = time.time() if now is None else now
        with self.lock, self._con() as con:
            gid = self._linked(con, code, now)["id"]
            full = self._add(con, gid, uid, None, now)
        self._seen.clear()
        return self.group(gid), full


def may_moderate(user: dict | None, area: str | None) -> bool:
    """Whether an account may approve what's added to an area: an editor any, a moderator those it's given ("*": all)."""
    if not user or user.get("disabled"):
        return False
    if is_editor(user):
        return True
    return user["role"] == "moderator" and ("*" in user["areas"] or (area is not None and str(area) in user["areas"]))


def may_moderate_gym(user: dict | None, gym: str | None) -> bool:
    """Whether an account may approve what's added to a gym: an editor any, a moderator those it's given ("*": all)."""
    if not user or user.get("disabled"):
        return False
    if is_editor(user):
        return True
    gyms = user.get("mod_gyms") or []
    return user["role"] == "moderator" and ("*" in gyms or (gym is not None and str(gym) in gyms))


def is_editor(user: dict | None) -> bool:
    """Whether an account (or the site's own OWNER) may change what the editing token may: the owner, or an editor."""
    return bool(user) and user.get("role") in EDITORS


PREF_KEY = re.compile(r"bm_[a-z0-9_]{1,40}")
PREF_NEVER = {"bm_token", "bm_app_account", "bm_kept", "bm_keep", "bm_tilestore", "bm_prefs_seed", "bm_prefs_sent"}   # sign-ins, the device's own
PREF_MOST, PREFS_MOST = 2000, 16000     # characters in one setting, and in all


def clean_prefs(prefs) -> dict:
    """The page's settings as kept for a sign-in ({"bm_units": "metric", ...}: localStorage's keys and their strings),
    without sign-ins and the device's own bookkeeping (PREF_NEVER). Raises Refused if they aren't that, or too long."""
    if not isinstance(prefs, dict):
        raise Refused("settings are {name: value}")
    out = {k: v for k, v in prefs.items() if isinstance(k, str) and PREF_KEY.fullmatch(k) and k not in PREF_NEVER
           and isinstance(v, str) and len(v) <= PREF_MOST}
    if len(json.dumps(out)) > PREFS_MOST:
        raise Refused("too many settings")
    return out


def public(user: dict) -> dict:
    """An account as it's told about itself."""
    return {k: user.get(k) for k in ("id", "name", "role", "areas", "accepted", "quota_mb", "created", "beta_anon", "beta_vis", "beta_told", "uploads_anon", "gyms",
                                     "mod_gyms", "height_cm", "wingspan_cm", "icon")}


def profile(user: dict) -> dict:
    """An account as anyone may see it: its name, height, wingspan and icon (when it was set, for its link)."""
    return {k: user.get(k) for k in ("id", "name", "height_cm", "wingspan_cm", "icon")}
