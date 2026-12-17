import sys
import threading
from types import SimpleNamespace

import pandas as pd
import pytest

from src.webscraper import cancel, jobspy_source, pipeline


def test_pipeline_continues_after_one_portal_fails(monkeypatch):
    calls = []
    class Platform:
        def fetch_jobs(self, site, max_results=None):
            calls.append(site['company'])
            if site['company'] == 'Broken Portal':
                raise RuntimeError('temporary portal failure')
            return [{'id': 'ok', 'title': 'Analyst'}]
    monkeypatch.setattr(pipeline, 'load_sites_config', lambda path: {
        'workday_sites': [{'company': 'Broken Portal'}],
        'other_sites': [{'company': 'Working Portal', 'platform': 'working'}],
    })
    monkeypatch.setattr(pipeline, 'get_platform', lambda name: Platform())
    result = pipeline.run_pipeline(enrich=False, extract_skills=False, progress=False)
    assert result['id'].tolist() == ['ok']
    assert sorted(calls) == ['Broken Portal', 'Working Portal']
    assert result.attrs['site_stats'][0]['status'] == 'Failed'


def test_stop_keeps_finished_portals_and_ends_the_rest(monkeypatch):
    calls, stop = [], threading.Event()
    class Platform:
        def fetch_jobs(self, site, max_results=None):
            calls.append(site['company'])
            if site['company'] == 'Done':
                return [{'id': 'done', 'title': 'Analyst'}]
            stop.set()
            for _ in range(100):
                cancel.pause(0)
            return [{'id': 'not stopped', 'title': 'Analyst'}]
    monkeypatch.setattr(pipeline, 'load_sites_config', lambda path: {
        'workday_sites': [], 'other_sites': [{'company': name, 'platform': 'fake'} for name in ('Done', 'Slow', 'Queued')]})
    monkeypatch.setattr(pipeline, 'get_platform', lambda name: Platform())
    result = pipeline.run_pipeline(workers=1, enrich=False, extract_skills=False, progress=False, should_stop=stop.is_set)
    assert result['id'].tolist() == ['done']
    assert calls == ['Done', 'Slow']
    assert [row['status'] for row in result.attrs['site_stats']] == ['Complete', 'Stopped', 'Stopped']
    # The stop hook is removed once the pipeline returns.
    assert not cancel.stopping()


def test_stop_ends_job_board_search_between_pages(monkeypatch):
    calls = []
    def scrape(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame([{'title': 'Data Analyst', 'company': 'A', 'site': 'linkedin', 'id': f'li-{len(calls)}'}])
    monkeypatch.setitem(sys.modules, 'jobspy', SimpleNamespace(scrape_jobs=scrape))
    monkeypatch.setattr(jobspy_source.time, 'sleep', lambda _: None)
    cancel.configure(lambda: len(calls) >= 1)
    try:
        with pytest.raises(cancel.ScrapeCancelled):
            jobspy_source.fetch_jobspy({'sites': ['linkedin'], 'search_terms': ['Data'], 'pages_per_term': 3})
    finally:
        cancel.configure(None)
    assert len(calls) == 1
