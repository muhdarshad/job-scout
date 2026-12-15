"""Company portals search every selected country; Germany-only portals are skipped without it."""

from unittest.mock import Mock

import yaml

from job_countries import country_code, in_country, targets
from src.webscraper.pipeline import fetch_countries, run_pipeline, site_targets
from src.webscraper.platforms import get_platform


def test_country_values_match_names_codes_and_local_spellings():
    assert in_country('DE') and in_country('deu') and in_country(' Deutschland ') and in_country({'name': 'Germany'})
    assert not in_country('Austria') and not in_country('') and not in_country(None)
    austria = {'country': 'Austria'}
    assert in_country('AT', austria) and in_country('Österreich', austria) and not in_country('DE', austria)
    assert country_code({'country': 'United Kingdom'}) == 'GB'


def test_germany_only_portals_drop_other_countries():
    assert targets('man', ['Austria', 'Germany']) == ['Germany']
    assert targets('man', ['Austria']) == []
    assert targets('dhl', ['Austria', 'Germany', 'Austria']) == ['Austria', 'Germany']
    assert targets('dhl', None) == ['Germany']


def test_fixed_countries_replace_the_selected_countries():
    assert site_targets('edge', {'fixed_countries': ['United Arab Emirates'], 'countries': ['Germany']}) == ['United Arab Emirates']
    assert site_targets('edge', {'countries': ['Germany', 'Austria']}) == ['Germany', 'Austria']


def test_one_call_per_country_with_one_cap_and_no_duplicates():
    platform = Mock()
    platform.fetch_jobs.side_effect = lambda config, max_results: [
        {'id': config['country'] + str(i), 'job_url': f"u/{config['country']}/{i}"} for i in range(3)] + [{'id': 'same', 'job_url': 'u/shared'}]
    rows = fetch_countries(platform, 'dhl', {'company': 'DHL', 'countries': ['Germany', 'Austria']}, 6)
    assert [call.args[0]['country'] for call in platform.fetch_jobs.call_args_list] == ['Germany', 'Austria']
    assert [call.kwargs['max_results'] for call in platform.fetch_jobs.call_args_list] == [6, 2]
    assert [row['id'] for row in rows] == ['Germany0', 'Germany1', 'Germany2', 'same', 'Austria0', 'Austria1', 'Austria2']


def test_pipeline_reports_germany_only_portal_as_skipped(tmp_path):
    path = tmp_path / 'sites.yaml'
    path.write_text(yaml.safe_dump({'other_sites': [{'company': 'MAN Truck & Bus', 'platform': 'man', 'countries': ['Austria']}]}))
    stats = run_pipeline(config_path=path, enrich=False, extract_skills=False, progress=False).attrs['site_stats']
    assert stats[0]['status'] == 'Skipped' and 'Germany only' in stats[0]['errors'][0]


def test_portal_requests_use_the_searched_country(monkeypatch):
    session = Mock()
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    session.post.return_value.json.return_value = {'eagerLoadRefineSearch': {'status': 200, 'data': {'jobs': []}, 'totalHits': 0}}
    session.get.return_value.text = '<div id="search-results"></div>'
    for module in ('dhl', 'diehl'):
        monkeypatch.setattr(f'src.webscraper.platforms.{module}.career_session', lambda: session)
    get_platform('dhl').fetch_jobs({'company': 'DHL', 'api_url': 'x', 'country': 'Austria'})
    assert session.post.call_args.kwargs['json']['selected_fields'] == {'country': ['Austria']}
    get_platform('diehl').fetch_jobs({'company': 'Diehl', 'api_url': 'https://example.com', 'country': 'Austria'})
    assert session.get.call_args.kwargs['params']['co[]'] == 'AT'


def test_workday_uses_country_label_instead_of_germany_facet_id(monkeypatch):
    calls = []
    def post(url, headers, json, timeout):
        calls.append(json)
        response = Mock()
        response.json.return_value = {'total': 0, 'jobPostings': [], 'facets': [
            {'facetParameter': 'locationCountry', 'descriptor': 'Country', 'values': [{'descriptor': 'Austria', 'id': 'country-at'}]}]}
        return response
    monkeypatch.setattr('src.webscraper.platforms.workday.requests.post', post)
    site = {'company': 'Airbus', 'tenant': 't', 'cluster': 'wd3', 'site': 's', 'location_country': 'germany-id', 'country': 'Austria'}
    get_platform('workday').fetch_jobs(site)
    assert calls[-1]['appliedFacets']['locationCountry'] == ['country-at']
