"""EDGE Group SuccessFactors table, based on the public markup observed on 2026-12-11.

Markup keeps the portal's structure with synthetic job text.
"""

from datetime import date, timedelta
from unittest.mock import Mock

import pandas as pd
import pytest

from src.webscraper.config import COLUMNS, OTHER_SITES
from src.webscraper.enrichment.description import enrich_descriptions
from src.webscraper.platforms import get_platform
from src.webscraper.pipeline import fetch_countries
from src.webscraper.platforms.edge import EdgePlatform, listing_date, located_in


TODAY = date.today()
BASE = "https://careers.edgegroup.ae"


def config(**overrides):
    return {**next(s for s in OTHER_SITES if s["platform"] == "edge"), **overrides}


def row(job_id, title, entity="HALCON", posted=TODAY):
    url = f"{BASE}/job/Abu-Dhabi-{title.replace(' ', '-')}/{job_id}/"
    shown = posted.strftime("%d %b %Y").lstrip("0")
    return f"""
    <tr class="data-row">
      <td class="colTitle" headers="hdrTitle">
        <span class="jobTitle hidden-phone"><a class="jobTitle-link" href="{url}">{title}</a></span>
        <div class="jobdetail-phone visible-phone">
          <span class="jobTitle visible-phone"><a class="jobTitle-link" href="{url}">{title}</a></span>
          <span class="jobFacility visible-phone">{entity}</span>
          <span class="jobDate visible-phone">{shown}</span>
        </div>
      </td>
      <td class="colFacility hidden-phone" headers="hdrFacility"><span class="jobFacility">{entity}</span></td>
      <td class="colDate hidden-phone" headers="hdrDate" nowrap="nowrap"><span class="jobDate">{shown}</span></td>
      <td class="hidden-phone"></td>
    </tr>"""


def page(*rows):
    return f'<table id="searchresults"><tbody>{"".join(rows)}</tbody></table>'


def detail(title="Systems Engineer", location="Abu Dhabi, AE"):
    return f"""
    <div itemscope itemtype="http://schema.org/JobPosting">
      <span itemprop="title">{title}</span>
      <span itemprop="jobLocation" itemscope><span itemprop="address" itemscope>
        <meta itemprop="streetAddress" content="{location}"></span></span>
      <meta itemprop="datePosted" content="Fri Dec 11 02:00:00 UTC 2026">
      <span itemprop="description">Design radar subsystems. Requires five years of experience.</span>
    </div>"""


def response(html):
    return Mock(text=html, url=f"{BASE}/search/")


def client(monkeypatch, pages):
    session = Mock()
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    session.get.side_effect = pages
    monkeypatch.setattr("src.webscraper.platforms.edge.career_session", lambda: session)
    monkeypatch.setattr("time.sleep", lambda _: None)
    return session


def test_edge_is_configured_and_registered():
    cfg = config()
    assert get_platform("edge") and cfg["company"] == "EDGE Group"
    assert cfg["search_url"] == f"{BASE}/search/" and cfg["fixed_countries"] == ["United Arab Emirates"]


def test_listing_date_formats():
    assert listing_date("11 Dec 2026") == "2026-12-11"
    assert listing_date("Dec 11, 2026") == "2026-12-11"
    assert listing_date("") is None


def test_located_in_matches_any_location_part():
    uae = {"country": "United Arab Emirates"}
    assert located_in("Abu Dhabi, AE", uae) and located_in("Berlin, DE; Dubai, AE", uae)
    assert not located_in("Abu Dhabi, AE", {"country": "Germany"})
    assert not located_in("", uae) and not located_in(None, uae)


def test_edge_collects_recent_allowed_jobs_with_entity_and_location(monkeypatch):
    old = TODAY - timedelta(days=10)
    session = client(monkeypatch, [
        response(page(row("101", "Systems Engineer", "SAAB-EDGE"), row("102", "Senior Director Strategy"),
                      row("103", "PCB Engineer", posted=old))),
        response(detail("Systems Engineer")),
        response(page()),
    ])
    jobs = EdgePlatform().fetch_jobs(config(posted_within_days=1, country="United Arab Emirates"))
    assert len(jobs) == 1
    job = jobs[0]
    assert set(job) == set(COLUMNS)
    assert job["id"] == "101" and job["company"] == "EDGE Group" and job["title"] == "Systems Engineer"
    assert job["location"] == "Abu Dhabi, AE" and job["job_function"] == "SAAB-EDGE"
    assert job["date_posted"] == TODAY.isoformat() and job["posted_at"] is None
    assert "radar" in job["description"]
    # The excluded title and the old posting never trigger detail requests:
    # two listing pages (the second empty) plus one detail page.
    assert session.get.call_count == 3


def test_edge_pages_until_no_recent_rows_and_filters_country(monkeypatch):
    old = TODAY - timedelta(days=10)
    session = client(monkeypatch, [
        response(page(row("201", "Test Engineer"))),
        response(detail("Test Engineer", "Sao Paulo, BR")),
        response(page(row("202", "Field Engineer"))),
        response(detail("Field Engineer", "Abu Dhabi, AE")),
        response(page(row("203", "Quality Engineer", posted=old))),
    ])
    jobs = EdgePlatform().fetch_jobs(config(posted_within_days=1, country="United Arab Emirates"))
    assert [j["id"] for j in jobs] == ["202"]
    starts = [c.kwargs["params"]["startrow"] for c in session.get.call_args_list if "params" in c.kwargs]
    assert starts == [0, 1, 2]


def test_edge_respects_max_results(monkeypatch):
    client(monkeypatch, [response(page(row("301", "Engineer A"), row("302", "Engineer B"))), response(detail("Engineer A"))])
    assert len(EdgePlatform().fetch_jobs(config(country="United Arab Emirates"), max_results=1)) == 1


def test_edge_missing_table_is_reported_as_failure(monkeypatch):
    client(monkeypatch, [response("<html>Service unavailable</html>")])
    with pytest.raises(ValueError):
        EdgePlatform().fetch_jobs(config())


def test_edge_searches_each_country_and_opens_each_job_once(monkeypatch):
    session = client(monkeypatch, [
        response(page(row("401", "Systems Engineer"), row("402", "Test Engineer"))),
        response(detail("Systems Engineer", "Abu Dhabi, AE")),
        response(detail("Test Engineer", "Munich, DE")),
        response(page()),
        # Second country: the listing is read again, the job pages come from the cache.
        response(page(row("401", "Systems Engineer"), row("402", "Test Engineer"))),
        response(page()),
    ])
    jobs = fetch_countries(EdgePlatform(), "edge", config(posted_within_days=1, fixed_countries=None, countries=["Germany", "United Arab Emirates"]), None)
    assert [(j["id"], j["location"]) for j in jobs] == [("402", "Munich, DE"), ("401", "Abu Dhabi, AE")]
    assert session.get.call_count == 6


def test_edge_description_enrichment_dispatch(monkeypatch):
    cfg = config()
    monkeypatch.setattr(get_platform("edge"), "fetch_job_detail", Mock(return_value={"description": "Tasks", "date_posted": None}))
    frame = pd.DataFrame([{"company": cfg["company"], "job_url": f"{BASE}/job/x/1/", "date_posted": TODAY.isoformat()}])
    result = enrich_descriptions(frame, delay=0, workday_sites=[], other_sites=[cfg])
    assert result.iloc[0]["description"] == "Tasks" and result.iloc[0]["date_posted"] == TODAY.isoformat()
