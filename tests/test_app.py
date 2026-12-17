import os
os.environ['DATABASE_URL'] = 'sqlite://'
os.environ['DEMO_MODE'] = '0'
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient
from backend import db
# Shared in-memory connection across API request threads.
db.engine = create_engine('sqlite://', connect_args={'check_same_thread':False}, poolclass=StaticPool)
db.Session.configure(bind=db.engine)
from backend.api import app
from backend.worker import due, run_once
from datetime import datetime, timezone, timedelta
import pytest

@pytest.fixture
def client():
    db.Base.metadata.drop_all(db.engine)
    with TestClient(app) as client:
        yield client

def sample(**extra):
    return {'id':'123','source_site':'CS / test','title':'Engineer','company':'Test','location':'Munich','total_score':70, **extra}

def test_refresh_preserves_tracking_and_identity(client):
    with db.Session.begin() as s:
        db.ingest(s,[sample()])
    job=client.get('/api/state').json()['jobs'][0]
    result=client.patch('/api/jobs/'+job['key'],json={'status':'Applied','notes':'Interview Monday','version':1})
    assert result.status_code==200
    with db.Session.begin() as s:
        assert db.ingest(s,[sample(title='Updated title',total_score=75)])==0
    updated=client.get('/api/state').json()['jobs'][0]
    assert (updated['status'],updated['notes'],updated['total_score'])==('Applied','Interview Monday',75)
    assert client.patch('/api/jobs/'+job['key'],json={'status':'New','notes':'stale','version':1}).status_code==409

def test_custom_status_rename_moves_jobs(client):
    assert client.post('/api/statuses',json={'name':'Offer'}).status_code==200
    with db.Session.begin() as s:
        db.ingest(s,[sample()])
    job=client.get('/api/state').json()['jobs'][0]
    client.patch('/api/jobs/'+job['key'],json={'status':'Offer','notes':'','version':1})
    assert client.post('/api/statuses',json={'old':'Offer','name':'Offer received'}).status_code==200
    assert client.get('/api/state').json()['jobs'][0]['status']=='Offer received'
    assert client.post('/api/statuses',json={'old':'New','name':'Inbox'}).status_code==400

def test_export_text_not_formula(client):
    import io, openpyxl
    with db.Session.begin() as s:
        db.ingest(s,[sample(title='=1+1')])
    workbook=openpyxl.load_workbook(io.BytesIO(client.post('/api/export', json={'keys':[j['key'] for j in client.get('/api/state').json()['jobs']]}).content))
    assert workbook.active['A2'].data_type=='s'
    assert workbook.active['A2'].value=='=1+1'

def test_schedule_and_failure(client):
    assert client.put('/api/schedule',json={'enabled':True,'interval_minutes':1,'include_ls':False}).status_code==422
    stamp=datetime.now(timezone.utc)
    run=db.Run(started=(stamp-timedelta(minutes=31)).isoformat(),finished=stamp.isoformat(),status='Complete')
    settings={'enabled':True,'interval_minutes':30}
    assert not due(settings,run,False,stamp)
    assert due(settings,run,True,stamp)
    assert not due({'enabled':False},None,False)
    run_once(lambda include: (_ for _ in ()).throw(RuntimeError('Test failure')))
    assert client.get('/api/state').json()['runs'][0]['status']=='Failed'

def test_partial_run_and_distinct_source_ids(client):
    run_once(lambda include: ([sample(),sample(id='456')],[{'source_site':'a','status':'Complete'},{'source_site':'b','status':'Failed'}]))
    data=client.get('/api/state').json()
    assert len(data['jobs'])==2
    assert data['runs'][0]['status']=='Partial'

def test_cross_origin_write_blocked(client):
    assert client.post('/api/scrape',headers={'Origin':'https://elsewhere.example'}).status_code==403


