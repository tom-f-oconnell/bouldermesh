"""Shared types and a polite HTTP client (stdlib only).

The client:
  * caches every response on disk (DATA_DIR/cache/http, default TTL 30 days)
  * rate-limits per host (default one request per 3 s, or robots.txt Crawl-delay if longer)
  * honours robots.txt Disallow rules for the configured user agent, except on documented
    APIs (obey_robots=False), where those rules only address crawlers
  * never retries aggressively (one retry on 5xx / 429 / connection reset, after any Retry-After)
  * fetches only http(s) URLs, and none from private, loopback or link-local addresses (this server, a cloud
    machine's metadata service), as the URLs come from pages and search results anyone could put one in;
    HTTP_ALLOW_PRIVATE=1 lifts that, for tests
"""
from __future__ import annotations

import dataclasses
import hashlib
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import diagnostics

USER_AGENT = os.environ.get(
    "BOULDERMESH_UA",
    "BoulderMesh/0.2 (personal photogrammetry prototype; contact: set BOULDERMESH_UA env var)")
CACHE_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[2] / "data")) / "cache" / "http"
KEPT_DIR = CACHE_DIR.parent / "http-kept"     # responses kept for good (photos): never expire, nor pruned for room
CACHE_TTL = int(os.environ.get("HTTP_CACHE_TTL", str(30 * 86400)))
MIN_INTERVAL = float(os.environ.get("HTTP_MIN_INTERVAL", "3.0"))  # seconds between requests to one host
SHARED_GAP = 10.0   # hosts asking for this long between requests or longer are kept to it across processes too


def shared_slot(host: str, slot: float, gap: float) -> float:
    """The time a request to host may go, no earlier than slot, nor than gap after the last one any process sharing this
    cache reserved: a test copy of the server, run beside the one it was copied from, comes from the same address.
    Only for hosts that ask for a long gap (Mountain Project's Crawl-delay), and only where the cache can be written."""
    if gap < SHARED_GAP:
        return slot
    try:
        import fcntl
        d = CACHE_DIR.parent / "throttle"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / re.sub(r"[^A-Za-z0-9.-]", "_", host), "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            try:
                slot = max(slot, float(f.read().strip() or 0) + gap)
            except ValueError:
                pass
            f.seek(0)
            f.truncate()
            f.write(f"{slot:.3f}")
    except OSError:
        pass
    return slot
RESPECT_ROBOTS = os.environ.get("HTTP_IGNORE_ROBOTS", "0") != "1"
ALLOW_PRIVATE = os.environ.get("HTTP_ALLOW_PRIVATE", "0") == "1"


# ------------------------------------------------------------------ types
@dataclass
class Media:
    url: str                      # direct file URL (image or video page)
    kind: str = "image"           # image | video
    page: str | None = None       # human page the media came from
    title: str | None = None
    credit: str | None = None     # photographer / uploader
    license: str | None = None    # e.g. "CC BY-SA 4.0", "all rights reserved (Mountain Project user)"
    width: int | None = None
    height: int | None = None
    source: str | None = None     # adapter name
    start: float | None = None    # for a video: the moment its link points to, in seconds (a send within a long film)
    climber: str | None = None    # for a video: who climbs in it, where its page says (climbing-history.org's ascents)

    def to_dict(self):
        return dataclasses.asdict(self)


