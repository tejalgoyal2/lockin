"""Thin network clients so everything else is testable with fixtures."""
import subprocess
import threading
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import requests

USER_AGENT = "lockin-job-scanner/0.1 (+https://github.com/tejalgoyal2/lockin)"
# What a normal desktop browser sends. Used only as a second attempt after an ATS answered 403
# (Workday), never for the first request and never through a proxy or scraping service.
BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0.0.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}


def http_get(url: str, *, retries: int = 4, timeout: int = 120, **kwargs) -> requests.Response:
    """GET with a descriptive User-Agent, exponential backoff, and Retry-After on 429.

    4xx other than 429 is not retried (the answer will not change).
    """
    delay = 2.0
    headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, headers=headers, timeout=timeout, **kwargs)
            if resp.status_code == 429 and attempt < retries:
                time.sleep(float(resp.headers.get("Retry-After", delay)))
                continue
            resp.raise_for_status()
            return resp
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 0
            if (400 <= status < 500 and status != 429) or attempt == retries:
                raise
        except requests.exceptions.ProxyError:
            raise  # the egress proxy refused the host (network policy): retrying cannot help
        except requests.RequestException:
            if attempt == retries:
                raise
        time.sleep(delay)
        delay *= 2
    raise AssertionError("unreachable")


_WAIT_MAX = 120.0          # longest a 429's Retry-After is honoured; a longer ask fails the request


def _retry_after(resp, attempt: int) -> float:
    """Seconds to wait after a 429: the server's Retry-After when it gives one, else 15 s doubled per try (30 s, 60 s ..."""
    try:
        return min(_WAIT_MAX, float(resp.headers.get("Retry-After")))
    except (TypeError, ValueError):
        return min(_WAIT_MAX, 15.0 * 2 ** attempt)


class PoliteClient:
    """Rate-limited JSON/text client for ATS endpoints.

    Requests are paced per lane. A lane is one host, except for the hosts that share a rate limit: every tenant on
    `*.myworkdayjobs.com` sits behind one Workday edge that counts requests per client address, so `group_delays`
    puts all of them in one lane ("myworkdayjobs.com": 1.0 = one request a second to Workday in all). A 429 waits as
    long as the server asks (Retry-After), so the scan slows down instead of failing. Thread-safe: callers may fan out
    across a thread pool; requests in one lane still go one at a time.
    """

    def __init__(self, delay: float = 0.3, per_ats: int = 5, retries: int = 3, timeout: int = 30,
                 host_delays: dict[str, float] | None = None, group_delays: dict[str, float] | None = None):
        self.delay, self.retries, self.timeout = delay, retries, timeout
        self.host_delays = host_delays or {}       # a host that asks for more
        self.group_delays = group_delays or {}     # a domain suffix whose hosts share one lane and its delay
        self._ats_sem: dict[str, threading.BoundedSemaphore] = defaultdict(
            lambda: threading.BoundedSemaphore(per_ats))
        self._lane_lock: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._lane_last: dict[str, float] = {}
        self._guard = threading.Lock()
        self._sessions: dict[str, requests.Session] = {}

    def lane(self, host: str) -> str:
        return next((g for g in self.group_delays if host == g or host.endswith("." + g)), host)

    def _slots(self, ats: str, host: str):
        lane = self.lane(host)
        with self._guard:
            return self._ats_sem[ats], self._lane_lock[lane], lane

    def _pace(self, lane: str) -> None:
        gap = self.group_delays.get(lane, self.host_delays.get(lane, self.delay))
        wait = gap - (time.monotonic() - self._lane_last.get(lane, 0.0))
        if wait > 0:
            time.sleep(wait)

    def _send(self, send, lane: str):
        """Run `send()` (one HTTP request), waiting out 429s; return the 2xx response or raise requests.HTTPError."""
        for attempt in range(self.retries + 1):
            self._pace(lane)
            try:
                resp = send()
            except requests.RequestException:
                self._lane_last[lane] = time.monotonic()
                if attempt == self.retries:
                    raise
                time.sleep(2.0 * 2 ** attempt)
                continue
            self._lane_last[lane] = time.monotonic()
            if resp.status_code == 429 and attempt < self.retries:
                time.sleep(_retry_after(resp, attempt))
                continue
            if resp.status_code >= 500 and attempt < self.retries:
                time.sleep(2.0 * 2 ** attempt)
                continue
            resp.raise_for_status()
            return resp
        raise AssertionError("unreachable")

    def get(self, url: str, ats: str, **kwargs) -> requests.Response:
        host = urlsplit(url).netloc
        sem, lock, lane = self._slots(ats, host)
        headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
        with sem, lock:
            return self._send(lambda: requests.get(url, headers=headers, timeout=self.timeout, **kwargs), lane)

    def get_json(self, url: str, ats: str, **kwargs):
        return self.get(url, ats, **kwargs).json()

    def post_json(self, url: str, ats: str, json=None):
        """POST a JSON body and return the JSON answer (Workday's job search). Same pacing and 429 handling as `get`."""
        host = urlsplit(url).netloc
        sem, lock, lane = self._slots(ats, host)
        with sem, lock:
            return self._send(lambda: requests.post(url, json=json, timeout=self.timeout, headers={
                "User-Agent": USER_AGENT, "Accept": "application/json"}), lane).json()

    def get_json_browser(self, url: str, ats: str, home: str):
        """Second attempt for a URL that answered 403: browser-like headers (Origin / Referer = the
        tenant's career site) and a first GET of that site to pick up its cookies. One cookie jar per host.
        Raises requests.HTTPError like `get_json` when the answer is still not 2xx."""
        host = urlsplit(url).netloc
        sem, lock, lane = self._slots(ats, host)
        with sem, lock:
            sess = self._sessions.get(host)
            if sess is None:
                sess = self._sessions[host] = requests.Session()
                sess.headers.update(BROWSER_HEADERS)
                try:
                    self._pace(lane)
                    sess.get(home, timeout=self.timeout, headers={
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Upgrade-Insecure-Requests": "1"})
                except requests.RequestException:
                    pass                                  # cookies are a best effort
                finally:
                    self._lane_last[lane] = time.monotonic()
            return self._send(lambda: sess.get(url, timeout=self.timeout, headers={
                "Accept": "application/json, text/plain, */*", "Origin": f"https://{host}", "Referer": home}), lane).json()


def client_from_config(jd_cfg: dict) -> PoliteClient:
    """The one way the CLI builds a client: pacing, per-ATS limit and the hosts that ask for slower requests."""
    return PoliteClient(delay=jd_cfg["request_delay"], per_ats=jd_cfg["max_per_ats"],
                        host_delays=jd_cfg.get("host_delays"), group_delays=jd_cfg.get("group_delays"))


def sync_git_repo(url: str, dest: Path) -> None:
    """Shallow clone `url` into `dest`, or fast-forward an existing shallow clone."""
    if (dest / ".git").is_dir():
        subprocess.run(["git", "-C", str(dest), "fetch", "--depth", "1", "-q", "origin"], check=True)
        subprocess.run(["git", "-C", str(dest), "reset", "--hard", "-q", "FETCH_HEAD"], check=True)
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--depth", "1", "-q", url, str(dest)], check=True)