def test_bulk_status_is_atomic_and_preserves_notes(client):
    with db.Session.begin() as s:
        db.ingest(s, [sample(id='a'), sample(id='b')])
        for job in s.scalars(select(db.Job)):
            job.notes = 'Keep these notes'
    jobs = client.get('/api/state').json()['jobs']
    payload = {'status':'Not fit', 'jobs':[{'key':j['key'], 'version':j['version']} for j in jobs]}
    payload['jobs'][1]['version'] = 99
    assert client.post('/api/jobs/bulk-status', json=payload).status_code == 409
    assert all(j['status'] == 'New' and j['version'] == 1 for j in client.get('/api/state').json()['jobs'])
    payload['jobs'][1]['version'] = 1
    assert client.post('/api/jobs/bulk-status', json=payload).json() == {'updated':2}
    updated = client.get('/api/state').json()['jobs']
    assert all(j['status'] == 'Not fit' and j['notes'] == 'Keep these notes' for j in updated)
    assert client.post('/api/jobs/bulk-status', json={'status':'Missing', 'jobs':payload['jobs']}).status_code == 400
    assert client.post('/api/jobs/bulk-status', json={'status':'New', 'jobs':[]}).status_code == 422
    duplicate = {'key':jobs[0]['key'], 'version':2}
    assert client.post('/api/jobs/bulk-status', json={'status':'New', 'jobs':[duplicate,duplicate]}).status_code == 400

def test_upgrade_adds_not_fit_without_resetting_preferences(client):
    with db.Session.begin() as s:
        s.get(db.Setting, 'statuses').data = ['New', 'My custom stage', 'Not interested']
        s.get(db.Setting, 'schedule').data = {'enabled':False, 'interval_minutes':120, 'include_ls':True}
    db.init()
    db.init()
    state = client.get('/api/state').json()
    assert state['statuses'] == ['New', 'My custom stage', 'Not interested', 'Not fit']
    assert state['schedule']['interval_minutes'] == 120
    assert client.post('/api/statuses',json={'old':'Not fit','name':'Other'}).status_code == 400

def test_exclusion_settings_are_reversible_and_title_only(client):
    with db.Session.begin() as s:
        db.ingest(s, [sample(title='Postbote (m/w/d)'), sample(id='other', title='Mechanical Engineer', description='Develop tools for Postboten')])
    jobs = client.get('/api/state').json()['jobs']
    assert next(j for j in jobs if j['id']=='123')['excluded_keyword'] == 'postbote'
    engineer = next(j for j in jobs if j['id']=='other')
    assert not engineer['excluded_keyword'] and engineer['likely_interested']
    assert client.put('/api/title-exclusions', json={'keywords':[' mechanical ', 'MECHANICAL']}).status_code == 200
    state = client.get('/api/state').json()
    assert state['title_exclusions'] == ['mechanical']
    assert not next(j for j in state['jobs'] if j['id']=='other')['likely_interested']
    assert client.put('/api/title-exclusions', json={'keywords':[]}).status_code == 200
    assert all(not j['excluded_keyword'] for j in client.get('/api/state').json()['jobs'])
    assert client.put('/api/title-exclusions', json={'keywords':['x']}).status_code == 422

def test_scrape_times_remain_distinct_from_database_times(client):
    first = '2026-10-20T10:00:00+00:00'
    second = '2026-10-20T11:00:00+00:00'
    with db.Session.begin() as s:
        db.ingest(s, [sample(scraped_at=first)])
    job = client.get('/api/state').json()['jobs'][0]
    with db.Session.begin() as s:
        db.ingest(s, [sample(scraped_at=second)])
    updated = client.get('/api/state').json()['jobs'][0]
    assert updated['first_seen'] == job['first_seen']
    assert updated['first_scraped_at'] == first and updated['scraped_at'] == second
    assert updated['first_seen'] != first

def test_legacy_jobs_do_not_get_invented_scrape_times(client):
    with db.Session.begin() as s:
        db.ingest(s, [sample()])
        db.ingest(s, [sample(scraped_at='2026-10-26T11:00:00+00:00')])
    job = client.get('/api/state').json()['jobs'][0]
    assert job['first_scraped_at'] is None
    assert job['scraped_at'] == '2026-10-26T11:00:00+00:00'