@dataclass
class Climb:
    source: str                   # mountainproject | openbeta | kaya | manual
    source_id: str                # id/uuid on that source
    url: str
    name: str
    kind: str = "boulder"         # boulder | route | area
    grade: str | None = None      # display grade, e.g. "V8 7B" or "5.10a"
    grades: dict = field(default_factory=dict)   # {vscale:, font:, yds:, ...}
    fa: str | None = None
    rating: float | None = None   # avg stars
    votes: int | None = None
    lat: float | None = None
    lng: float | None = None
    coord_source: str | None = None   # route | area | parent-area | manual | none
    elevation_m: float | None = None
    area_path: list[str] = field(default_factory=list)   # ["California", ..., "Big Columbia Boulder"]
    area_urls: list[str] = field(default_factory=list)
    boulder_name: str | None = None   # best guess at the rock this problem is on
    description: str | None = None
    location: str | None = None
    protection: str | None = None
    images: list[Media] = field(default_factory=list)
    videos: list[Media] = field(default_factory=list)
    cross_refs: dict = field(default_factory=dict)   # {"mp_id": "...", "openbeta_uuid": "..."}
    fetched_at: float = field(default_factory=time.time)
    raw: dict = field(default_factory=dict)          # adapter-specific leftovers
    search_place: str | None = None   # the climbing area its YouTube search names (youtube.place()), if it is in one
    boulder_mates: list[str] = field(default_factory=list)   # the names of the other climbs on its boulder (youtube.matches())

    def to_dict(self) -> dict:
        d = dataclasses.asdict(self)
        return d

    @staticmethod
    def from_dict(d: dict) -> "Climb":
        d = dict(d)
        fields = {f.name for f in dataclasses.fields(Media)}     # a record kept by a newer version may have more
        for key in ("images", "videos"):
            d[key] = [Media(**{k: v for k, v in m.items() if k in fields}) for m in d.get(key, [])]
        known = {f.name for f in dataclasses.fields(Climb)}
        return Climb(**{k: v for k, v in d.items() if k in known})

    def guess_boulder_name(self) -> str | None:
        """Boulder problems live in an 'area' that is usually the boulder itself."""
        if self.boulder_name:
            return self.boulder_name
        if self.kind != "boulder":
            return None
        for name in reversed(self.area_path):
            if re.search(r"\b(boulder|block|bloc|rock|stone|egg|slab|cube)\b", name, re.I):
                return name
        return self.area_path[-1] if self.area_path else None


# ------------------------------------------------------------------ HTTP
class HttpError(RuntimeError):
    def __init__(self, url, status, msg=""):
        super().__init__(f"HTTP {status} for {url} {msg}".strip())
        self.status = status
        self.url = url


class ApiError(RuntimeError):
    """An API reported a failure in the body of a 200 response."""


def check_destination(url: str) -> None:
    """Refuse a URL that isn't http(s), or whose host is at a private, loopback or link-local address, unless
    ALLOW_PRIVATE. A host that doesn't resolve is left for the request itself to report.

    Raises:
        HttpError: for a refused URL, with status 0.
    """
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https"):
        raise HttpError(url, 0, "(only http and https URLs are fetched)")
    if ALLOW_PRIVATE or not u.hostname:
        return
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(u.hostname, None)}
    except socket.gaierror:
        return
    for a in addresses:
        if not ipaddress.ip_address(a.split("%")[0]).is_global:
            raise HttpError(url, 0, f"(refused: {u.hostname} is at {a}, which isn't a public address)")


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Redirects are fetched only where a URL could have been fetched directly."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_destination(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


urllib.request.install_opener(urllib.request.build_opener(_CheckedRedirects))    # what urlopen uses from here on


class Cancelled(BaseException):
    """The running job was stopped. Not an Exception, so that the many "a failure here only costs
    this one source" handlers let it through."""


class JobControl:
    """Lets another thread stop the job on the worker thread, including any tool it's running."""

    def __init__(self):
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self.low_priority = False

    def begin(self, low_priority: bool = False) -> None:
        """Start a new job.

        Args:
            low_priority: run its tools under nice, for unattended work on a shared machine.
        """
        self._stop.clear()
        self.low_priority = low_priority

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            if self._proc:
                self._proc.kill()

    def check(self) -> None:
        if self._stop.is_set():
            raise Cancelled()

    def popen(self, cmd: list[str], **kw) -> subprocess.Popen:
        with self._lock:
            self.check()
            self._proc = subprocess.Popen(["nice", "-n", "10", *cmd] if self.low_priority else cmd, env=diagnostics.tool_env(), **kw)
            return self._proc

    def run(self, cmd: list[str], timeout: float | None = None, **kw):
        """Like subprocess.run(cmd, check=True), but stoppable.

        Returns:
            What it printed, if stdout was a pipe.
        """
        proc = self.popen(cmd, **kw)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        self.check()
        if proc.returncode:
            raise diagnostics.ToolFailed(cmd[0], proc.returncode, detail=diagnostics.last_line(err))
        return out


