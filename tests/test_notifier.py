"""Telegram notifier (automation/): selection by Berlin day, state, delivery and settings. No network."""
import hashlib, io, json
from datetime import date, datetime, timedelta, timezone
import pytest
import requests
from automation import scheduled_run, state, telegram
from automation.settings import FORMAT, load_settings
from automation.telegram import MESSAGE_LIMIT, utf16_length

TOKEN = '123456:SECRET-token'
ENV = {'TELEGRAM_BOT_TOKEN': TOKEN, 'TELEGRAM_CHAT_ID': '42'}


def job(name, score=50.0, **extra):
    return {'id': name, 'source_site': 'CS / Test', 'source': 'CS', 'title': f'Data Analyst {name}', 'company': 'Test GmbH',
            'location': 'Cologne', 'job_url': f'https://jobs.example.com/{name}', 'date_posted': '2026-12-17',
            'posted_at': '2026-12-17T07:00:00+00:00', 'total_score': score, 'score_max': 80, 'matched_skills': ['SQL'],
            'description': 'Analyse data.', **extra}


class Response:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, {'ok': True, 'result': {}} if body is None else body

    def json(self):
        return self._body


class FakeTelegram:
    """Records requests.post calls; `fail` makes every call fail."""
    def __init__(self, monkeypatch, fail=None):
        self.calls, self.fail = [], fail
        monkeypatch.setattr(telegram.requests, 'post', self.post)
        monkeypatch.setattr(telegram.time, 'sleep', lambda seconds: None)

    def post(self, url, data=None, files=None, timeout=None):
        method = url.rsplit('/', 1)[1]
        self.calls.append({'method': method, 'url': url, 'data': data, 'files': files})
        if self.fail == 'connection':
            raise requests.ConnectionError(f"HTTPSConnectionPool(host='api.telegram.org'): Max retries exceeded with url: /bot{TOKEN}/{method}")
        if self.fail == 'rejected':
            return Response(400, {'ok': False, 'description': 'Bad Request: chat not found'})
        return Response()

    def methods(self):
        return [call['method'] for call in self.calls]

    def texts(self):
        return [call['data']['text'] for call in self.calls if call['method'] == 'sendMessage']


def berlin(text):
    return datetime.fromisoformat(text).replace(tzinfo=state.BERLIN)


def notify(tmp_path, mode, moment, rows, sites=None, env=ENV, out=None, dry_run=False):
    collected = []
    def collect(settings, include_ls):
        collected.append((settings, include_ls))
        return [dict(row) for row in rows], sites if sites is not None else [{'source_site': 'CS / Test', 'status': 'Complete'}]
    code = scheduled_run.run(mode, tmp_path, now=moment, env=dict(env), collect=collect, out=out or io.StringIO(), dry_run=dry_run)
    return code, collected


def sent_ids(day_dir, day):
    return sorted(entry['job']['id'] for entry in state.load_day(day_dir, day).values())


# ---------- selection across runs in one Berlin day ----------