def test_export_includes_multiline_description_as_safe_text(client):
    import io, openpyxl
    description = '=SUM(A1:A2)\nPython and SQL\nGerman: B2\x00'
    with db.Session.begin() as s:
        db.ingest(s, [sample(description=description)])
    response = client.post('/api/export', json={'keys':[j['key'] for j in client.get('/api/state').json()['jobs']]})
    assert response.status_code == 200
    sheet = openpyxl.load_workbook(io.BytesIO(response.content)).active
    headers = [cell.value for cell in sheet[1]]
    cell = sheet.cell(2, headers.index('description') + 1)
    assert cell.value == description.replace('\x00', '')
    assert cell.data_type == 's'

def test_export_preserves_descriptions_over_excel_cell_limit(client):
    import io, openpyxl
    description = 'Python SQL\n' * 4000
    with db.Session.begin() as s:
        db.ingest(s, [sample(description=description)])
    sheet = openpyxl.load_workbook(io.BytesIO(client.post('/api/export', json={'keys':[j['key'] for j in client.get('/api/state').json()['jobs']]}).content)).active
    headers = [cell.value for cell in sheet[1]]
    chunks = [sheet.cell(2, i + 1).value or '' for i, name in enumerate(headers) if name.startswith('description')]
    assert ''.join(chunks) == description
    assert all(len(chunk) <= 32767 for chunk in chunks)

def test_export_only_selected_and_filename(client):
    import io, openpyxl
    with db.Session.begin() as s:
        db.ingest(s, [sample(id='one', title='First job'), sample(id='two', title='Second job')])
    jobs = client.get('/api/state').json()['jobs']
    payload = {'keys':[jobs[1]['key']], 'filename':'jobscope_1345_271026.xlsx'}
    response = client.post('/api/export', json=payload)
    sheet = openpyxl.load_workbook(io.BytesIO(response.content)).active
    assert sheet.max_row == 2
    assert sheet['A2'].value == jobs[1]['title']
    assert 'jobscope_1345_271026.xlsx' in response.headers['content-disposition']
    assert client.get('/api/export').status_code in (404, 405)
    assert client.post('/api/export', json={'keys':[]}).status_code == 422
    assert client.post('/api/export', json={'keys':['f' * 64]}).status_code == 409
    assert client.post('/api/export', json={**payload, 'filename':'../bad.xlsx'}).status_code == 422
    assert client.post('/api/export', json={'keys':[jobs[1]['key']] * 2}).status_code == 422

def test_description_blocks_preserve_structure_and_remove_active_markup(client):
    from backend.presentation import description_blocks
    blocks = description_blocks('<h2>Requirements</h2><p>Python &amp; SQL</p><ul><li>First skill</li><li>Second skill</li></ul><script>alert(1)</script><p>Apply now</p>')
    assert blocks == [{'kind':'heading','text':'Requirements'}, {'kind':'paragraph','text':'Python & SQL'}, {'kind':'list','items':['First skill','Second skill']}, {'kind':'paragraph','text':'Apply now'}]
    assert description_blocks('Your tasks:\n\n- Analysis\n- Reporting\n\nContact us') == [{'kind':'heading','text':'Your tasks:'},{'kind':'list','items':['Analysis','Reporting']},{'kind':'paragraph','text':'Contact us'}]
    assert description_blocks(None) == []
    with db.Session.begin() as s:
        db.ingest(s, [sample(description='<p>First paragraph</p><p>Second paragraph</p>')])
    job = client.get('/api/state').json()['jobs'][0]
    assert len(job['description_blocks']) == 2
    assert job['first_seen']

def test_undo_bulk_is_atomic_preserves_notes_and_rejects_stale(client):
    with db.Session.begin() as s:
        db.ingest(s, [sample(id='a'), sample(id='b')])
        for job in s.scalars(select(db.Job)):
            job.notes = 'Keep me'
    jobs = client.get('/api/state').json()['jobs']
    payload = {'status':'Not interested','jobs':[{'key':j['key'],'version':j['version']} for j in jobs]}
    assert client.post('/api/jobs/bulk-status',json=payload).status_code == 200
    assert client.get('/api/state').json()['can_undo']
    assert client.post('/api/jobs/undo').json() == {'updated':2}
    jobs = client.get('/api/state').json()['jobs']
    assert all(j['status']=='New' and j['notes']=='Keep me' for j in jobs)
    assert not client.get('/api/state').json()['can_undo']
    payload['jobs'] = [{'key':j['key'],'version':j['version']} for j in jobs]
    client.post('/api/jobs/bulk-status',json=payload)
    job = client.get('/api/state').json()['jobs'][0]
    client.patch('/api/jobs/'+job['key'],json={'status':job['status'],'notes':'Newer note','version':job['version']})
    assert client.post('/api/jobs/undo').status_code == 409
    assert all(j['status']=='Not interested' for j in client.get('/api/state').json()['jobs'])

