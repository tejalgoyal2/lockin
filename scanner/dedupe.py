"""Two-pass dedupe: canonical URL, then fuzzy company + title within a city."""
import re
from collections.abc import Iterable
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit

from scanner.models import Job, province_tags
from scanner.normalize import job_key, norm_location, norm_text
from scanner.sources.listing import SITE_SOURCES

COMPANY_RATIO = 0.85
TITLE_JACCARD = 0.8
# Query params that identify the posting itself. Greenhouse-embedded career sites serve every
# job from one path (e.g. pinterestcareers.com/jobs/?gh_jid=123), so dropping these merges
# distinct jobs. Everything else (utm_*, gh_src, t, ...) is tracking noise and is stripped.
JOB_ID_PARAMS = frozenset({
    "gh_jid", "jid", "jobid", "job_id", "reqid", "req_id", "requisitionid",
    "pid", "opportunityid", "offerid", "jobopeningid", "career_job_req_id",
})
MIN_PREFIX_LEN = 3   # a company name must be at least this long to count as a prefix of another


def canonical_url(url: str) -> str:
    """Lowercase host, drop fragment, trailing slash and tracking query params.

    Job-identifying params (JOB_ID_PARAMS) are kept; see the note on that constant.
    """
    parts = urlsplit(url or "")
    if not parts.netloc:
        return url or ""
    path = parts.path.rstrip("/")
    # The apply form is the same posting: Ashby ".../<id>/application?embed=true" (Simplify's links), Lever ".../<id>/apply"
    path = re.sub(r"/(?:application|apply)$", "", path)
    keep = sorted((k, v) for k, v in parse_qsl(parts.query) if k.lower() in JOB_ID_PARAMS)
    query = f"?{urlencode(keep)}" if keep else ""
    return f"{parts.scheme}://{parts.netloc.lower()}{path}{query}"


def title_tokens(title: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (title or "").lower()))


def title_jaccard(a: str, b: str) -> float:
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta and not tb:
        return 1.0
    return len(ta & tb) / len(ta | tb)


def company_match(a: str, b: str) -> bool:
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    short, long_ = sorted((na, nb), key=len)
    if len(short) >= MIN_PREFIX_LEN and long_.startswith(short):
        return True
    return SequenceMatcher(None, na, nb).ratio() >= COMPANY_RATIO


def _merge(a: Job, b: Job) -> Job:
    """Merge b into the preferred record. ATS rows win over Simplify (real URL/source);
    Simplify contributes the new-grad flag. Earliest first_seen is kept."""
    weak = ("Simplify", *SITE_SOURCES)                  # a list or a job site: the ATS row has the real link
    primary, other = (b, a) if (a.source in weak and b.source not in weak) else (a, b)
    primary.sources |= other.sources
    primary.new_grad = primary.new_grad or other.new_grad
    primary.weak_title = primary.weak_title and other.weak_title
    primary.company_name = primary.company_name or other.company_name
    primary.provinces = province_tags({*primary.provinces, *other.provinces})
    primary.first_seen = min(primary.first_seen, other.first_seen)
    return primary


def _pass_url(jobs: list[Job]) -> tuple[list[Job], int]:
    by_url: dict[str, Job] = {}
    out: list[Job] = []
    merges = 0
    for job in jobs:
        key = canonical_url(job.url)
        cur = by_url.get(key) if job.url else None
        if cur is None:
            if job.url:
                by_url[key] = job
            out.append(job)
            continue
        merged = _merge(cur, job)
        merges += 1
        if merged is not cur:
            out[out.index(cur)] = merged
            by_url[key] = merged
    return out, merges


def pending_key(url: str) -> str:
    """Key of an unresolved Workday "N Locations" job: tenant + requisition id, whatever the career-site name or
    the URL's case ("/experienced/", "/Experienced-Jobs/") and a "-1" variant suffix. Sun Life lists one requisition
    under three site names; keyed by URL they were three Feed rows. No requisition id in the URL: the URL itself."""
    parts = urlsplit(url or "")
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    m = re.search(r"_([A-Za-z]{1,4}-?\d{3,})(?:-\d+)?$", last)
    if not m or not parts.netloc:
        return canonical_url(url)
    return f"{parts.netloc.lower().split('.')[0]}:{m.group(1).lower()}"


def _pass_fuzzy(jobs: list[Job]) -> tuple[list[Job], int]:
    """Same city + similar company + similar title."""
    survivors: dict[str, list[Job]] = {}
    merges = 0
    for job in jobs:
        if job.location_pending:                 # "2 Locations" names no city: merging on it would join unrelated jobs
            bucket = survivors.setdefault(f"pending:{pending_key(job.url)}", [])
            if bucket:
                bucket[0] = _merge(bucket[0], job)
                merges += 1
            else:
                bucket.append(job)
            continue
        city = norm_location(job.location)
        bucket = survivors.setdefault(city, [])
        for i, cur in enumerate(bucket):
            if company_match(cur.company, job.company) and title_jaccard(cur.title, job.title) >= TITLE_JACCARD:
                bucket[i] = _merge(cur, job)
                merges += 1
                break
        else:
            bucket.append(job)
    return [j for bucket in survivors.values() for j in bucket], merges


def _pass_sites(jobs: list[Job]) -> tuple[list[Job], int]:
    """A job-site posting repeats an ATS posting of the same company and a similar title, whatever city string the
    site shows ("Seymour Heights, North Vancouver" for the ATS's "Vancouver"). The ATS row stays; the site's row only
    adds its name to `sources`. A site posting with no ATS twin stays."""
    real = [j for j in jobs if j.source not in SITE_SOURCES]
    out, merges = [], 0
    for job in jobs:
        if job.source in SITE_SOURCES:
            twin = next((o for o in real if title_jaccard(o.title, job.title) >= TITLE_JACCARD
                         and company_match(o.company, job.company)), None)
            if twin is not None:
                _merge(twin, job)
                merges += 1
                continue
        out.append(job)
    return out, merges


def dedupe(jobs: Iterable[Job]) -> tuple[list[Job], dict[str, int]]:
    """Returns (jobs newest first, {'url': merges, 'fuzzy': merges})."""
    jobs = list(jobs)
    jobs, url_merges = _pass_url(jobs)
    jobs, fuzzy_merges = _pass_fuzzy(jobs)
    jobs, site_merges = _pass_sites(jobs)
    fuzzy_merges += site_merges
    for job in jobs:
        # an unresolved Workday "N Locations" job is keyed by its URL until phase 2 reads the real location
        job.key = job_key(job.company, job.title, pending_key(job.url) if job.location_pending else job.location)
    jobs.sort(key=lambda j: j.first_seen, reverse=True)
    return jobs, {"url": url_merges, "fuzzy": fuzzy_merges}
