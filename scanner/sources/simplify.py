"""SimplifyJobs/New-Grad-Positions listings.json, the same project's internship list, and the new-grad lists that
copy its format (vanshb03/New-Grad-2027: every row a new-grad role, no category, links behind a go.vansh.nyc redirect)."""
import json
import re
import time
from collections.abc import Iterator
from pathlib import Path

import requests

from scanner.net import USER_AGENT, http_get
from scanner.normalize import clean_title, from_unix

# A row worth resolving: it names a Canadian place or remote work. The filters decide properly later; this only keeps
# the redirect lookups to the rows that could pass them.
_MAYBE_CANADA = re.compile(r"Canada|\b(?:ON|BC|AB|QC)\b|Toronto|Vancouver|Ottawa|Waterloo|Calgary|Montr|Remote", re.I)
_SHORT_LINK = re.compile(r"^https?://go\.vansh\.nyc/")
_LIST_PREFIX = re.compile(r"^New Grad(?: 20\d\d)?:\s*", re.I)      # "New Grad 2027: Software Engineer"


def fetch(cfg: dict, window_days: float = 30) -> list[dict]:
    rows = http_get(cfg["listings_url"]).json()
    if cfg.get("internships_url"):
        try:
            rows += [{**r, "_intern": True} for r in http_get(cfg["internships_url"]).json()]
        except Exception as exc:                 # the internship list failing must not cost the new-grad one
            print(f"  Simplify internships: not read ({type(exc).__name__})")
    for url in cfg.get("newgrad_lists") or []:
        try:
            extra = [{**r, "_newgrad_list": True} for r in http_get(url).json()]
        except Exception as exc:
            print(f"  new-grad list {url.split('/')[4]}: not read ({type(exc).__name__})")
            continue
        rows += resolve_links(extra, time.time() - window_days * 86400)
    return rows


def resolve_links(rows: list[dict], since: float) -> list[dict]:
    """Replace a list's go.vansh.nyc short link with the posting it redirects to (the employer's ATS, whose description
    the scan can read). Only recent, visible rows that might be Canadian are looked up; a link that does not resolve
    stays as it is."""
    for r in rows:
        if not (_SHORT_LINK.match(r.get("url") or "") and r.get("active") and r.get("is_visible")
                and (r.get("date_posted") or 0) >= since and _MAYBE_CANADA.search(" ".join(r.get("locations") or []))):
            continue
        try:
            resp = requests.head(r["url"], allow_redirects=False, timeout=15, headers={"User-Agent": USER_AGENT})
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("Location", "").startswith("http"):
                r["url"] = resp.headers["Location"]
        except requests.RequestException:
            pass
    return rows


def load_file(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def iter_raw(listings: list[dict]) -> Iterator[dict]:
    yield from listings


def is_listed(rec: dict, categories: list[str]) -> bool:
    """Active and visible, and in a tech category (a new-grad list has no categories: the title filters decide)."""
    return bool(rec.get("active") and rec.get("is_visible")
                and (rec.get("_newgrad_list") or rec.get("category") in categories))


def raw_fields(rec: dict) -> dict:
    # Multi-location rows: the filter picks the first Canadian one from this joined string.
    return {
        "company": rec.get("company_name") or "",
        "company_name": rec.get("company_name") or "",
        "title": clean_title(_LIST_PREFIX.sub("", rec.get("title", ""))),
        "location": " ; ".join(rec.get("locations") or []),
        "url": rec.get("url") or "",
        "source": "Simplify",
        "intern": bool(rec.get("_intern")),
        "first_seen": from_unix(rec["date_posted"]) if rec.get("date_posted") else None,
    }