def test_cleanup_24_hours_and_reimport_suppression(client):
    from backend.tracking import cleanup, ArchiveClock, PurgedJob
    with db.Session.begin() as s:
        db.ingest(s,[sample()])
    job = client.get('/api/state').json()['jobs'][0]
    client.patch('/api/jobs/'+job['key'],json={'status':'Not fit','notes':'Remove me','version':1})
    with db.Session.begin() as s:
        entered = datetime.fromisoformat(s.get(ArchiveClock,job['key']).entered)
        assert cleanup(s,entered+timedelta(hours=23,minutes=59)) == 0
        assert cleanup(s,entered+timedelta(hours=24)) == 1
    assert client.get('/api/state').json()['jobs'] == []
    assert not client.get('/api/state').json()['can_undo']
    with db.Session.begin() as s:
        assert db.ingest(s,[sample()]) == 0
        assert s.get(PurgedJob,job['key']) is not None

def test_restore_cancels_cleanup_and_existing_archive_gets_grace_period(client):
    from backend.tracking import ArchiveClock, cleanup
    with db.Session.begin() as s:
        db.ingest(s,[sample()])
        s.scalar(select(db.Job)).status = 'Not interested'
    db.init()
    job = client.get('/api/state').json()['jobs'][0]
    with db.Session() as s:
        entered = datetime.fromisoformat(s.get(ArchiveClock,job['key']).entered)
    client.patch('/api/jobs/'+job['key'],json={'status':'Shortlisted','notes':'Keep','version':1})
    with db.Session.begin() as s:
        assert cleanup(s,entered+timedelta(days=2)) == 0
        assert s.get(ArchiveClock,job['key']) is None

def test_preferences_persist_and_validate(client):
    state = client.get('/api/state').json()
    prefs = {**state['preferences'],'enabled_sites':[], 'job_boards':['linkedin'], 'search_terms':['  CFD Engineer  '], 'skills':['Python'], 'cleanup_archived':False}
    assert client.put('/api/preferences',json=prefs).status_code == 200
    db.init()
    saved = client.get('/api/state').json()['preferences']
    assert saved['search_terms'] == ['CFD Engineer'] and saved['enabled_sites'] == []
    assert client.put('/api/preferences',json={**prefs,'enabled_sites':['bad']}).status_code == 422
    assert client.put('/api/preferences',json={**prefs,'job_boards':['bad']}).status_code == 422

def test_cleanup_can_be_disabled(client):
    from backend.tracking import cleanup, ArchiveClock
    with db.Session.begin() as s:
        db.ingest(s,[sample()])
    job = client.get('/api/state').json()['jobs'][0]
    client.patch('/api/jobs/'+job['key'],json={'status':'Not fit','notes':'','version':1})
    prefs = client.get('/api/state').json()['preferences']
    client.put('/api/preferences',json={**prefs,'cleanup_archived':False})
    with db.Session.begin() as s:
        entered = datetime.fromisoformat(s.get(ArchiveClock,job['key']).entered)
        assert cleanup(s,entered+timedelta(days=3)) == 0

