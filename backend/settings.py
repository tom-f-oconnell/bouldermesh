"""Settings changed on the admin page, and credentials kept for it.

Settings live in the database's settings table, as JSON, with DEFAULTS for any not set; SITE_TEXTURES and
SITE_SOURCES in the environment change those two defaults, for a copy of the site set up by its compose file
rather than its admin page. Credentials
(cloud keys, an SSH key) are kept apart, in DATA_DIR/secrets.json, readable only by the server's user,
and encrypted with a key that isn't kept in DATA_DIR: BOULDERMESH_SECRETS_KEY, a Fernet key, which
`python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` makes.
Without it, credentials can't be saved from the admin page, and the usual environment variables
(AWS_ACCESS_KEY_ID and so on) are the way to give them. They're never sent back to a browser: the
admin page only learns whether each is set.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import threading
from pathlib import Path

import dbconn

DEFAULTS = {
    # compute: where reconstructions run. The server itself runs local_workers of them (0: none, as on a small server
    # that only harvests); with a provider, up to remote_workers more run on other machines at once.
    "compute.local_workers": 1,
    # cores this server's own processing may use (harvests and their off-topic filter, packing meshes, finding beta
    # here): the last of them, so that fewer than all leaves the first for answering visitors; all by default
    "compute.processing_cores": os.cpu_count() or 1,
    "compute.provider": "none",            # none | ssh | aws | pull (machines that connect here for work: pullwork.py)
    "compute.remote_workers": 2,
    "compute.idle_minutes": 10,            # a cloud node with nothing to do is ended after this
    "compute.image": "",                   # the Docker image nodes run, e.g. ghcr.io/you/bouldermesh:latest
    "compute.command": "",                 # how a node runs a job; empty for docker run with the image
    "compute.ssh_hosts": [],               # for ssh: user@host[:port] of machines kept running
    "compute.aws.region": "us-east-1",
    "compute.aws.instance_type": "g4dn.2xlarge",
    "compute.aws.spot": True,
    "compute.aws.ami": "",                 # empty: AWS's latest Deep Learning base GPU AMI, by its SSM parameter
    "compute.aws.security_group": "",      # empty: one is made, open to SSH from this server's address only
    "compute.aws.subnet": "",
    "compute.aws.volume_gb": 100,
    "compute.aws.max_machines": 1,         # EC2 instances running at once, whichever way they're started; others aren't counted
    # the account's vCPU quotas (Service Quotas), so a start AWS would refuse is refused here first, saying which:
    "compute.aws.quota_standard_spot": 32,      # All Standard (A, C, D, H, I, M, R, T, Z) Spot Instance Requests
    "compute.aws.quota_standard_ondemand": 16,  # Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances
    "compute.aws.quota_g_spot": 16,             # All G and VT Spot Instance Requests
    "compute.aws.instance_profile": "",    # for pulling the image from ECR
    # vast.ai machines started from the admin page (vastfleet.py): the cheapest offer with one of these GPUs, within these
    "compute.vast.gpus": "RTX 3090, RTX 4090, RTX A5000, RTX A6000, RTX 3090 Ti, A40, L40S, RTX 5090",
    "compute.vast.max_price": 0.5,         # dollars an hour, with its disk
    "compute.vast.min_gpu_gb": 20,         # VGGT's placing needs more than smaller cards have
    "compute.vast.min_ram_gb": 32,
    "compute.vast.min_reliability": 0.97,  # vast.ai's score of the host, 0-1
    "compute.vast.min_down_mbps": 100,     # its download speed, as vast.ai measures it: the image is several GB
    "compute.vast.disk_gb": 80,            # the image unpacked, two climbs and the models
    "compute.vast.max_machines": 2,
    "compute.vast.max_gb_price": 0.01,     # dollars a GB its host charges for data in or out, at most ($10 a TB)
    # what the main site shows
    "site.textures": "all",                # all | permitted (only from clearly licensed photos) | none
    "site.sources": "all",                 # all | link (non-permitted ones only as links) | permitted
    "site.via_links": True,                # a climb never meshed on its own opens the mesh made for another on its boulder ("via")
    "site.small_thumbs": True,             # with sources link/permitted: small copies of the rest anyway, linking to where they came from
    "site.map_km": 1.0,                    # how many km across (its narrower side) the map opens around a boulder
    "gyms.radius_m": 402.0,                # gym captures taken this near a gym are of it (a quarter of a mile): gyms.py
    "gyms.osm_names": True,                # a gym nobody named is called what OpenStreetMap calls the climbing gym there: gymnames.py
    "bodies.again_old": False,             # bodies older code made (codestamp) made again: from what their frames showed where that's kept,
                                           # else with their videos, asked back from the backup
    "bodies.paused": False,                # no climbers' bodies made (body.py): none queued, none handed to machines (those on one finish)
    "gyms.maker_catalogue": True,          # makers' holds fetched from their shops (holdmakers.py), to guess which a gym's holds are
    "apps.testflight_url": "",             # the iPhone app's public TestFlight link (https://testflight.apple.com/join/…), shown to accounts; none while empty
    "site.donate_url": "",                 # where the "?" tab's Donate button goes (https://…); none while empty (DONATE_URL starts it)
    # the viewer opens a mesh with at least twice as many faces as a simplified copy of about this many first, then the
    # rest (glbpack.py): 150,000 is about 1 MB, and on Caveman looks the same at a phone's size; 0: no previews
    "viewer.preview_faces": 150_000,
    # no splat nearer a rock's middle than this many times its radius on the ground (its fit's box; else its mesh's); 0: no
    # clear space. 0.6 since Dec 6, 2026 (was viewer.splat_clear, 1.2 of the mesh's half-diagonal: with the fade towards
    # the wall it hid ~95% of the Crack's splat, the part its walk saw best)
    "viewer.splat_clear_ground": 0.6,
    # a splat that draws its held-back frames (splat.py's HOLD_EVERY) worse than this many dB is shown only to the owner,
    # who asks for it in the viewer; 0: all shown. The Crack's best re-fit drew 19-21 dB, soft and still shards past the rock
    "viewer.splat_min_psnr": 20.0,
    "viewer.splats_no_walk": True,         # show splats fitted with no frames of a capture's scenery walk too
    # whom the 3D view's Sun mode offers "Relit" to: its photos' colours with their own sun and shade taken out
    # (delight.py), made on a machine with a GPU the first time it's picked for a mesh: off | editors | all
    "viewer.relit": "off",
    # each new mesh made here with at least this many faces has its textures packed tighter (texrepack.py), on machines
    # that connect here: about a quarter less of a phone's graphics memory on the biggest, and grouped by place, which
    # tiles need (tiles.py: phones load every face of what's in view); 0: none. 300k since Dec 5, 2026 (was 2M)
    "viewer.repack_faces": 300_000,
    "youtube.via": "volunteers_when_refused",   # here | volunteers_when_refused | volunteers (never here: a cloud server)
    "youtube.wide_retry": True,    # a climb's search that finds nothing of it is followed by one without its area's name
    "youtube.research": False,     # every climb searched by an older youtube.SEARCH_METHOD is searched again, at low priority
    # the most the data may take, in GB (0: no limit): over it, volunteers and areas wait for room (DATA_CAP_GB starts it)
    "users.quota_mb": 4000.0,              # what an account may hold at once of what it added that isn't approved yet
    "storage.cap_gb": 0.0,
    # notify (notify.py) when less than this % of the cap is left, as about 5 climbs' or boulders' worth at 60 GB, or this
    # many GB if set (0: the %)
    "storage.warn_percent": 0.5,
    "storage.warn_gb": 0.0,
    # the same for what the data has on the public server's system disk (folders of it mounted from there, its debug
    # files and texture tests' sets): its own cap, in GB (0: no limit, only storage.system_floor_gb kept free there),
    # and the room left under it that's told of (0: storage.warn_percent of it)
    "storage.system_cap_gb": 0.0,
    "storage.system_warn_gb": 0.0,
    # under this much free on a disk part of the data is mounted from (the system disk), volunteers and areas wait, as at
    # a cap, whatever the cap: room for Docker's images (a deploy's new one beside the old), the logs, and jobs' files
    # that come between measurings (OTHER_DISK_FLOOR_GB starts it)
    "storage.system_floor_gb": 15.0,
    # above this % of the cap, what the backup holds and isn't in use is offloaded to it (offload.py), down to it (0: never)
    "storage.offload_percent": 70.0,
    # areas stopped this many days or more stop counting as in play: their climbs' photos and videos may be offloaded,
    # and are asked back when the area is resumed (off: a stopped area's data stays here)
    "storage.offload_stopped": True,
    "storage.stopped_days": 1.0,
    # an area's climbs that share a boulder with others it lists: harvested, and meshed together as their boulder
    # ("boulders"), or each meshed on its own ("climbs")
    "areas.meshes": "boulders",
    # how the off-topic photo filter matches a search photo against the climb's own (relevance.py): brute force (the
    # original) or FLANN's approximate nearest neighbours (faster)
    "relevance.matcher": "brute",
    # filter a harvest's photos on a machine that connects here when one with a new enough script is in touch (they take
    # it before meshing), rather than on this server; here if none takes it within 3 minutes, or it fails
    "relevance.machines": True,
    "mesh.texture_every_second": True,     # a mesh is textured from every second photo (meshopts.py's texture_every)
    # which of COLMAP's mappers places a mesh's cameras (meshopts.py's method): "incremental" or "global", both COLMAP
    # 4.2.1's since Nov 20 (global: 6-14 times faster, the default Nov 15-17, but it misplaced groups of cameras in many
    # meshes: experiments/mapper/global-mapper-issues.md); every other step is the same
    "mesh.mapper": "incremental",
    # find beta in each new mesh with video frames placed in it, while its videos are still in the cache; and delete
    # cached videos none of whose frames is placed in any mesh, once the climbs that used them are settled
    "beta.auto": True,
    # at most this many meshes' beta found at once, on as many machines that connect here and take beta (one, here)
    "beta.parallel": 3,
    # minutes of each video that beta looks through at most (beta.MAX_SECONDS): past its first 150 s only where
    # someone is on the rock, dozing through the rest, so a send late in a long video is found. For beta found from now on
    "beta.minutes": 30,
    # look again at the videos whose beta was found as videos were looked at before (the largest person followed, their
    # first 300 s), behind every mesh that has none yet: those in the backup asked back as the disk has room
    # (server.beta_again_step())
    "beta.again": True,
    # and with it, those found before Dec 5, 2026 whose climber's hands or feet met the rock behind them, metres from
    # where they were (people in front of the rock taken for the climber: beta.behind()), for as long as a hold takes:
    # 771 videos of 280 meshes then, ~270k frames (beta.mark_behind())
    "beta.again_behind": False,
    # and with it, those whose beta older code found (codestamp "found"), after the others: ~2,370 videos of 457 meshes on
    # Dec 6, 2026, ~660k frames
    "beta.again_old": False,
    # what a video's beta is called in the lists of beta, copies of it and replicas: "uploader" (an editor's name for it,
    # else its channel's, as the climber's often is) or "title" (the video's), each falling back to the other
    "beta.names": "uploader",
    # work out which way each mesh faces from the skyline in its photos (skyline.py), where distant mountains show;
    # elsewhere it stops at its place's horizon, in about a second
    "facing.skyline": True,
    # a boulder's mesh is one boulder (pooled_summary()) only if each of its climbs with photos of its own has at least
    # this % of them placed in it, and at least one (0: one is enough)
    "boulders.placed_percent": 0.0,
    # after each boulder's mesh, mesh apart each scene of what it left out that's tied to it (keep_rest()); off, a
    # boulder's mesh only records them (rest.json). Never what a mesh from before ties left out, which isn't checked
    "boulders.rest_auto": True,
    # clients that register themselves (registration.py): provisional until approved here or from a phone. Volunteers
    # fetching videos: their limits (the script's own are 15 an hour, 200 a day; searches have their own), and while provisional, whether they
    # get work and how much. Machines meshing: whether provisional ones get work (then what they make waits for approval).
    # a boulder (or a climb) whose YouTube videos volunteers are still fetching isn't meshed until they've come (or failed
    # for good), however long that takes; held longer than videos.hold_alert_hours, it's said on the phone (0: never),
    # and again at 3, 6 and 12 times that, then every 12 times more (2, 6, 12, 24, 48 h...). Videos that come after a
    # boulder's or pool's mesh: it's made again with them once nothing more is coming for its climbs
    "videos.hold_alert_hours": 2.0,
    "volunteers.per_hour": 15,
    "volunteers.per_day": 200,
    # which yt-dlp volunteers' scripts run: its nightly builds, which follow YouTube's changes days or weeks before a
    # release does, or stable to roll back (scripts switch at their next ask for work)
    "volunteers.yt_dlp": "nightly",
    "volunteers.provisional_work": True,
    "volunteers.provisional_per_hour": 3,
    "volunteers.provisional_per_day": 10,
    # the share of volunteers' videos checked against YouTube's storyboards by a trusted volunteer (volunteers.RULES):
    # of those not trusted, and of trusted ones; and whether a checker may ask YouTube's player for a storyboard itself
    "volunteers.check_new": 1.0,
    "volunteers.check_trusted": 0.2,
    "volunteers.check_fresh": True,
    "machines.provisional_work": False,
    "registration.per_address_day": 5,     # registrations a day from one address, of each kind
    "registration.max_waiting": 30,        # provisional ones waiting at once, of each kind; more must wait
    # notifications on a phone through ntfy (notify.py): the server, and the topics, which are made on the admin page
    "notify.enabled": False,
    "notify.server": "https://ntfy.sh",
    "notify.topic": "",
    "notify.reply_topic": "",
    "notify.restarts": True,        # when the server is back up after a restart
    "notify.downloads": True,       # when someone downloads the worker or volunteer script, roughly from where
    "notify.mesh_sprees": True,     # when one address fetches many meshes' files in an hour (mesh_fetched()), from where
    "notify.feedback": True,        # when a visitor leaves a comment or bug report on the "?" tab (feedback.py)
    "notify.site_health": True,     # each morning: how the site went for visitors the day before (sitehealth.py)
    # whose names the public leaderboard shows (leaderboard()): those who registered since the scripts said it would
    # ("new"), everyone's ("all"), or no one's ("none"); the rest as anonymous
    "leaderboard.names": "new",
}
CHOICES = {"compute.provider": ("none", "ssh", "aws", "pull"), "site.textures": ("all", "permitted", "none"),
           "site.sources": ("all", "link", "permitted"), "youtube.via": ("here", "volunteers_when_refused", "volunteers"),
           "volunteers.yt_dlp": ("nightly", "stable"),
           "areas.meshes": ("boulders", "climbs"), "mesh.mapper": ("global", "incremental"), "relevance.matcher": ("brute", "flann"), "leaderboard.names": ("new", "all", "none"),
           "beta.names": ("uploader", "title"), "viewer.relit": ("off", "editors", "all")}
LIMITS = {"users.quota_mb": (0, 1_000_000), "site.map_km": (0.05, 2000), "gyms.radius_m": (20, 5000), "boulders.placed_percent": (0, 100), "beta.parallel": (1, 16), "beta.minutes": (1, 600), "viewer.preview_faces": (0, 5_000_000), "viewer.splat_clear_ground": (0, 10), "viewer.splat_min_psnr": (0, 50), "viewer.repack_faces": (0, 100_000_000), "storage.cap_gb": (0, 100000), "storage.warn_percent": (0, 50), "storage.warn_gb": (0, 100000), "storage.system_cap_gb": (0, 100000), "storage.system_warn_gb": (0, 100000), "storage.system_floor_gb": (1, 100000), "storage.offload_percent": (0, 100), "storage.stopped_days": (0, 365), "compute.local_workers": (0, 4), "compute.processing_cores": (1, os.cpu_count() or 1), "compute.remote_workers": (0, 16), "compute.idle_minutes": (1, 240),
          "compute.aws.volume_gb": (30, 2000), "compute.aws.max_machines": (1, 64), "compute.aws.quota_standard_spot": (0, 100_000),
          "compute.aws.quota_standard_ondemand": (0, 100_000), "compute.aws.quota_g_spot": (0, 100_000), "compute.vast.max_price": (0.01, 20), "compute.vast.min_gpu_gb": (8, 200),
          "compute.vast.min_ram_gb": (8, 2000), "compute.vast.min_reliability": (0, 1), "compute.vast.min_down_mbps": (0, 100000),
          "compute.vast.disk_gb": (40, 2000), "compute.vast.max_machines": (1, 64), "compute.vast.max_gb_price": (0, 1), "volunteers.per_hour": (1, 15), "volunteers.per_day": (1, 200),
          "volunteers.provisional_per_hour": (1, 15), "volunteers.provisional_per_day": (1, 200),
          "volunteers.check_new": (0, 1), "volunteers.check_trusted": (0, 1),
          "registration.per_address_day": (1, 100), "registration.max_waiting": (1, 1000),
          "videos.hold_alert_hours": (0, 240)}
for _key in ("site.textures", "site.sources", "youtube.via"):    # a public copy's starting points, from its .env
    _given = os.environ.get(_key.replace(".", "_").upper(), "").strip()
    if _given in CHOICES[_key]:
        DEFAULTS[_key] = _given
    elif _given:
        print(f"{_key.replace('.', '_').upper()}={_given} ignored: one of {', '.join(CHOICES[_key])}", flush=True)
try:
    DEFAULTS["storage.cap_gb"] = max(0.0, float(os.environ.get("DATA_CAP_GB") or 0))
except ValueError:
    print(f"DATA_CAP_GB={os.environ['DATA_CAP_GB']} ignored: a number of GB", flush=True)
try:
    DEFAULTS["storage.system_floor_gb"] = max(1.0, float(os.environ.get("OTHER_DISK_FLOOR_GB") or 15))
except ValueError:
    print(f"OTHER_DISK_FLOOR_GB={os.environ['OTHER_DISK_FLOOR_GB']} ignored: a number of GB", flush=True)
DONATE_URL = re.compile(r"https://[^\s\"'<>\\]{4,300}")      # a link a page can show: https only, nothing that ends an attribute
if DONATE_URL.fullmatch(os.environ.get("DONATE_URL", "").strip()):
    DEFAULTS["site.donate_url"] = os.environ["DONATE_URL"].strip()
elif os.environ.get("DONATE_URL", "").strip():
    print("DONATE_URL ignored: an https:// address", flush=True)
SECRETS = ("aws.access_key_id", "aws.secret_access_key", "ssh.private_key", "vast.api_key", "cloudflare.api_token")
SECRETS_FILE = "secrets.json"
_lock = threading.Lock()


def env_name(secret: str) -> str:
    """The environment variable a credential can be given by instead: aws.access_key_id is AWS_ACCESS_KEY_ID."""
    return secret.replace(".", "_").upper()


class Settings:
    """Settings in a database, with credentials alongside it."""

    def __init__(self, db_path: Path, data_dir: Path):
        self.db_path, self.data_dir = Path(db_path), Path(data_dir)
        self._local = threading.local()
        with self._db() as con:
            con.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")

    def _db(self):
        return dbconn.connect(self.db_path, timeout=30)

    @contextlib.contextmanager
    def snapshot(self):
        """Within it, this thread's get() answers from one reading of them all: for work asking the same few settings
        for each of hundreds of things (each get() otherwise opens the database: 1.4 of /api/meshes' 3 CPU-s, Nov 2026)."""
        outer = getattr(self._local, "all", None)
        self._local.all = outer if outer is not None else self.all()
        try:
            yield
        finally:
            self._local.all = outer

    def get(self, key: str):
        if key not in DEFAULTS:
            raise KeyError(key)
        held = getattr(self._local, "all", None)
        if held is not None:
            return held[key]
        with dbconn.reading(self.db_path) as con:
            rows = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchall()
        return json.loads(rows[0][0]) if rows else DEFAULTS[key]

    def all(self) -> dict:
        with dbconn.reading(self.db_path) as con:
            stored = {k: json.loads(v) for k, v in con.execute("SELECT key, value FROM settings").fetchall()}
        return {k: stored.get(k, v) for k, v in DEFAULTS.items()}

    def update(self, changes: dict) -> dict:
        """Check and save some settings.

        Raises:
            ValueError: for an unknown setting or a value it can't take; nothing is saved then.
        """
        clean = {}
        for k, v in changes.items():
            if k not in DEFAULTS:
                raise ValueError(f"no setting {k}")
            want = type(DEFAULTS[k])
            if want is bool:
                if not isinstance(v, bool):
                    raise ValueError(f"{k} is true or false")
            elif want is float:
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    raise ValueError(f"{k} is a number")
                v = float(v)
                lo, hi = LIMITS.get(k, (0, 10 ** 9))
                if not lo <= v <= hi:
                    raise ValueError(f"{k} is from {lo} to {hi}")
            elif want is int:
                if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v:
                    raise ValueError(f"{k} is a whole number")
                v = int(v)
                lo, hi = LIMITS.get(k, (0, 10 ** 9))
                if not lo <= v <= hi:
                    raise ValueError(f"{k} is from {lo} to {hi}")
            elif want is list:
                if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                    raise ValueError(f"{k} is a list of text")
                v = [x.strip() for x in v if x.strip()]
            elif not isinstance(v, str):
                raise ValueError(f"{k} is text")
            else:
                v = v.strip()
            if k in CHOICES and v not in CHOICES[k]:
                raise ValueError(f"{k} is one of {', '.join(CHOICES[k])}")
            if k == "notify.server" and not (v.startswith("https://") and len(v) > 8 and " " not in v):
                raise ValueError("notify.server is an https:// address, such as https://ntfy.sh")
            if k in ("notify.topic", "notify.reply_topic") and v and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v):
                raise ValueError(f"{k} is up to 64 letters, digits, - and _")
            if k == "apps.testflight_url" and v and not re.fullmatch(r"https://testflight\.apple\.com/join/[A-Za-z0-9]{4,40}", v):
                raise ValueError("apps.testflight_url is a TestFlight public link, https://testflight.apple.com/join/…, or empty")
            if k == "site.donate_url" and v and not DONATE_URL.fullmatch(v):
                raise ValueError("site.donate_url is an https:// address, or empty for no Donate button")
            clean[k] = v
        with self._db() as con:
            con.executemany("INSERT OR REPLACE INTO settings VALUES(?,?)", [(k, json.dumps(v)) for k, v in clean.items()])
        return self.all()

    # -------------------------------------------------------------- credentials
    def _fernet(self):
        key = os.environ.get("BOULDERMESH_SECRETS_KEY")
        if not key:
            return None
        from cryptography.fernet import Fernet
        return Fernet(key.encode())

    def can_store_secrets(self) -> bool:
        try:
            return self._fernet() is not None
        except Exception:
            return False

    def _read_secrets(self) -> dict:
        path = self.data_dir / SECRETS_FILE
        if not path.exists():
            return {}
        f = self._fernet()
        if f is None:
            raise RuntimeError("credentials are saved, but BOULDERMESH_SECRETS_KEY isn't set to decrypt them")
        try:
            return json.loads(f.decrypt(path.read_bytes()).decode())
        except Exception:
            raise RuntimeError("the saved credentials can't be decrypted: is BOULDERMESH_SECRETS_KEY the key they were saved with?") from None

    def secret(self, name: str) -> str | None:
        """A credential: the saved one, or else its environment variable (env_name)."""
        if name not in SECRETS:
            raise KeyError(name)
        try:
            saved = self._read_secrets().get(name)
        except RuntimeError:
            saved = None
        return saved or os.environ.get(env_name(name))

    def set_secrets(self, values: dict) -> dict:
        """Save credentials, encrypted; an empty value removes one.

        Raises:
            RuntimeError: without BOULDERMESH_SECRETS_KEY to encrypt them with.
            ValueError: for an unknown credential.
        """
        f = self._fernet()
        if f is None:
            raise RuntimeError("set BOULDERMESH_SECRETS_KEY (outside the data directory) to save credentials here, "
                               "or give them as environment variables")
        for k in values:
            if k not in SECRETS:
                raise ValueError(f"no credential {k}")
        with _lock:
            current = self._read_secrets()
            for k, v in values.items():
                if v:
                    current[k] = str(v)
                else:
                    current.pop(k, None)
            path = self.data_dir / SECRETS_FILE
            tmp = path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(f.encrypt(json.dumps(current).encode()))
            os.replace(tmp, path)
        return self.secrets_status()

    def secrets_status(self) -> dict:
        """Which credentials are set, and where from, never their values."""
        try:
            saved = self._read_secrets()
            error = None
        except Exception as e:
            saved, error = {}, str(e)
        out = {}
        for name in SECRETS:
            out[name] = "saved" if saved.get(name) else ("environment" if os.environ.get(env_name(name)) else None)
        return {"credentials": out, "can_save": self.can_store_secrets(), "error": error}
