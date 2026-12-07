"""Addresses marked from a notification of one fetching many meshes (server.mesh_fetched()), or from the admin page:
ignored (never told of again), or blocked.

A blocked address gets 403 for everything this server answers, at once. Most mesh files are answered by Cloudflare's
cache, which this server never sees, so with a Cloudflare API token (the admin page's credentials: a token allowed
Zone > Firewall Services > Edit on the site's zone) it's also blocked there, by an IP Access Rule that unblocking takes
away again.

Kept in the main database, table address_marks.
"""
from __future__ import annotations

import ipaddress
import json
import time
import urllib.error
import urllib.request
from typing import Callable

import pacer

API = "https://api.cloudflare.com/client/v4"
NOTE = "BoulderMesh: blocked from its admin page or a notification"


def init(con) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS address_marks(ip TEXT PRIMARY KEY, mark TEXT, at REAL, why TEXT, "
                "cf_rule TEXT, cf_error TEXT)")


def clean(ip: str) -> str | None:
    """An address as it's kept (its compressed form), or None if it isn't one."""
    try:
        return str(ipaddress.ip_address(str(ip or "").strip()))
    except ValueError:
        return None


def _cf(token: str, method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                                          "User-Agent": "BoulderMesh"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            errors = json.load(e).get("errors") or []
        except ValueError:
            errors = []
        raise RuntimeError("Cloudflare said " + ("; ".join(str(x.get("message")) for x in errors) or f"HTTP {e.code}")) from None


class Marks:
    """The marked addresses, kept in memory too, as every request asks whether its sender is blocked.

    Args:
        q: the server's query function, q(sql, *args, one=False).
        token: the Cloudflare API token, or None.
        zone_name: the site's host (the zone's name), or None.
        cf: what calls Cloudflare's API, cf(token, method, path, body) -> its JSON (a stand-in in tests).
    """

    def __init__(self, q, token: Callable[[], str | None], zone_name: Callable[[], str | None], cf=_cf):
        self.q, self.token, self.zone_name, self.cf = q, token, zone_name, cf
        self.lock = pacer.Lock()     # never waits for visitors while held: they may be waiting for it
        self._zone: tuple[str, str] | None = None
        self.load()

    def load(self) -> None:
        rows = self.q("SELECT ip, mark FROM address_marks")
        self.blocked = {r["ip"] for r in rows if r["mark"] == "block"}
        self.ignored = {r["ip"] for r in rows if r["mark"] == "ignore"}

    def is_blocked(self, ip: str) -> bool:
        return bool(self.blocked) and (ip in self.blocked or clean(ip) in self.blocked)

    def is_ignored(self, ip: str) -> bool:
        return bool(self.ignored) and (ip in self.ignored or clean(ip) in self.ignored)

    def listing(self) -> list[dict]:
        return self.q("SELECT ip, mark, at, why, cf_rule IS NOT NULL AS at_cloudflare, cf_error FROM address_marks ORDER BY at DESC")

    def _zone_id(self, token: str) -> str:
        name = self.zone_name()
        if not name:
            raise RuntimeError("SITE_URL isn't set, so the Cloudflare zone isn't known")
        if self._zone and self._zone[0] == name:
            return self._zone[1]
        # the zone is the host or one of its parents (www.boulderme.sh is in boulderme.sh)
        parts = name.split(".")
        for i in range(len(parts) - 1):
            found = self.cf(token, "GET", f"/zones?name={'.'.join(parts[i:])}").get("result") or []
            if found:
                self._zone = (name, found[0]["id"])
                return found[0]["id"]
        raise RuntimeError(f"the Cloudflare token can't see a zone for {name}")

    def mark(self, ip: str, mark: str, why: str = "") -> str:
        """Ignore or block an address (mark "ignore" or "block"), replacing any mark it had. What was done, in words."""
        ip = clean(ip)
        if not ip:
            raise ValueError("that isn't an address")
        if mark not in ("ignore", "block"):
            raise ValueError("mark is ignore or block")
        with self.lock:
            old = self.q("SELECT * FROM address_marks WHERE ip=?", ip, one=True)
            rule, error = (old or {}).get("cf_rule"), None
            if mark == "block" and not rule:
                rule, error = self._cf_block(ip, why)
            elif mark == "ignore" and rule:
                rule, error = self._cf_unblock(rule)
            self.q("INSERT OR REPLACE INTO address_marks(ip, mark, at, why, cf_rule, cf_error) VALUES(?,?,?,?,?,?)",
                   ip, mark, time.time(), (why or "")[:200] or None, rule, error)
            self.load()
        if mark == "ignore":
            return f"{ip} ignored: not told of again"
        where = " here and at Cloudflare" if rule else f" here only (Cloudflare: {error})" if error else " here only (no Cloudflare token)"
        return f"{ip} blocked{where}"

    def forget(self, ip: str) -> str:
        """An address's mark taken away: unblocked (at Cloudflare too), or told of again."""
        ip = clean(ip)
        with self.lock:
            old = self.q("SELECT * FROM address_marks WHERE ip=?", ip, one=True) if ip else None
            if not old:
                raise ValueError("that address isn't marked")
            if old.get("cf_rule"):
                left, error = self._cf_unblock(old["cf_rule"])
                if left:
                    self.q("UPDATE address_marks SET cf_error=? WHERE ip=?", error, ip)
                    raise ValueError(f"Cloudflare's rule couldn't be taken away ({error}): try again, or delete it there")
            self.q("DELETE FROM address_marks WHERE ip=?", ip)
            self.load()
        return f"{ip} {'unblocked' if old['mark'] == 'block' else 'told of again'}"

    def _cf_block(self, ip: str, why: str) -> tuple[str | None, str | None]:
        token = self.token()
        if not token:
            return None, None
        try:
            zone = self._zone_id(token)
            r = self.cf(token, "POST", f"/zones/{zone}/firewall/access_rules/rules", {
                "mode": "block", "notes": f"{NOTE}{': ' + why if why else ''}"[:500],
                "configuration": {"target": "ip6" if ":" in ip else "ip", "value": ip}})
            return r["result"]["id"], None
        except Exception as e:  # noqa: BLE001 - blocked here anyway; the error is shown on the admin page
            return None, str(e)[:200]

    def _cf_unblock(self, rule: str) -> tuple[str | None, str | None]:
        """(the rule, if it's still there, and why), or (None, None) once it's gone."""
        token = self.token()
        if not token:
            return rule, "no Cloudflare token to take its rule away with"
        try:
            self.cf(token, "DELETE", f"/zones/{self._zone_id(token)}/firewall/access_rules/rules/{rule}")
            return None, None
        except Exception as e:  # noqa: BLE001
            if "not found" in str(e).lower() or "HTTP 404" in str(e):
                return None, None
            return rule, str(e)[:200]
