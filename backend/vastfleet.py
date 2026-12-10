"""vast.ai machines that connect here for work, started and ended by hand from the admin page, like EC2's (ec2fleet.py).

A vast.ai instance is itself a container of an image, with no Docker inside it, so it's rented with this server's GPU
image (compute.image) and runs the worker script in it with --in-image: each job runs there as a process, and only jobs
made for that image are given to it. Once a newer image is deployed, those in the old one are given nothing and end
once their climb is done.

The cheapest offer within the admin page's limits (compute.vast.*) is rented, on demand (not an interruptible bid).
Most of vast.ai's hosts are people's own machines: they can see what a job sends, its photos and the machine's token.

What they cost comes out of a balance of its own, as EC2's does (ec2fleet.Fleet), at the hourly price vast.ai charges
(its disk included), and the host's price a GB for data: SETUP_GB in (the image and models) as it's rented, then the
jobs' photos in and results out as the board counts them (pullwork.Board's sent_bytes, got_bytes). Hosts dearer a GB
than compute.vast.max_gb_price aren't rented. vast.ai's own credit is a second limit, and checking it says what's
left there. One that hasn't
asked for work LOADING after it was rented (its host slow to download the image, or broken) is ended, and you're told,
as when vast.ai ends one itself.

Instances are labelled with LABEL, this server's id and the machine's: only those are looked at or ended.
"""
from __future__ import annotations

import json
import shlex
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

import ec2fleet

API = "https://console.vast.ai"
LABEL = "bouldermesh"
HOME = "/workspace/bouldermesh"
LOADING = 45 * 60           # seconds a new one may take to download the image and ask for work
GONE = ("exited", "offline", "unknown")     # never running again, as vast.ai says: ended once seen GONE_FOR
GONE_FOR = 10 * 60
TRIES = 5                   # offers tried in turn when one is taken meanwhile
SETUP_GB = 24               # what a new one downloads before its first job: the image (about 18 GB) and the models
GB = 1e9                    # as vast.ai charges for data


class Vast:
    """vast.ai's REST API, with an API key."""

    def __init__(self, key: str, opener=urllib.request.urlopen):
        self.key, self.opener = key, opener

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                                              "Accept": "application/json"})
        for attempt in range(4):
            try:
                with self.opener(req, timeout=60) as r:
                    return json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 3:      # too many requests: its limits are a few seconds apart
                    time.sleep(2 + 3 * attempt)
                    continue
                try:
                    said = json.loads(e.read() or b"{}")
                    said = said.get("msg") or said.get("error") or said
                except ValueError:
                    said = ""
                raise RuntimeError(f"vast.ai said {e.code}{': ' + str(said) if said else ''}") from None
        raise RuntimeError("vast.ai kept saying to wait")

    def offers(self, query: dict) -> list[dict]:
        return self.call("POST", "/api/v0/bundles/", query).get("offers") or []

    def rent(self, offer_id: int, body: dict) -> str:
        r = self.call("PUT", f"/api/v0/asks/{int(offer_id)}/", body)
        if not r.get("success") or not r.get("new_contract"):
            raise RuntimeError(f"vast.ai didn't rent it: {r.get('msg') or r.get('error') or r}")
        return str(r["new_contract"])

    def instances(self) -> list[dict]:
        out, token = [], None
        for _ in range(40):     # 25 a page
            r = self.call("GET", "/api/v1/instances/?limit=25" + (f"&after_token={urllib.request.quote(str(token))}" if token else ""))
            out += r.get("instances") or []
            token = r.get("next_token")
            if not token or not r.get("instances"):
                return out
        return out

    def destroy(self, iid: str) -> None:
        try:
            self.call("DELETE", f"/api/v0/instances/{int(iid)}/")
        except RuntimeError as e:
            if "404" not in str(e) and "not_found" not in str(e):
                raise

    def credit(self) -> float | None:
        b = self.call("GET", "/api/v0/users/current").get("balance")
        return float(b) if isinstance(b, (int, float)) else None