def test_collector_uses_saved_preferences(client, monkeypatch):
    import pandas as pd, yaml
    from backend.worker import collect
    from src.webscraper import pipeline
    import job_ranker_v2
    state = client.get('/api/state').json()
    chosen = state['sites'][0]['id']
    prefs = {**state['preferences'],'enabled_sites':[chosen], 'job_boards':['linkedin'], 'search_terms':['Custom search'], 'skills':['Python']}
    client.put('/api/preferences',json=prefs)
    captured = {}
    def run(**kwargs):
        captured.update(kwargs)
        captured['sites'] = yaml.safe_load(Path(kwargs['config_path']).read_text())
        captured['ls'] = yaml.safe_load(Path(kwargs['ls_config_path']).read_text())
        return pd.DataFrame()
    from pathlib import Path
    monkeypatch.setattr(pipeline,'run_pipeline',run)
    monkeypatch.setattr(job_ranker_v2,'rank_dataframe',lambda *args,**kwargs:pd.DataFrame())
    stop = lambda: False
    collect(True, should_stop=stop)
    assert sum(len(captured['sites'].get(group,[])) for group in ('workday_sites','other_sites')) == 1
    assert captured['ls']['search_terms'] == ['Custom search']
    assert captured['ls']['sites'] == ['linkedin']
    assert captured['skill_keywords'] == ['Python'] and captured['include_ls']
    assert captured['should_stop'] is stop

def test_run_progress_is_visible_before_completion(client, monkeypatch):
    from backend import worker
    snapshots = []
    def collect(include_ls, report=None, should_stop=None):
        report('Example','Fetching listings',None,None)
        snapshots.append(client.get('/api/state').json()['runs'][0])
        report('Example','Complete',1,1)
        return [], []
    monkeypatch.setattr(worker,'collect',collect)
    worker.run_once(collect)
    assert snapshots[0]['status'] == 'Running'
    assert snapshots[0]['details']['progress'][0]['stage'] == 'Fetching listings'
    assert client.get('/api/state').json()['runs'][0]['status'] == 'Complete'

def test_builtin_filters_default_edit_validate_and_reset(client):
    from scraper.job_rules import default_rules
    state = client.get('/api/state').json()
    assert state['builtin_filters'] == default_rules() == state['builtin_filter_defaults']
    prefs = state['preferences']
    edited = {**default_rules(), 'excluded_seniority': [r'\bsenior\b'], 'full_time_only': False}
    assert client.put('/api/preferences', json={**prefs, 'builtin_filters': edited}).status_code == 200
    saved = client.get('/api/state').json()
    assert saved['builtin_filters']['excluded_seniority'] == [r'\bsenior\b'] and saved['builtin_filters']['full_time_only'] is False
    assert saved['builtin_filters']['excluded_titles'] == default_rules()['excluded_titles']
    with db.Session() as s:
        # Only differences from the defaults are stored, so untouched lists follow future default updates.
        assert set(s.get(db.Setting, 'builtin_filters').data) == {'excluded_seniority', 'full_time_only'}
        assert 'builtin_filters' not in s.get(db.Setting, 'preferences').data
    bad = client.put('/api/preferences', json={**prefs, 'builtin_filters': {**edited, 'excluded_titles': ['(unclosed']}})
    assert bad.status_code == 422 and 'Excluded titles' in bad.text
    assert client.get('/api/state').json()['builtin_filters']['excluded_titles'] == default_rules()['excluded_titles']
    assert client.put('/api/preferences', json={**prefs, 'builtin_filters': default_rules()}).status_code == 200
    with db.Session() as s:
        assert s.get(db.Setting, 'builtin_filters').data == {}
    # Omitting builtin_filters leaves saved rules untouched.
    client.put('/api/preferences', json={**prefs, 'builtin_filters': edited})
    client.put('/api/preferences', json=prefs)
    assert client.get('/api/state').json()['builtin_filters']['excluded_seniority'] == [r'\bsenior\b']

def test_likely_interested_badge_follows_saved_rules(client):
    with db.Session.begin() as s:
        db.ingest(s, [sample(title='Reporting Analyst')])
    assert client.get('/api/state').json()['jobs'][0]['likely_interested'] is True
    from scraper.job_rules import default_rules
    prefs = client.get('/api/state').json()['preferences']
    client.put('/api/preferences', json={**prefs, 'builtin_filters': {**default_rules(), 'interested_titles': ['cfd']}})
    assert client.get('/api/state').json()['jobs'][0]['likely_interested'] is False

