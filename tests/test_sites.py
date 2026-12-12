"""The job-site readers (Built In) on trimmed copies of the real pages."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from scanner import cli
from scanner.config import load_config
from scanner.dedupe import dedupe
from scanner.filters import Filters
from scanner.models import Job
from scanner.sources import ats, builtin, jobicy
from scanner.sources.listing import SITE_SOURCES

FIX = Path(__file__).parent / "fixtures" / "sites"
NOW = datetime(2026, 11, 5, 18, 0, tzinfo=timezone.utc)


def read(name):
    return (FIX / name).read_text(encoding="utf-8")


class Page:
    def __init__(self, text="", data=None, status=200):
        self.text, self._data, self.status_code = text, data, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)


class FakeClient:
    """Answers by URL (exact or by substring); records every request."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def _find(self, url):
        self.calls.append(url)
        if url in self.answers:
            return self.answers[url]
        for key, value in self.answers.items():
            if key in url:
                return value
        raise AssertionError(f"unexpected request {url}")

    def get(self, url, ats, **kw):
        page = self._find(url)
        page.raise_for_status()
        return page

    def get_json(self, url, ats, **kw):
        return self._find(url).json()


# --- Built In -----------------------------------------------------------------------------------

BASE = "https://builtinvancouver.org"


def test_builtin_cards():
    recs = builtin.parse_cards(read("builtin_list.html"), BASE, NOW)
    assert len(recs) == 3
    first = recs[0]
    assert first["source"] == "Built In" and first["url"].startswith(BASE + "/job/") and first["title"]
    assert first["company_name"] and first["location"] and first["first_seen"] is not None
    assert all(r["first_seen"] <= NOW for r in recs)


def test_builtin_markup_change_is_loud():
    broken = '<div id="job-card-1" data-id="job-card"><span>no title, no company</span></div>'
    with pytest.raises(builtin.BuiltInPageError):
        builtin.parse_cards(broken, BASE, NOW)
    assert builtin.parse_cards("<html>no cards at all</html>", BASE, NOW) == []       # an empty page is just empty


def test_builtin_detail_takes_only_its_own_body():
    text = builtin.parse_detail(read("builtin_job.html"), "12051723")
    assert text.startswith("The role") and "not this one" not in text
    assert builtin.parse_detail(read("builtin_job.html"), "404") == ""
    assert builtin.job_id(f"{BASE}/job/engineer-payments/12051723") == "12051723" and builtin.job_id("https://x/y") == ""


def test_builtin_walk_stops_at_a_page_with_nothing_fresh():
    page1 = read("builtin_list.html")
    stale = page1.replace("2 Days Ago", "2 Months Ago").replace("Yesterday", "3 Months Ago").replace("Hours Ago", "Months Ago")
    stale = stale.replace("Minutes Ago", "Months Ago").replace("Days Ago", "Months Ago").replace("Today", "3 Months Ago")
    client = FakeClient({"/jobs/x/entry-level?page=2": Page(stale), "/jobs/x/entry-level": Page(page1)})
    builtin.fetch(BASE, ["/jobs/x/entry-level"], 5, client, NOW, window_days=3)
    assert client.calls[-1].endswith("?page=2") and len(client.calls) == 2         # page 3 was never asked for


def test_builtin_walk_is_capped():
    page = Page(read("builtin_list.html"))
    client = FakeClient({"/jobs/": page})
    builtin.fetch(BASE, ["/jobs/a", "/jobs/b"], 2, client, NOW, window_days=10 ** 6)
    assert len(client.calls) == 4                                                   # 2 paths x 2 pages


# --- how a job from a site is found and described -------------------------------------------------

@pytest.mark.parametrize("url, site", [
    ("https://builtinvancouver.org/job/engineer-payments/12051723", "Built In"),
])
def test_detect_and_locate(url, site):
    assert ats.detect_ats(url) == site and site in ats.SITES
    job = Job(company="c", title="t", location="l", url=url, source=site, first_seen=NOW)
    assert ats.locate(job).ats == site


def test_fetch_full_for_built_in():
    bi_url = f"{BASE}/job/engineer-payments/12051723"
    d = ats.fetch_full(ats.AtsRef("Built In", bi_url), FakeClient({bi_url: Page(read("builtin_job.html"))}))
    assert d.text.startswith("The role")


# --- duplicates across sources --------------------------------------------------------------------

def mk(source, company="xero", title="Engineer - Payments", location="Vancouver", url="https://a/1"):
    return Job(company=company, title=title, location=location, url=url, source=source, first_seen=NOW, sources={source})


def test_a_site_posting_is_absorbed_by_its_ats_twin_whatever_the_city_string():
    ats_row = mk("Ashby", location="CAN: Vancouver (333 Seymour St)", url="https://jobs.ashbyhq.com/xero/1")
    site_row = mk("Built In", location="Seymour Heights, North Vancouver, BC, CAN", url="https://builtinvancouver.org/job/x/9")
    for order in ([ats_row, site_row], [site_row, ats_row]):
        out, merges = dedupe(order)
        assert [j.source for j in out] == ["Ashby"] and out[0].sources == {"Ashby", "Built In"}
        assert merges["fuzzy"] == 1


def test_a_site_posting_without_an_ats_twin_stays():
    other = mk("Ashby", company="stripe", title="Data Scientist", url="https://jobs.ashbyhq.com/stripe/1")
    out, _ = dedupe([other, mk("Built In", url="https://builtinvancouver.org/job/x/9"),
                     mk("Built In", title="Marketing Coordinator", url="https://builtinvancouver.org/job/y/10")])
    assert sorted(j.source for j in out) == ["Ashby", "Built In", "Built In"]


def test_the_same_url_from_the_dataset_and_a_site_keeps_the_ats_row():
    url = "https://bmo.wd3.myworkdayjobs.com/External/job/Toronto/Analyst_R1"
    for order in ([mk("Jobhive", url=url), mk("Workday", url=url)], [mk("Workday", url=url), mk("Jobhive", url=url)]):
        out, _ = dedupe(order)
        assert len(out) == 1 and out[0].source == "Workday" and out[0].sources == {"Workday", "Jobhive"}


def test_every_site_label_is_known_to_the_feed():
    assert set(SITE_SOURCES) == set(ats.SITES)


# --- a site that is down or changed does not stop the run ------------------------------------------

def test_a_failing_site_is_reported_and_the_others_still_run(monkeypatch, capsys):
    cfg = load_config()
    for name in ("feashliaa", "simplify", "watchlist", "googlejobs", "jobhive"):
        cfg["sources"][name]["enabled"] = False
    monkeypatch.setattr(builtin, "fetch", lambda *a, **k: (_ for _ in ()).throw(builtin.BuiltInPageError("no job cards")))
    rec = {"company": "acme", "company_name": "Acme", "title": "Software Developer", "location": "Remote, Canada",
           "url": "https://jobicy.com/jobs/1-software-developer", "source": "Jobicy", "first_seen": NOW - timedelta(hours=3)}
    monkeypatch.setattr(jobicy, "fetch", lambda *a, **k: [rec])
    jobs, held, blocks, _ = cli.collect(cfg, SimpleNamespace(), Filters.from_config(cfg), NOW, 3)
    out = capsys.readouterr().out
    assert "WARNING Built In: not read (BuiltInPageError" in out and "Jobicy: 1 postings" in out
    assert [j.title for j in jobs] == ["Software Developer"] and "Jobicy" in blocks and "Built In" not in blocks
