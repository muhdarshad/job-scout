"""EDGE Group's public SuccessFactors (RMK) table, sorted by publication date.

The listing shows title, employing entity and date but no location, so eligible
rows (title allowed, recent) are opened for location and description. The pipeline
calls fetch_jobs once per searched country; job pages are cached on the adapter
instance so each is opened only once per run.
"""

import re
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .career import CareerPlatform, candidate, career_session, in_country, recent, text
from ..config import REQUEST_DELAY
from ..cancel import pause


def listing_date(value):
    for fmt in ("%d %b %Y", "%b %d, %Y", "%d/%m/%Y"):
        try:
            return datetime.strptime((value or "").strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return None


def located_in(location, site_config):
    """Whether any part of a location such as "Abu Dhabi, AE" names the searched country."""
    return any(in_country(part, site_config) for part in re.split(r"[,;]", location or ""))


class EdgePlatform(CareerPlatform):
    def __init__(self):
        super().__init__()
        self._details = {}

    def _detail(self, url, site_config, session):
        if url not in self._details:
            self._details[url] = self.fetch_job_detail(url, site_config, session)
        return dict(self._details[url])

    def fetch_jobs(self, site_config, max_results=None):
        results, seen, offset = [], set(), 0
        with career_session() as session:
            while True:
                response = session.get(site_config["search_url"], params={
                    "q": site_config.get("search_term", ""), "startrow": offset,
                    "sortColumn": "referencedate", "sortDirection": "desc",
                }, timeout=30)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, "html.parser")
                if not soup.select_one("#searchresults"):
                    raise ValueError("EDGE search table missing")
                rows = soup.select("tr.data-row")
                fresh = any_recent = 0
                for row in rows:
                    link = row.select_one("a.jobTitle-link")
                    if not link:
                        continue
                    url = urljoin(response.url, link["href"])
                    if url in seen:
                        continue
                    seen.add(url)
                    fresh += 1
                    posted = listing_date(text(row, ".colDate .jobDate") or text(row, ".jobDate"))
                    if not recent(posted, site_config):
                        continue
                    any_recent += 1
                    title = link.get_text(" ", strip=True)
                    if not candidate(title, site_config):
                        continue
                    try:
                        detail = self._detail(url, site_config, session)
                    except Exception as exc:
                        print(f"    ! EDGE detail failed for {url}: {exc}")
                        continue
                    if not located_in(detail.get("location"), site_config):
                        continue
                    entity = text(row, ".colFacility .jobFacility") or text(row, ".jobFacility") or None
                    detail.update(id=url.rstrip("/").split("/")[-1], job_url=url, title=detail.get("title") or title,
                                  date_posted=posted, job_function=entity)
                    results.append(self.normalize_job(detail, site_config))
                    if max_results is not None and len(results) >= max_results:
                        return results
                # Rows are newest first, so a page with nothing in the date window ends the scan.
                if not fresh or (site_config.get("posted_within_days") is not None and not any_recent):
                    break
                offset += len(rows)
                pause(REQUEST_DELAY)
        return results

    def fetch_job_detail(self, job_url, site_config=None, session=None):
        detail = super().fetch_job_detail(job_url, site_config, session)
        # RMK emits a synthetic clock time for date-only publications.
        detail["posted_at"] = None
        detail.pop("_countries", None)
        return detail