def test_collector_passes_saved_builtin_rules(client, monkeypatch):
    import pandas as pd
    from backend.worker import collect
    from src.webscraper import pipeline
    import job_ranker_v2
    from scraper.job_rules import default_rules
    prefs = client.get('/api/state').json()['preferences']
    client.put('/api/preferences', json={**prefs, 'builtin_filters': {**default_rules(), 'excluded_requirements': []}})
    seen = {}
    monkeypatch.setattr(pipeline, 'run_pipeline', lambda **kwargs: seen.update(pipeline=kwargs['rules']) or pd.DataFrame())
    monkeypatch.setattr(job_ranker_v2, 'rank_dataframe', lambda *args, **kwargs: seen.update(ranker=kwargs['rules']) or pd.DataFrame())
    collect(False)
    assert seen['pipeline']['excluded_requirements'] == [] and seen['ranker']['excluded_requirements'] == []
    assert seen['ranker']['excluded_seniority'] == default_rules()['excluded_seniority']

def test_ranking_is_transparent_customisable_and_rescores_stored_jobs(client):
    with db.Session.begin() as s:
        db.ingest(s, [sample(id='cologne', location='Cologne', description='Python SQL Excel'),
                      sample(id='berlin', location='Berlin', description='Python SQL Excel')])
    state = client.get('/api/state').json()
    assert state['ranking'] == state['ranking_defaults'] and state['score_max'] == 80
    assert any('NRW = 10' in line for line in state['methodology'])
    ranking = state['ranking']
    ranking['location']['tiers'][0]['points'] = 30
    assert client.put('/api/preferences', json={**state['preferences'], 'ranking': ranking}).status_code == 200
    with db.Session() as s:
        assert set(s.get(db.Setting, 'ranking').data) == {'location'}  # only the changed section is stored
    state = client.get('/api/state').json()
    jobs = {job['id']: job for job in state['jobs']}
    assert jobs['cologne']['location_score'] == 30 and jobs['berlin']['location_score'] == 6
    assert jobs['cologne']['total_score'] > jobs['berlin']['total_score']
    assert jobs['cologne']['score_max'] == state['score_max'] == 100
    assert jobs['cologne']['matched_skills'] == ['Excel', 'Python', 'SQL']
    assert any('NRW = 30' in line for line in state['methodology'])
    bad = {**ranking, 'location': {**ranking['location'], 'tiers': [{'label': 'NRW', 'terms': ['cologne'], 'points': 500}]}}
    assert client.put('/api/preferences', json={**state['preferences'], 'ranking': bad}).status_code == 422
    bad = {**ranking, 'seniority': [{'label': 'Broken', 'patterns': ['(unclosed'], 'multiplier': 0.5}]}
    assert client.put('/api/preferences', json={**state['preferences'], 'ranking': bad}).status_code == 422

def test_career_portal_and_job_board_settings_validate(client):
    state = client.get('/api/state').json()
    prefs = state['preferences']
    assert (prefs['posted_within_days'], prefs['result_cap'], prefs['countries']) == (1, 100, ['Germany'])
    assert prefs['job_board_search'] == {'hours_old':8, 'location':'Germany', 'country_indeed':'Germany', 'results_per_page':20, 'pages_per_term':2}
    assert 'Austria' in state['countries'] and state['preference_defaults']['result_cap'] == 100
    assert {site['name'] for site in state['sites'] if site['germany_only']} >= {'MAN Truck & Bus', 'Boeing', 'Siemens AG'}
    assert {site['name']: site['fixed_countries'] for site in state['sites'] if site['fixed_countries']} == {'EDGE Group': ['United Arab Emirates']}
    board = prefs['job_board_search']
    for change in ({'posted_within_days':0}, {'posted_within_days':31}, {'result_cap':0}, {'result_cap':1001},
                   {'countries':[]}, {'countries':['Atlantis']}, {'job_board_search':{**board, 'hours_old':0}},
                   {'job_board_search':{**board, 'hours_old':721}}, {'job_board_search':{**board, 'country_indeed':'Atlantis'}},
                   {'job_board_search':{**board, 'pages_per_term':11}}):
        assert client.put('/api/preferences', json={**prefs, **change}).status_code == 422, change
    assert client.put('/api/preferences', json={**prefs, 'result_cap':None}).status_code == 200
    assert client.get('/api/state').json()['preferences']['result_cap'] is None