def test_incremental_sends_only_unsent_jobs_and_daily_sends_the_whole_day(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    day = date(2026, 12, 17)
    assert notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a'), job('b')])[0] == 0
    assert bot.methods() == ['sendDocument', 'sendMessage'] and sent_ids(tmp_path, day) == ['a', 'b']
    assert bot.texts()[0].startswith('<b>New jobs — likely interested — 2026-12-17</b>')

    bot.calls.clear()
    notify(tmp_path, 'incremental', berlin('2026-12-17T09:17'), [job('a'), job('b'), job('c', 70)])
    assert bot.methods() == ['sendDocument', 'sendMessage']
    assert 'Data Analyst c' in bot.texts()[0] and 'Data Analyst a' not in bot.texts()[0]
    assert sent_ids(tmp_path, day) == ['a', 'b', 'c']

    bot.calls.clear()
    notify(tmp_path, 'incremental', berlin('2026-12-17T10:17'), [job('a'), job('c')])
    assert bot.methods() == ['sendMessage'] and bot.texts()[0].startswith('<b>No new jobs — 2026-12-17 10:17</b>')

    # The evening digest lists every job of the day, also those a later scrape no longer returns ("b"), plus new ones ("d").
    bot.calls.clear()
    notify(tmp_path, 'daily', berlin('2026-12-17T19:10'), [job('a'), job('d', 10)])
    assert bot.methods() == ['sendDocument', 'sendMessage']
    digest = bot.texts()[0]
    assert digest.startswith('<b>Full-day digest — likely interested — 2026-12-17</b>')
    assert all(f'Data Analyst {name}' in digest for name in 'abcd')
    assert digest.index('Data Analyst c') < digest.index('Data Analyst a') < digest.index('Data Analyst d')  # ranked by score
    assert sent_ids(tmp_path, day) == ['a', 'b', 'c', 'd']

    filename, content, mime = bot.calls[0]['files']['document']
    assert (filename, mime) == ('job-scout_digest_2026-12-17.html', 'text/html')
    page = content.decode('utf-8')
    assert page_titles(page) == ['Data Analyst c', 'Data Analyst a', 'Data Analyst b', 'Data Analyst d']
    # Only "d" was first sent in this digest; "b" came from the state alone and still renders in full.
    assert page.count('New this run') == 1 and page.index('New this run') > page.index('Data Analyst d')


def test_daily_digest_without_jobs_sends_a_status_message(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    notify(tmp_path, 'daily', berlin('2026-12-17T19:10'), [])
    assert bot.methods() == ['sendMessage'] and 'No jobs were found today' in bot.texts()[0]


def test_berlin_midnight_starts_a_new_day(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    # 22:59 UTC is 23:59 in Berlin (CET); 23:01 UTC is already 00:01 on the next Berlin day.
    notify(tmp_path, 'incremental', datetime(2026, 12, 17, 22, 59, tzinfo=timezone.utc), [job('a')])
    bot.calls.clear()
    notify(tmp_path, 'incremental', datetime(2026, 12, 17, 23, 1, tzinfo=timezone.utc), [job('a')])
    assert bot.methods() == ['sendDocument', 'sendMessage']
    assert sent_ids(tmp_path, date(2026, 12, 17)) == ['a'] and sent_ids(tmp_path, date(2026, 12, 18)) == ['a']


@pytest.mark.parametrize('day, before, after', [
    # Spring forward: 02:00 CET becomes 03:00 CEST on 29 March 2026.
    (date(2026, 3, 29), datetime(2026, 3, 29, 0, 30, tzinfo=timezone.utc), datetime(2026, 3, 29, 1, 30, tzinfo=timezone.utc)),
    # Fall back: 03:00 CEST becomes 02:00 CET on 25 October 2026; 02:30 happens twice.
    (date(2026, 10, 25), datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc), datetime(2026, 10, 25, 1, 30, tzinfo=timezone.utc)),
])
def test_dst_change_keeps_one_berlin_day(tmp_path, monkeypatch, day, before, after):
    bot = FakeTelegram(monkeypatch)
    assert state.berlin_day(before) == state.berlin_day(after) == day
    notify(tmp_path, 'incremental', before, [job('a')])
    bot.calls.clear()
    notify(tmp_path, 'incremental', after, [job('a'), job('b')])
    assert 'Data Analyst b' in bot.texts()[0] and 'Data Analyst a' not in bot.texts()[0]
    assert sent_ids(tmp_path, day) == ['a', 'b']


def test_berlin_day_boundary_follows_the_utc_offset():
    # 22:30 UTC is 23:30 the same day in winter (CET, UTC+1) but 00:30 the next day in summer (CEST, UTC+2).
    assert state.berlin_day(datetime(2026, 3, 28, 22, 30, tzinfo=timezone.utc)) == date(2026, 3, 28)
    assert state.berlin_day(datetime(2026, 3, 29, 22, 30, tzinfo=timezone.utc)) == date(2026, 3, 30)
    assert state.berlin_day(datetime(2026, 10, 25, 22, 30, tzinfo=timezone.utc)) == date(2026, 10, 25)
    with pytest.raises(ValueError):
        state.berlin_day(datetime(2026, 3, 28, 22, 30))


# ---------- dedupe key ----------

def test_dedupe_key_fallbacks():
    key = state.job_key
    base = {'source_site': 'CS / Airbus', 'company': 'Airbus', 'title': 'Analyst', 'location': 'Hamburg', 'date_posted': '2026-12-17'}
    # 1. Source + source ID, the same hash as the app's database identity; the URL does not matter then.
    assert key({**base, 'id': 'R-1', 'job_url': 'https://a.example/1'}) == key({**base, 'id': 'R-1', 'job_url': 'https://a.example/other'})
    assert key({**base, 'id': 'R-1'}) == hashlib.sha256('CS / Airbus|R-1'.encode()).hexdigest()
    assert key({**base, 'id': 123}) == key({**base, 'id': 123.0}) == key({**base, 'id': '123'})
    assert key({**base, 'id': 'R-1'}) != key({**base, 'id': 'R-1', 'source_site': 'CS / Lufthansa'})
    # 2. Canonical URL: case of scheme/host, fragment, tracking parameters, trailing slash and parameter order are ignored.
    url = {**base, 'id': None, 'job_url': 'https://jobs.example.com/job/7?lang=en&team=data'}
    same = {**base, 'id': float('nan'), 'job_url': 'HTTPS://Jobs.Example.com/job/7/?team=data&utm_source=linkedin&lang=en#apply'}
    assert key(url) == key(same)
    assert key(url) != key({**url, 'job_url': 'https://jobs.example.com/job/8?lang=en&team=data'})
    assert key(url) != key({**url, 'job_url': 'https://jobs.example.com/job/7?lang=de&team=data'})
    # 3. Title, company, location and date, ignoring case.
    plain = {**base, 'id': '', 'job_url': ''}
    assert key(plain) == key({**plain, 'title': 'ANALYST '})
    assert key(plain) != key({**plain, 'date_posted': '2026-12-18'})
    assert key(plain) != key({**plain, 'location': 'Bremen'})


def test_duplicate_rows_in_one_scrape_are_sent_once(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a'), job('a', job_url='https://jobs.example.com/a?utm_medium=x')])
    assert bot.texts()[0].count('Data Analyst a') == 1


# ---------- delivery and state ----------

@pytest.mark.parametrize('failure', ['rejected', 'connection'])
def test_state_is_not_written_when_telegram_fails(tmp_path, monkeypatch, capsys, failure):
    bot = FakeTelegram(monkeypatch, fail=failure)
    assert notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a')])[0] == 1
    assert bot.calls and not list(tmp_path.glob('sent-*.csv'))
    assert TOKEN not in capsys.readouterr().err
    # The next run, with Telegram working again, sends the same job.
    bot.fail = None
    bot.calls.clear()
    assert notify(tmp_path, 'incremental', berlin('2026-12-17T09:17'), [job('a')])[0] == 0
    assert 'Data Analyst a' in bot.texts()[0] and sent_ids(tmp_path, date(2026, 12, 17)) == ['a']


def test_partial_delivery_failure_keeps_state(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    original = bot.post
    def post(url, **kwargs):
        response = original(url, **kwargs)
        return Response(400, {'ok': False, 'description': 'Bad Request'}) if url.endswith('sendMessage') else response
    monkeypatch.setattr(telegram.requests, 'post', post)
    assert notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a')])[0] == 1
    assert bot.methods() == ['sendDocument', 'sendMessage'] and not list(tmp_path.glob('sent-*.csv'))


def test_rate_limit_is_retried(monkeypatch):
    responses = [Response(429, {'ok': False, 'parameters': {'retry_after': 3}}), Response()]
    waits = []
    monkeypatch.setattr(telegram.requests, 'post', lambda *args, **kwargs: responses.pop(0))
    telegram.Telegram(TOKEN, '42', sleep=waits.append).send_message('hi')
    assert waits == [4] and not responses


def test_no_new_jobs_sends_a_status_message_and_no_document(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [])
    assert bot.methods() == ['sendMessage'] and 'No new jobs' in bot.texts()[0]
    assert bot.calls[0]['data']['parse_mode'] == 'HTML' and bot.calls[0]['data']['chat_id'] == '42'


def test_every_source_failing_is_an_error_not_a_quiet_hour(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    sites = [{'source_site': name, 'status': 'Failed'} for name in ('CS / A', 'CS / B')]
    assert notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [], sites=sites)[0] == 1
    assert not bot.calls and not list(tmp_path.glob('sent-*.csv'))


def test_some_sources_failing_is_reported_in_the_caption(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    sites = [{'source_site': 'CS / A', 'status': 'Failed'}, {'source_site': 'CS / B', 'status': 'Complete'}]
    notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a')], sites=sites)
    assert '1 of 2 sources failed' in bot.calls[0]['data']['caption']


def test_missing_credentials_fail_before_scraping(tmp_path, monkeypatch):
    FakeTelegram(monkeypatch)
    for env in ({}, {'TELEGRAM_BOT_TOKEN': TOKEN}, {'TELEGRAM_CHAT_ID': '42', 'TELEGRAM_BOT_TOKEN': ' '}):
        with pytest.raises(scheduled_run.ConfigError, match='TELEGRAM_'):
            notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a')], env=env)
    monkeypatch.delenv('TELEGRAM_BOT_TOKEN', raising=False)
    monkeypatch.delenv('TELEGRAM_CHAT_ID', raising=False)
    monkeypatch.setattr(scheduled_run, 'default_collect', lambda *args: pytest.fail('scraped without credentials'))
    assert scheduled_run.main(['--mode', 'incremental', '--state-dir', str(tmp_path)]) == 2


def test_dry_run_prints_payloads_without_token_or_state(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    out = io.StringIO()
    assert notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a')], env={}, out=out, dry_run=True)[0] == 0
    # The run itself does not touch state or Telegram; it prints each request.
    assert not bot.calls and not list(tmp_path.glob('sent-*.csv'))
    assert '"method": "sendDocument"' in out.getvalue() and '"method": "sendMessage"' in out.getvalue()


def test_state_files_older_than_30_days_are_pruned(tmp_path):
    today = date(2026, 12, 17)
    for offset in (0, 29, 30, 31, 60):
        state.save_day(tmp_path, today - timedelta(days=offset), {})
    (tmp_path / 'notes.txt').write_text('keep')
    removed = state.prune(tmp_path, today)
    assert sorted(path.name for path in removed) == ['sent-2026-10-18.csv', 'sent-2026-11-16.csv']
    assert sorted(path.name for path in tmp_path.iterdir()) == ['notes.txt', 'sent-2026-11-17.csv', 'sent-2026-11-18.csv', 'sent-2026-12-17.csv']


def test_state_round_trips_text_with_commas_quotes_and_newlines(tmp_path):
    row = job('a', title='Analyst, "Data"\nTeam', description='x' * 10000)
    state.save_day(tmp_path, date(2026, 12, 17), state.record({}, [row], berlin('2026-12-17T08:17')))
    entry = next(iter(state.load_day(tmp_path, date(2026, 12, 17)).values()))
    assert entry['job']['title'] == 'Analyst, "Data"\nTeam' and len(entry['job']['description']) == state.DESCRIPTION_LIMIT
    assert entry['sent_at'] == '2026-12-17T07:17:00+00:00'


# ---------- message formatting ----------

def test_messages_are_chunked_under_the_limit_and_escape_job_fields():
    rows = [job(str(number), title=f'<script>alert({number})</script> & Analyst ' + 'ü' * 150, company='A&B <GmbH>',
                job_url=f'https://jobs.example.com/{number}?a=1&b="2"') for number in range(60)]
    for row in rows:
        row['likely_interested'] = True
    messages = telegram.job_messages('incremental', date(2026, 12, 17), rows, 60)
    assert len(messages) > 1
    assert all(utf16_length(text) <= MESSAGE_LIMIT and len(text) <= MESSAGE_LIMIT for text in messages)
    assert all(text.startswith(f'<b>New jobs — likely interested — 2026-12-17 ({index}/{len(messages)})</b>') for index, text in enumerate(messages, 1))
    joined = '\n'.join(messages)
    assert '<script>' not in joined and '&lt;script&gt;alert(0)&lt;/script&gt; &amp; Analyst' in joined
    assert 'A&amp;B &lt;GmbH&gt;' in joined and 'href="https://jobs.example.com/0?a=1&amp;b=&quot;2&quot;"' in joined
    assert all(f'alert({number})' in joined for number in range(60))  # every job is listed once
    assert joined.count('Open job') == 60


def test_only_likely_interested_jobs_are_listed(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a'), job('b', title='Warehouse Picker'), job('c', title='Senior Data Analyst Backend')])
    text = bot.texts()[0]
    # "Backend" is a not-interested title; "Warehouse Picker" matches no interested pattern.
    assert 'Data Analyst a' in text and 'Warehouse' not in text and 'Backend' not in text
    assert '1 of 3 new jobs look relevant' in text
    assert 'Score 50.0/80 · Posted 2026-12-17 08:00' in text  # posting time shown in Berlin time


def test_no_likely_interested_jobs_still_sends_the_workbook(tmp_path, monkeypatch):
    bot = FakeTelegram(monkeypatch)
    notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('b', title='Warehouse Picker')])
    assert bot.methods() == ['sendDocument', 'sendMessage'] and 'None of the 1 new jobs matched' in bot.texts()[0]


def test_workbook_on_request_is_formula_safe(tmp_path, monkeypatch):
    import openpyxl
    bot = FakeTelegram(monkeypatch)
    notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a', title='=HYPERLINK("http://evil.example","Data Analyst")')],
           env={**ENV, 'NOTIFY_ATTACHMENTS': 'html, xlsx'})
    assert bot.methods() == ['sendDocument', 'sendDocument', 'sendMessage']
    page, workbook = (call['files']['document'] for call in bot.calls[:2])
    assert page[0] == 'job-scout_2026-12-17_0817.html' and workbook[0] == 'job-scout_2026-12-17_0817.xlsx'
    assert workbook[2].endswith('spreadsheetml.sheet') and 'in the attached files' in bot.texts()[0]
    assert bot.calls[0]['data']['caption'] and not bot.calls[1]['data']['caption']  # one caption for the pair
    cell = openpyxl.load_workbook(io.BytesIO(workbook[1])).active['B2']
    assert cell.data_type == 's' and cell.value.startswith('=HYPERLINK')


@pytest.mark.parametrize('value', ['', 'pdf', 'html,csv'])
def test_unknown_attachment_kind_fails_before_scraping(tmp_path, value):
    with pytest.raises(scheduled_run.ConfigError, match='NOTIFY_ATTACHMENTS'):
        scheduled_run.run('incremental', tmp_path, dry_run=True, env={'NOTIFY_ATTACHMENTS': value},
                          collect=lambda *args: pytest.fail('scraped with a bad setting'))


# ---------- the phone page ----------

def page_titles(page):
    import re
    return [re.sub(r'<[^>]+>', '', title) for title in re.findall(r'<h3>(.*?)</h3>', page)]


def render(rows, mode='incremental', **kwargs):
    from automation.page import job_page
    return job_page(mode, berlin('2026-12-17T08:17'), rows, **kwargs).decode('utf-8')


def test_page_is_self_contained_and_escapes_scraped_text():
    import re
    evil = job('a', title='<script>alert(1)</script> Analyst', company='<img src=x onerror=alert(2)>', location='"Köln"',
               description='<p>Hello</p><script>alert(3)</script><ul><li>Python &amp; SQL</li></ul>', company_industry='<b>Aero</b>',
               experience_evidence='<svg onload=alert(4)>', matched_skills=['<i>SQL</i>'])
    page = render([evil, job('b', job_url='javascript:alert(5)'), job('c', job_url='data:text/html,hi')])
    lowered = page.lower()
    # Nothing runs and nothing is fetched: no scripts, external files, event handlers or javascript: links.
    assert '<script' not in lowered and '<link' not in lowered and '<img' not in lowered and '<svg' not in lowered
    tags = re.findall(r'<[a-z][^>]*>', lowered)  # real tags only; escaped text has no raw "<"
    assert {re.match(r'<([a-z0-9]+)', tag)[1] for tag in tags} <= {'html', 'head', 'meta', 'title', 'style', 'body', 'div', 'header', 'p', 'h1', 'h2',
                                                                  'h3', 'h4', 'nav', 'a', 'span', 'section', 'article', 'b', 'small', 'details',
                                                                  'summary', 'ul', 'li', 'footer'}
    assert not any(re.search(r'\s(src|on\w+)=', tag) for tag in tags)
    assert not re.search(r'href="(?!https?://|#)', lowered)
    assert "default-src 'none'" in page and 'name="viewport"' in page
    assert '&lt;script&gt;alert(1)&lt;/script&gt; Analyst' in page and '&lt;img src=x onerror=alert(2)&gt;' in page
    assert '&quot;Köln&quot;' in page and 'Industry: &lt;b&gt;Aero&lt;/b&gt;' in page
    # The description is formatted like the app (the same parser), with its scripts dropped.
    assert '<li>Python &amp; SQL</li>' in page and 'alert(3)' not in page
    assert page.count('href="https://jobs.example.com/a"') == 2  # title and Open job button
    assert page.count('Open job') == 1  # b and c have no usable link


def test_page_lists_every_job_once_in_two_sections():
    rows = [dict(job(name, 80 - number), likely_interested=name in 'bd') for number, name in enumerate('abcde')]
    page = render(rows)
    assert page_titles(page) == ['Data Analyst b', 'Data Analyst d', 'Data Analyst a', 'Data Analyst c', 'Data Analyst e']
    assert '5 jobs · 2 likely interested' in page
    assert '<h2>Likely interested <span>2</span></h2>' in page and '<h2>Other jobs <span>3</span></h2>' in page
    assert '#2 overall' in page and 'Posted 2026-12-17 08:00' in page and '>80<small>of 80</small>' in page


def test_page_renders_jobs_with_missing_fields():
    page = render([{'title': 'Engineer', 'likely_interested': True}, {}])
    assert page_titles(page) == ['Engineer', 'Untitled']
    assert 'Company not stated' in page and 'Industry: Not stated' in page and 'No description available.' in page
    empty = render([job('a')])
    assert 'No jobs matched your likely-interested titles.' in empty


def test_shortened_descriptions_say_so(tmp_path):
    row = job('a', description='word ' * 2000)
    stored = state.record({}, [row], berlin('2026-12-17T08:17'))
    carried = next(iter(stored.values()))['job']
    assert carried['description_truncated'] and len(carried['description']) == state.DESCRIPTION_LIMIT
    assert 'Description shortened' in render([carried]) and 'Description shortened' not in render([job('b')])


# ---------- settings ----------

def blob(**changes):
    from backend.preferences import load_preferences
    return {'format': FORMAT, 'preferences': load_preferences({}), 'builtin_filters': {}, 'ranking': {}, 'title_exclusions': ['cashier'], **changes}


def test_valid_settings_blob_is_used(tmp_path, monkeypatch):
    from backend.preferences import load_preferences
    prefs = {**load_preferences({}), 'search_terms': ['CFD engineer'], 'countries': ['Germany', 'Austria'], 'posted_within_days': 3}
    raw = json.dumps(blob(preferences=prefs, builtin_filters={'interested_titles': ['cfd']}, ranking={'contract': {'permanent': 5, 'fixed_term': 5, 'part_time': 0}},
                          title_exclusions=['Picker']))
    settings, warnings = load_settings(raw)
    assert not warnings
    assert settings['preferences']['search_terms'] == ['CFD engineer'] and settings['preferences']['posted_within_days'] == 3
    assert settings['rules']['interested_titles'] == ['cfd'] and settings['rules']['excluded_titles']  # other lists keep defaults
    assert settings['scoring']['contract']['permanent'] == 5 and settings['scoring']['skills']['max_points'] == 40
    assert settings['keywords'] == ['Picker']
    # The run scrapes with these settings and marks interest with the custom rules.
    bot = FakeTelegram(monkeypatch)
    code, collected = notify(tmp_path, 'incremental', berlin('2026-12-17T08:17'), [job('a'), job('b', title='CFD Engineer')],
                             env={**ENV, 'JOB_SCOUT_SETTINGS': raw, 'INCLUDE_JOB_BOARDS': 'true'})
    assert code == 0 and collected[0][0]['preferences']['countries'] == ['Germany', 'Austria'] and collected[0][1] is True
    assert 'CFD Engineer' in bot.texts()[0] and 'Data Analyst a' not in bot.texts()[0]


def test_partial_blob_fills_in_defaults():
    settings, warnings = load_settings(json.dumps({'format': FORMAT, 'preferences': {'search_terms': ['Only this']}}))
    assert not warnings and settings['preferences']['search_terms'] == ['Only this']
    assert settings['preferences']['countries'] == ['Germany'] and settings['rules']['interested_titles']


@pytest.mark.parametrize('raw', [None, '', '{not json', '[]', json.dumps({'preferences': {}}),
                                 json.dumps(blob(builtin_filters={'excluded_titles': ['(unclosed']})),
                                 json.dumps(blob(preferences={'enabled_sites': ['workday_sites:Atlantis']})),
                                 json.dumps(blob(preferences={'posted_within_days': 0})),
                                 json.dumps(blob(ranking={'location': {'tiers': [{'label': 'x', 'terms': [], 'points': 500}]}})),
                                 json.dumps(blob(title_exclusions='cashier')), json.dumps(blob(preferences=[]))])
def test_invalid_or_missing_settings_fall_back_to_defaults(raw):
    from automation.settings import defaults
    settings, warnings = load_settings(raw)
    assert settings == defaults() and len(warnings) == 1 and 'default' in warnings[0]
    # Warnings name fields, never the values (Actions logs are public).
    assert '(unclosed' not in warnings[0] and 'Atlantis' not in warnings[0]


def test_unknown_mode_is_rejected(tmp_path):
    with pytest.raises(scheduled_run.ConfigError):
        scheduled_run.run('weekly', tmp_path, dry_run=True, env={}, collect=lambda *args: ([], []))


def test_scraper_output_never_reaches_the_public_log(tmp_path, monkeypatch, capsys):
    import logging
    FakeTelegram(monkeypatch)
    def collect(settings, include_ls):
        print('    ! Detail fetch failed for https://jobs.example.com/secret-dream-job')
        logging.getLogger('scraper.platform').warning('skipping secret-dream-job')
        return [job('a', title='Secret Dream Job Analyst')], [{'source_site': 'CS / Test', 'status': 'Failed'}, {'source_site': 'CS / B', 'status': 'Complete'}]
    assert scheduled_run.run('incremental', tmp_path, now=berlin('2026-12-17T08:17'), env=dict(ENV), collect=collect) == 0
    captured = capsys.readouterr()
    assert 'secret' not in (captured.out + captured.err).lower()
    assert 'Failed sources: CS / Test' in captured.err
    # A dry run shows the scraper output on stderr and keeps stdout for the payloads.
    out = io.StringIO()
    assert scheduled_run.run('incremental', tmp_path, now=berlin('2026-12-17T08:17'), env={}, collect=collect, out=out, dry_run=True) == 0
    assert 'secret-dream-job' in capsys.readouterr().err and out.getvalue().lstrip().startswith('{')


def test_page_tidies_markdown_and_evidence():
    page = render([job('a', description='**Your tasks**\n- Build **dashboards**\nMore text', experience_evidence='* 2 years in BI | *Experience** with SQL',
                       german_evidence='Fluent German')])
    assert '<h4>Your tasks</h4>' in page and '<li>Build dashboards</li>' in page and '**' not in page
    assert '<ul><li>2 years in BI</li><li>Experience with SQL</li></ul>' in page and '<p>Fluent German</p>' in page


def test_dry_run_can_save_the_page(tmp_path, monkeypatch):
    FakeTelegram(monkeypatch)
    collect = lambda settings, include_ls: ([job('a')], [{'source_site': 'CS / Test', 'status': 'Complete'}])
    assert scheduled_run.run('incremental', tmp_path / 'state', now=berlin('2026-12-17T08:17'), env={}, collect=collect,
                             out=io.StringIO(), dry_run=True, save_dir=tmp_path / 'preview') == 0
    saved = tmp_path / 'preview' / 'job-scout_2026-12-17_0817.html'
    assert 'Data Analyst a' in saved.read_text(encoding='utf-8') and not (tmp_path / 'state').exists()