class Fleet(ec2fleet.Fleet):
    """The vast.ai machines this server started for its machines that connect here: ec2fleet.Fleet's balance and
    ending them, with vast.ai's renting, noticing and prices.

    Args:
        db_path: where it keeps them (its own, so its balance is too).
        board: the machines that connect here (pullwork.Board).
        settings: the admin page's compute settings (compute.vast.*, and compute.image).
        key: the vast.ai API key saved on the admin page, or None.
        server_id: this server's id, for the instances' label.
        url: the address machines reach this server at (WORKER_URL), or None.
        notify: called with (title, text) when vast.ai ends one, one never comes up, and as the balance runs down.
        api: makes the API client from a key; Vast by default.
    """
    KIND = "vast.ai"
    REPLACES = False    # (its offers change: none is started again by itself)
    ADOPTS = False

    def __init__(self, db_path: Path, board, settings: Callable[[], dict], key: Callable[[], str | None],
                 server_id: Callable[[], str], url: Callable[[], str | None],
                 notify: Callable[[str, str], None] = lambda title, text: None, log: Callable[[str], None] = print,
                 api: Callable[[str], Vast] = Vast):
        super().__init__(db_path, board, settings, lambda: {}, server_id, url, notify, log, client=lambda service: None)
        self.key, self.api = key, api
        self._gone_since: dict[str, float] = {}
        with self.db() as con:      # the host's prices a GB, and the bytes charged at them so far
            have = {r[1] for r in con.execute("PRAGMA table_info(ec2)")}
            for col, kind in (("down_cost", "REAL"), ("up_cost", "REAL"), ("billed_down", "INTEGER DEFAULT 0"),
                              ("billed_up", "INTEGER DEFAULT 0")):
                if col not in have:
                    con.execute(f"ALTER TABLE ec2 ADD COLUMN {col} {kind}")

    def vast(self) -> Vast:
        key = (self.key() or "").strip()
        if not key:
            raise ValueError("no vast.ai API key: make one at https://cloud.vast.ai/manage-keys/ and save it under Credentials")
        return self.api(key)

    def image(self) -> str:
        image = (self.settings().get("compute.image") or "").strip()
        if not image:
            raise ValueError("no image for machines (compute.image) is set, so there's nothing to rent one with")
        return image

    # -- starting one -------------------------------------------------------------------------------------------------
    def command(self, url: str, token: str, image: str) -> list[str]:
        """What a new instance runs: the server's worker script (or, failing that, the image's own copy), in the image,
        started again if it stops."""
        args = " ".join(shlex.quote(a) for a in ("--server", url, "--token", token, "--home", f"{HOME}/home",
                                                 "--data", f"{HOME}/data", "--in-image", image, "--gpu", "all"))
        fetch = ("python3 -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "
                 + shlex.quote(url + "/worker/bouldermesh_worker.py") + " w.py.new")
        script = f"""mkdir -p {HOME} && cd {HOME}
for i in $(seq 30); do {fetch} && mv w.py.new w.py && break; sleep 20; done
[ -s w.py ] || cp /app/worker/bouldermesh_worker.py w.py
while true; do python3 w.py {args}; sleep 30; done"""
        return ["bash", "-c", script]

    def query(self, limit: int = 20) -> dict:
        s = self.settings()
        names = [n.strip() for n in str(s["compute.vast.gpus"]).split(",") if n.strip()]
        return {"gpu_name": {"in": names + [n.replace(" ", "_") for n in names]},   # its documents spell them both ways
                "num_gpus": {"eq": 1}, "gpu_ram": {"gte": s["compute.vast.min_gpu_gb"] * 1024},
                "cpu_ram": {"gte": s["compute.vast.min_ram_gb"] * 1024}, "reliability": {"gte": s["compute.vast.min_reliability"]},
                "inet_down": {"gte": s["compute.vast.min_down_mbps"]}, "disk_space": {"gte": s["compute.vast.disk_gb"]},
                "cuda_max_good": {"gte": 12.6},      # the image's torch is built for CUDA 12.6
                "dph_total": {"lte": s["compute.vast.max_price"]}, "rentable": {"eq": True}, "rented": {"eq": False},
                "inet_down_cost": {"lte": s["compute.vast.max_gb_price"]}, "inet_up_cost": {"lte": s["compute.vast.max_gb_price"]},
                "type": "ondemand", "allocated_storage": s["compute.vast.disk_gb"], "order": [["dph_total", "asc"]], "limit": limit}

    def fitting(self, vast: Vast) -> list[dict]:
        """The offers within the settings, cheapest first, checked here too in case vast.ai ignored a filter."""
        s = self.settings()
        names = {n.strip().replace("_", " ").lower() for n in str(s["compute.vast.gpus"]).split(",") if n.strip()}
        ok = []
        for o in vast.offers(self.query()):
            try:
                if (str(o.get("gpu_name", "")).replace("_", " ").lower() in names and int(o.get("num_gpus") or 1) == 1
                        and float(o["dph_total"]) <= s["compute.vast.max_price"]
                        and float(o.get("gpu_ram") or 0) >= s["compute.vast.min_gpu_gb"] * 1024 * 0.95
                        and float(o.get("reliability", o.get("reliability2", 1)) or 0) >= s["compute.vast.min_reliability"]
                        and max(gb_prices(o)) <= s["compute.vast.max_gb_price"]):
                    ok.append(o)
            except (KeyError, TypeError, ValueError):
                continue
        return sorted(ok, key=lambda o: float(o["dph_total"]))

    def start(self, instance_type: str | None = None, spot: bool | None = None) -> dict:
        """Rent the cheapest offer within the settings, with a machine (and token) of its own, if the balance has an
        hour of it left: its row."""
        url, image = self._url(), self.image()
        vast = self.vast()
        s = self.settings()
        with self.lock:
            most = int(s["compute.vast.max_machines"])
            running = len(self.q("SELECT 1 FROM ec2 WHERE ended IS NULL"))
            if running >= most:
                raise ValueError(f"{running} vast.ai machine{'s' if running != 1 else ''} already running, and the vast.ai settings "
                                 f"allow at most {most} at once: end one, or raise that")
            offers = self.fitting(vast)
            if not offers:
                raise ValueError(f"vast.ai has no offer now with one of {s['compute.vast.gpus']}, at most "
                                 f"${s['compute.vast.max_price']:.2f} an hour and within the other limits: try again later, "
                                 "or loosen them")
            left, need = self.balance()["left"], float(offers[0]["dph_total"]) * ec2fleet.MIN_HOURS + SETUP_GB * gb_prices(offers[0])[0]
            if left < need:
                raise ValueError(f"the vast.ai balance has ${left:.2f} left, less than {ec2fleet.MIN_HOURS} h of the cheapest "
                                 f"offer and its first download (${need:.2f}): top it up first")
            machine = self.board.add(f"vast.ai {offers[0]['gpu_name']}".replace("_", " "))
            said = []
            try:
                for o in offers[:TRIES]:
                    body = {"image": image, "disk": s["compute.vast.disk_gb"], "runtype": "args",
                            "args": self.command(url, machine["token"], image),
                            "label": f"{LABEL} {self.server_id()} {machine['id']}", "cancel_unavail": True}
                    try:
                        iid = vast.rent(o["id"], body)
                        break
                    except RuntimeError as e:       # taken meanwhile, most often: the next
                        said.append(f"{o['gpu_name']} at ${float(o['dph_total']):.2f}: {e}")
                else:
                    raise RuntimeError("; ".join(said))
            except Exception as e:
                self.board.discard(machine["id"])
                raise ValueError(f"vast.ai wouldn't rent one: {e}") from None
            now = time.time()
            price, (down, up) = float(o["dph_total"]), gb_prices(o)
            self.q("INSERT INTO ec2(instance_id, machine_id, name, instance_type, spot, region, started, state, price, "
                   "price_at, volume_gb, cost, costed_at, image, down_cost, up_cost) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   iid, machine["id"], machine["name"], str(o["gpu_name"]).replace("_", " "), 0,
                   str(o.get("geolocation") or "")[:60] or None, now, "loading", price, now, s["compute.vast.disk_gb"],
                   SETUP_GB * down, now, image, down, up)
        self.log(f"vast.ai: rented {iid}, {o['gpu_name']} in {o.get('geolocation') or '?'}, as machine {machine['name']}, "
                 f"${price:.3f}/h, ${down * 1000:.2f}/TB in, ${up * 1000:.2f}/TB out")
        return self.row(iid)

    def test(self, instance_type: str | None = None, spot: bool | None = None) -> str:
        """Check the key, and what the cheapest offer within the settings is now, without renting one."""
        url, image = self._url(), self.image()
        vast = self.vast()
        credit = vast.credit()
        offers = self.fitting(vast)
        best = offers[0] if offers else None
        found = (f"the cheapest of {len(offers)} offer(s) within the limits is a {best['gpu_name']} in "
                 f"{best.get('geolocation') or 'somewhere'} at ${float(best['dph_total']):.3f} an hour, and "
                 f"${gb_prices(best)[0] * 1000:.2f}/${gb_prices(best)[1] * 1000:.2f} a TB in/out (its first "
                 f"{SETUP_GB} GB in: ${SETUP_GB * gb_prices(best)[0]:.2f})"
                 if best else "no offer is within the limits now")
        return (f"the key works, with ${credit:.2f} of vast.ai credit; " if credit is not None else "the key works; ") + \
            f"{found}; it would run {image}, its worker reaching {url}"

    # -- ending one, and noticing them ----------------------------------------------------------------------------------
    def gpu_of(self, r: dict) -> bool:
        return True     # each rented for its GPU (query())

    def _terminate(self, r: dict) -> None:
        self.vast().destroy(r["instance_id"])

    def rate(self, price: float | None, volume_gb: int | None) -> float:
        return price or 0.0     # vast.ai's price has its disk in it

    def _accrue(self) -> None:
        """Charge each running one for its time (ec2fleet.Fleet), and for the data its jobs moved since last charged."""
        super()._accrue()
        with self.lock:
            for r in self.q("SELECT * FROM ec2 WHERE ended IS NULL"):
                m = self.board.get(r["machine_id"]) or {}
                down, up = int(m.get("sent_bytes") or 0), int(m.get("got_bytes") or 0)    # the host's in, and out
                was_down, was_up = int(r["billed_down"] or 0), int(r["billed_up"] or 0)
                if (down, up) != (was_down, was_up):
                    extra = (max(0, down - was_down) * (r["down_cost"] or 0) + max(0, up - was_up) * (r["up_cost"] or 0)) / GB
                    self.q("UPDATE ec2 SET cost=COALESCE(cost, 0)+?, billed_down=?, billed_up=? WHERE instance_id=?",
                           extra, down, up, r["instance_id"])

    def _refresh(self, live: list[dict]) -> None:
        """Notice those vast.ai ended or that never ran, end those that never asked for work after LOADING, and give
        those in an image no longer the server's no new climb."""
        found = {str(i.get("id")): i for i in self.vast().instances()
                 if str(i.get("label") or "").startswith(f"{LABEL} {self.server_id()} ")}
        now, image = time.time(), (self.settings().get("compute.image") or "").strip()
        for r in live:
            iid, i = r["instance_id"], found.get(r["instance_id"])
            m = self.board.get(r["machine_id"]) or {}
            if i is None and now - r["started"] < ec2fleet.NEW_GRACE:
                continue
            status = str((i or {}).get("actual_status") or "").lower()
            if i is None or status in GONE:
                since = self._gone_since.setdefault(iid, now)
                if i is not None and now - since < GONE_FOR:
                    continue
                reason = "it's no longer there" if i is None else f"{status}: {i.get('status_msg') or 'no reason given'}"
                self._end(r, f"ended by vast.ai ({reason})", terminate=i is not None)
                self.notify(f"vast.ai machine {r['name']} ended", f"vast.ai's {iid} ({r['instance_type']}) ended after "
                            f"{(now - r['started']) / 3600:.1f} h: {reason}. Its climb, if any, waits for another machine.")
                continue
            self._gone_since.pop(iid, None)
            if not m.get("last_seen") and now - r["started"] > LOADING:
                self._end(r, f"ended: it never asked for work in {LOADING // 60} min ({status or 'no state'}: "
                          f"{(i.get('status_msg') or '')[:150]})")
                self.notify(f"vast.ai machine {r['name']} never came up", f"{iid} ({r['instance_type']}) didn't ask for work "
                            f"within {LOADING // 60} min of being rented, so it was ended: its host may be slow to download "
                            "the image, or broken. Start another to try a different host.")
                continue
            if image and r.get("image") and r["image"] != image and not r["stop_after_job"]:
                self._park(r, "image")      # ended by the sweep once its climb is done
            price = i.get("dph_total")
            self.q("UPDATE ec2 SET state=?, address=?, price=? WHERE instance_id=?", status or r["state"],
                   i.get("public_ipaddr"), float(price) if isinstance(price, (int, float)) else r["price"], iid)


def gb_prices(offer: dict) -> tuple[float, float]:
    """An offer's dollars a GB for data in to the host, and out (0 where it doesn't say)."""
    def num(k):
        try:
            return max(0.0, float(offer.get(k) or 0))
        except (TypeError, ValueError):
            return 0.0
    return num("inet_down_cost"), num("inet_up_cost")