_shared_control = JobControl()
_thread_control = threading.local()


def use_control(control: JobControl | None) -> None:
    """Give the calling thread its own JobControl, as each worker has, or None for the shared one."""
    _thread_control.control = control


def current_control() -> JobControl | None:
    """The calling thread's JobControl, for another thread doing part of the same job (use_control())."""
    return getattr(_thread_control, "control", None)


class _CurrentControl:
    """jobctl: the JobControl of the thread using it, so that stopping one worker's job leaves the
    others alone. Threads that haven't been given one (requests, the first worker) share one."""

    def __getattr__(self, name):
        return getattr(getattr(_thread_control, "control", None) or _shared_control, name)


jobctl = _CurrentControl()


class _Http:
    def __init__(self):
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    # -- robots -----------------------------------------------------------
    def _robots_for(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        if not RESPECT_ROBOTS:
            return None
        u = urllib.parse.urlparse(url)
        host = u.netloc
        rp = self._robots.get(host, "unset")
        if rp == "unset":
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(f"{u.scheme}://{host}/robots.txt", headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=15) as r:
                    rp.parse(r.read().decode("utf-8", "replace").splitlines())
            except Exception:
                rp = None  # unreachable robots.txt -> assume allowed
            self._robots[host] = rp
        return rp

    def allowed(self, url: str) -> bool:
        rp = self._robots_for(url)
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    # -- throttle ---------------------------------------------------------
    def interval(self, url: str) -> float:
        """Seconds between requests to url's host: HTTP_MIN_INTERVAL, or robots.txt
        Crawl-delay when that is longer (Mountain Project asks for 60)."""
        rp = self._robots_for(url)
        delay = rp.crawl_delay(USER_AGENT) if rp is not None else None
        return max(MIN_INTERVAL, float(delay or 0))

    def cached(self, url: str, keep: bool = False, ttl: float | None = None) -> bool:
        """Whether a GET of url would be answered from the cache (kept for good with keep, else within ttl)."""
        cp = self._cache_path(url, kept=keep)
        if keep and not cp.exists():
            cp = self._cache_path(url)      # cached before it was kept: get() moves it
        ttl = CACHE_TTL if ttl is None else ttl
        return cp.exists() and (keep or time.time() - cp.stat().st_mtime < ttl)

    def slot_free(self, url: str) -> bool:
        """Whether a request to url's host would go now without waiting, nothing having reserved its next turn (as a
        request waiting for it has): for work done ahead, which takes only turns nothing else is waiting for."""
        host = urllib.parse.urlparse(url).netloc
        gap = self.interval(url)
        with self._lock:
            last = self._last.get(host, 0.0)
        if gap >= SHARED_GAP:
            try:
                last = max(last, float((CACHE_DIR.parent / "throttle" / re.sub(r"[^A-Za-z0-9.-]", "_", host)).read_text().strip() or 0))
            except (OSError, ValueError):
                pass
        return time.time() >= last + gap

    def _throttle(self, url: str):
        host = urllib.parse.urlparse(url).netloc
        gap = self.interval(url)
        # reserve the next slot for this host, but sleep outside the lock so other hosts aren't held up
        with self._lock:
            slot = shared_slot(host, max(time.time(), self._last.get(host, 0) + gap), gap)
            self._last[host] = slot
        time.sleep(max(0.0, slot - time.time()))

    # -- cache ------------------------------------------------------------
    @staticmethod
    def _cache_path(url: str, data: bytes | None = None, kept: bool = False) -> Path:
        key = url + ("|" + hashlib.sha1(data).hexdigest() if data else "")
        h = hashlib.sha1(key.encode()).hexdigest()
        return (KEPT_DIR if kept else CACHE_DIR) / h[:2] / h

    def get(self, url: str, headers: dict | None = None, data: bytes | None = None, ttl: float = CACHE_TTL,
            use_cache: bool = True, binary: bool = False, obey_robots: bool = True, keep: bool = False) -> bytes:
        """GET (or POST when data is given). Returns body bytes. Cached by (url, data); with keep, for good, in
        KEPT_DIR (ttl unused), as for photos: the sites aren't asked for them again (one cached before keep is moved there)."""
        cp = self._cache_path(url, data, kept=keep)
        if keep and use_cache and not cp.exists():
            old = self._cache_path(url, data)
            if old.exists():
                cp.parent.mkdir(parents=True, exist_ok=True)
                old.replace(cp)
        if use_cache and cp.exists() and (keep or time.time() - cp.stat().st_mtime < ttl):
            return cp.read_bytes()
        check_destination(url)
        if obey_robots and not self.allowed(url):
            raise HttpError(url, 403, "(disallowed by robots.txt)")
        hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.8"}
        hdrs.update(headers or {})
        for attempt in (1, 2):
            self._throttle(url)
            req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if data else "GET")
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = r.read()
                break
            except urllib.error.HTTPError as e:
                if (e.code >= 500 or e.code == 429) and attempt == 1:
                    wait = e.headers.get("Retry-After") or ""
                    time.sleep(min(int(wait), 120) if wait.isdigit() else 5)
                    continue
                raise HttpError(url, e.code, e.reason) from None
            except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                if attempt == 1:
                    time.sleep(5)
                    continue
                raise HttpError(url, 0, str(e)) from None
        if use_cache:
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_bytes(body)
        return body

    def get_text(self, url: str, **kw) -> str:
        return self.get(url, **kw).decode("utf-8", "replace")

    def get_json(self, url: str, payload: Any = None, headers: dict | None = None, error=None, **kw) -> Any:
        """error(response) -> message or None, for APIs that report failures in a 200 response:
        raises ApiError and keeps the (often transient) failure out of the cache."""
        hdrs = {"Accept": "application/json"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        res = json.loads(self.get(url, headers=hdrs, data=data, **kw))
        msg = error(res) if error else None
        if msg:
            self._cache_path(url, data).unlink(missing_ok=True)
            raise ApiError(msg)
        return res


http = _Http()


# ------------------------------------------------------------------ text utils
_WS = re.compile(r"\s+")


def clean(s: str | None) -> str | None:
    if s is None:
        return None
    s = _WS.sub(" ", s).strip()
    return s or None


def parse_latlng(text: str | None) -> tuple[float, float] | None:
    if not text:
        return None
    m = re.search(r"(-?\d{1,3}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)", text)
    if not m:
        return None
    lat, lng = float(m[1]), float(m[2])
    if abs(lat) > 90 or abs(lng) > 180:
        return None
    return lat, lng


YT_RE = re.compile(r"(?:https?://)?(?:www\.|m\.)?(?:youtube(?:-nocookie)?\.com/(?:watch\?[^\"'\s<]*v=|shorts/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})")
VIMEO_RE = re.compile(r"https?://(?:www\.)?vimeo\.com/(\d+)")
INSTA_RE = re.compile(r"https?://(?:www\.)?instagram\.com/(?:reel|p)/([A-Za-z0-9_-]+)")


def find_videos(text: str, source: str, page: str | None = None) -> list[Media]:
    seen, out = set(), []
    for m in YT_RE.finditer(text):
        vid = m[1]
        if vid not in seen:
            seen.add(vid)
            out.append(Media(url=f"https://www.youtube.com/watch?v={vid}", kind="video", page=page, source=source))
    for m in VIMEO_RE.finditer(text):
        if m[0] not in seen:
            seen.add(m[0])
            out.append(Media(url=m[0], kind="video", page=page, source=source))
    for m in INSTA_RE.finditer(text):
        if m[0] not in seen:
            seen.add(m[0])
            out.append(Media(url=m[0], kind="video", page=page, source=source))
    return out