def test_collector_applies_separate_portal_and_job_board_settings(client, monkeypatch):
    import pandas as pd, yaml
    from pathlib import Path
    from backend.worker import collect
    from src.webscraper import pipeline
    import job_ranker_v2
    state = client.get('/api/state').json()
    first, second = state['sites'][0]['id'], state['sites'][1]['id']
    ranking = state['ranking']
    ranking['contract']['fixed_term'] = 0
    prefs = {**state['preferences'], 'enabled_sites':[first, second], 'posted_within_days':2, 'result_cap':25, 'countries':['Germany', 'Austria'],
             'job_board_search':{'hours_old':8, 'location':'Munich', 'country_indeed':'Austria', 'results_per_page':10, 'pages_per_term':3}, 'ranking':ranking}
    assert client.put('/api/preferences', json=prefs).status_code == 200
    captured = {}
    def run(**kwargs):
        captured['sites'] = yaml.safe_load(Path(kwargs['config_path']).read_text())
        captured['ls'] = yaml.safe_load(Path(kwargs['ls_config_path']).read_text())
        return pd.DataFrame()
    monkeypatch.setattr(pipeline, 'run_pipeline', run)
    monkeypatch.setattr(job_ranker_v2, 'rank_dataframe', lambda *args, **kwargs: captured.update(scoring=kwargs['scoring']) or pd.DataFrame())
    collect(True)
    sites = [site for group in ('workday_sites', 'other_sites') for site in captured['sites'].get(group, [])]
    assert len(sites) == 2
    assert all((site['posted_within_days'], site['max_results'], site['countries']) == (2, 25, ['Germany', 'Austria']) for site in sites)
    assert (captured['ls']['hours_old'], captured['ls']['google_days']) == (8, 1)
    assert (captured['ls']['location'], captured['ls']['country_indeed'], captured['ls']['results_per_page'], captured['ls']['pages_per_term']) == ('Munich', 'Austria', 10, 3)
    assert captured['scoring']['contract']['fixed_term'] == 0

def test_preferences_saved_before_upgrade_keep_their_values(client):
    def load(saved):
        with db.Session.begin() as s:
            s.get(db.Setting, 'preferences').data = saved
        return client.get('/api/state').json()['preferences']
    base = client.get('/api/state').json()['preferences']
    legacy = {key: value for key, value in base.items() if key not in ('result_cap', 'countries', 'job_board_search')}
    prefs = load({**legacy, 'posted_within_days':3, 'result_caps':{'a':40, 'b':60}, 'job_board_search':{'location':'Cologne', 'country_indeed':'Germany', 'results_per_page':15, 'pages_per_term':1}})
    assert (prefs['posted_within_days'], prefs['result_cap'], prefs['countries']) == (3, 60, ['Germany'])
    assert prefs['job_board_search'] == {'hours_old':8, 'location':'Cologne', 'country_indeed':'Germany', 'results_per_page':15, 'pages_per_term':1}
    assert 'result_caps' not in prefs
    assert load({**legacy, 'result_caps':{'a':40, 'b':None}})['result_cap'] is None

