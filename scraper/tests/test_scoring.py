import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd
from job_ranker_v2 import export_excel, rank_dataframe
from job_scoring import default_scoring, location_points, max_total, methodology_lines, resolve_scoring

ROWS = [
    {'title': 'Data Analyst', 'company': 'A', 'location': 'Cologne, Germany', 'description': 'Python SQL Power BI', 'company_industry': 'Automotive'},
    {'title': 'Data Analyst', 'company': 'B', 'location': 'Berlin', 'description': 'Python SQL Power BI', 'company_industry': 'Automotive'},
]


def ranked(tmp_path, scoring=None):
    path = tmp_path / 'jobs.csv'
    pd.DataFrame(ROWS).to_csv(path, index=False)
    return rank_dataframe(path, tmp_path, scoring=scoring).set_index('company')


def test_default_weights(tmp_path):
    assert max_total(default_scoring()) == 80
    result = ranked(tmp_path)
    assert result.loc['A', 'location_score'] == 10 and result.loc['B', 'location_score'] == 6
    assert result.loc['A', 'total_score'] == 40 + 10 + 9 + 10 + 10
    assert (result['score_max'] == 80).all()
    assert location_points(float('nan'), default_scoring()) == 4
    assert location_points('Dubai', default_scoring()) == 0
    assert location_points('Munich, Germany', default_scoring()) == 4  # Bavaria is no longer a tier


def test_location_weight_and_places_are_customisable(tmp_path):
    scoring = default_scoring()
    scoring['location']['tiers'][0]['points'] = 25
    scoring['location']['tiers'][2]['terms'].remove('berlin')
    result = ranked(tmp_path, scoring)
    assert result.loc['A', 'location_score'] == 25
    assert result.loc['B', 'location_score'] == 0  # no longer a major city and no "Germany" in the location
    assert result.loc['A', 'score_max'] == 95
    assert list(result.index) == ['A', 'B']


def test_skill_and_seniority_weights(tmp_path):
    scoring = default_scoring()
    scoring['skills'] = {'max_points': 60, 'skills_for_full_points': 6}
    assert ranked(tmp_path, scoring).loc['A', 'skill_score'] == 30  # 3 of 6 skills
    scoring = default_scoring()
    scoring['seniority'] = [{'label': 'Analysts', 'patterns': [r'\banalyst\b'], 'multiplier': 0.5}]
    assert ranked(tmp_path, scoring).loc['A', 'skill_score'] == 20


def test_saved_sections_overlay_defaults_and_bad_values_are_ignored():
    scoring = resolve_scoring({'location': {'tiers': 'not a list', 'outside_germany': 2}, 'contract': {'part_time': 'x', 'fixed_term': 1}, 'unknown': {}})
    assert scoring['location']['tiers'] == default_scoring()['location']['tiers']
    assert scoring['location']['outside_germany'] == 2
    assert scoring['contract'] == {'permanent': 10, 'fixed_term': 1, 'part_time': 0}
    assert 'unknown' not in scoring


def test_workbook_headers_and_methodology_follow_the_weights(tmp_path):
    import openpyxl
    scoring = default_scoring()
    scoring['location']['tiers'][0]['points'] = 15
    output = tmp_path / 'ranked.xlsx'
    export_excel(ranked(tmp_path, scoring).reset_index(), output, scoring)
    workbook = openpyxl.load_workbook(output)
    headers = [cell.value for cell in workbook['Ranked Jobs'][1]]
    assert 'Location (0-15)' in headers and 'Total Score (0-85)' in headers
    text = ' '.join(str(cell.value) for cell in workbook['Methodology']['A'] if cell.value)
    assert 'NRW = 15' in text
    assert any('NRW = 15' in line for line in methodology_lines(scoring))