def test_stop_cancels_a_queued_scrape_and_stops_a_running_one(client, monkeypatch):
    from backend import worker
    assert client.post('/api/scrape/stop').status_code == 409
    client.post('/api/scrape')
    assert client.post('/api/scrape/stop').json() == {'stopping': False, 'cancelled_queue': True}
    assert not client.get('/api/state').json()['requested']
    monkeypatch.setattr(worker, 'STOP_POLL_SECONDS', 0)
    # A stop left over from an earlier run must not stop this one.
    with db.Session.begin() as s:
        s.get(db.Setting, 'stop_requested').data = 999
    seen = []
    def collect(include_ls, report=None, should_stop=None):
        seen.append(should_stop())
        assert client.post('/api/scrape/stop').json() == {'stopping': True, 'cancelled_queue': False}
        seen.append(client.get('/api/state').json()['stopping'])
        seen.append(should_stop())
        # The pipeline returns the sources that finished; the stopped one brought no rows.
        return [sample()], [{'source_site': 'CS / test', 'status': 'Complete'}, {'source_site': 'CS / other', 'status': 'Stopped'}]
    monkeypatch.setattr(worker, 'collect', collect)
    worker.run_once(collect)
    state = client.get('/api/state').json()
    assert seen == [False, True, True]
    assert state['runs'][0]['status'] == 'Stopped' and state['runs'][0]['finished']
    assert len(state['jobs']) == 1 and not state['stopping']
    with db.Session() as s:
        assert s.get(db.Setting, 'stop_requested').data == 0

def test_settings_export_round_trips_into_the_notifier(client):
    from automation.settings import load_settings
    from scraper.job_rules import default_rules
    state = client.get('/api/state').json()
    ranking = state['ranking']
    ranking['contract']['fixed_term'] = 0
    prefs = {**state['preferences'], 'search_terms': ['CFD engineer'], 'countries': ['Germany', 'Austria'],
             'builtin_filters': {**default_rules(), 'interested_titles': ['cfd']}, 'ranking': ranking}
    assert client.put('/api/preferences', json=prefs).status_code == 200
    assert client.put('/api/title-exclusions', json={'keywords': ['Picker']}).status_code == 200
    exported = client.get('/api/settings/export')
    assert exported.status_code == 200
    blob = exported.json()
    assert blob['format'] == 'job-scout-settings/1' and set(blob['builtin_filters']) == {'interested_titles'} and set(blob['ranking']) == {'contract'}
    settings, warnings = load_settings(exported.text)
    assert not warnings
    with db.Session() as s:
        from backend.preferences import load_preferences
        # The notifier resolves exactly what the local worker would use.
        assert settings == {'preferences': load_preferences(s.get(db.Setting, 'preferences').data), 'rules': db.load_rules(s),
                            'scoring': db.load_scoring(s), 'keywords': ['Picker']}
    # Read-only: GET only, and nothing changed.
    assert client.post('/api/settings/export').status_code == 405
    assert client.get('/api/settings/export').json() == blob

def test_export_settings_cli_refuses_a_non_postgres_database(capsys):
    from backend import export_settings
    assert export_settings.main() == 2
    captured = capsys.readouterr()
    assert captured.out == '' and 'docker compose exec -T app python -m backend.export_settings' in captured.err

def test_export_settings_output_is_ascii_and_warns_near_the_variable_limit():
    import json
    from backend.export_settings import dumps, size_warning
    text = dumps({'rule': 'Qualitäts – Prüfstand'})
    assert text.isascii() and json.loads(text) == {'rule': 'Qualitäts – Prüfstand'}
    assert size_warning('x' * 1000) is None
    assert 'close to' in size_warning('x' * 45000) and 'over' in size_warning('x' * 50000)

def test_local_worker_never_sends_telegram_messages(client, monkeypatch):
    import requests
    from pathlib import Path
    from backend import worker
    root = Path(__file__).resolve().parents[1]
    # Only the GitHub Action sends: the worker code path does not reference the notifier at all.
    for path in ('backend/worker.py', 'backend/collection.py', 'Dockerfile', 'compose.yaml'):
        text = (root / path).read_text(encoding='utf-8')
        assert 'automation' not in text and 'TELEGRAM' not in text and 'telegram' not in text.lower(), path
    def forbidden(*args, **kwargs):
        raise AssertionError('the worker made an HTTP request')
    monkeypatch.setattr(requests, 'post', forbidden)
    monkeypatch.setattr(requests.Session, 'request', forbidden)
    import automation.telegram
    monkeypatch.setattr(automation.telegram.Telegram, 'call', forbidden)
    worker.run_once(lambda include_ls: ([sample()], [{'source_site': 'CS / test', 'status': 'Complete'}]))
    with db.Session() as s:
        assert s.scalar(select(db.Run).order_by(db.Run.id.desc())).status == 'Complete'
