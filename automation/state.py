"""What was sent on each Europe/Berlin day: one CSV per day, kept for 30 days."""
import csv, hashlib, json, math, re, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo('Europe/Berlin')
KEEP_DAYS = 30
FILE_PATTERN = re.compile(r'^sent-(\d{4}-\d{2}-\d{2})\.csv$')
# Stored per job so the evening digest can list jobs that are no longer returned by a later scrape.
JOB_FIELDS = ('id', 'source', 'source_site', 'title', 'company', 'location', 'date_posted', 'posted_at', 'job_url', 'job_type', 'job_level',
              'company_industry', 'skills', 'total_score', 'score_max', 'skill_score', 'language_score', 'industry_score', 'location_score',
              'contract_score', 'matched_skills', 'experience_required', 'experience_min_years', 'experience_evidence', 'german_required',
              'german_evidence', 'likely_interested', 'description')
DESCRIPTION_LIMIT = 4000  # keeps 30 days of state, cached after every run, small
TRACKING_PARAMS = re.compile(r'^(utm_.*|gclid|fbclid|mc_cid|mc_eid|trk|trackingid|refid)$', re.IGNORECASE)


def berlin_day(moment):
    """The Europe/Berlin calendar day of an aware datetime."""
    if moment.tzinfo is None:
        raise ValueError('An aware datetime is required.')
    return moment.astimezone(BERLIN).date()


def _text(value):
    if value is None or isinstance(value, float) and math.isnan(value):
        return ''
    if isinstance(value, float) and value.is_integer():
        # pandas reads an ID column with gaps as floats: 123 and 123.0 are the same job.
        return str(int(value))
    return str(value).strip()


def canonical_url(url):
    """Lower-case scheme and host, no fragment, tracking parameters or trailing slash; other parameters sorted."""
    url = _text(url)
    if not url:
        return ''
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return url
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k)))
    host = parts.netloc.lower()
    host = host[:-3] if host.endswith(':80') and parts.scheme.lower() == 'http' else host[:-4] if host.endswith(':443') else host
    return urlunsplit((parts.scheme.lower(), host, parts.path.rstrip('/') or '/', query, ''))


def job_key(row):
    """Source + source job ID (as the app's database identity), else the canonical URL, else title/company/location/date."""
    source = _text(row.get('source_site')) or _text(row.get('company'))
    identifier = _text(row.get('id'))
    if not identifier and canonical_url(row.get('job_url')):
        identifier = 'url:' + canonical_url(row.get('job_url'))
    elif not identifier:
        identifier = 'job:' + '|'.join(_text(row.get(k)).casefold() for k in ('company', 'title', 'location', 'date_posted'))
    return hashlib.sha256(f'{source}|{identifier}'.encode()).hexdigest()


def path_for(state_dir, day):
    return Path(state_dir) / f'sent-{day.isoformat()}.csv'


def compact(row):
    job = {field: row.get(field) for field in JOB_FIELDS if row.get(field) is not None}
    if isinstance(job.get('description'), str) and len(job['description']) > DESCRIPTION_LIMIT:
        job['description'], job['description_truncated'] = job['description'][:DESCRIPTION_LIMIT], True
    return job


def load_day(state_dir, day):
    """{key: {'sent_at': iso, 'job': row}} for one Berlin day; empty when there is no file (first run of the day)."""
    path = path_for(state_dir, day)
    if not path.exists():
        return {}
    csv.field_size_limit(min(sys.maxsize, 2 ** 31 - 1))
    with path.open(newline='', encoding='utf-8') as handle:
        return {line['key']: {'sent_at': line['sent_at'], 'job': json.loads(line['job'])} for line in csv.DictReader(handle)}


def save_day(state_dir, day, entries):
    """Write atomically, so an interrupted run leaves the previous state intact."""
    path = path_for(state_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=['key', 'sent_at', 'job'])
        writer.writeheader()
        for key, entry in entries.items():
            writer.writerow({'key': key, 'sent_at': entry['sent_at'], 'job': json.dumps(entry['job'], ensure_ascii=False, sort_keys=True)})
    temporary.replace(path)


def prune(state_dir, today, keep_days=KEEP_DAYS):
    """Delete day files older than `keep_days`, judged by the date in the file name. Returns the removed paths."""
    removed, cutoff = [], today - timedelta(days=keep_days)
    for path in Path(state_dir).glob('sent-*.csv') if Path(state_dir).exists() else ():
        match = FILE_PATTERN.match(path.name)
        if match and date.fromisoformat(match.group(1)) < cutoff:
            path.unlink()
            removed.append(path)
    return removed


def freshness(row):
    """Posted At when known, else Date Posted, as a UTC timestamp; None when neither parses."""
    for field in ('posted_at', 'date_posted'):
        value = _text(row.get(field))
        if not value:
            continue
        try:
            if re.fullmatch(r'\d{12,}', value):  # epoch milliseconds from pandas
                return int(value) / 1000
            stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError:
            continue
    return None


def rank(rows):
    """Score first, then freshness, as the ranker orders jobs; unknown dates last."""
    def order(row):
        score, fresh = row.get('total_score'), freshness(row)
        score = score if isinstance(score, (int, float)) and not (isinstance(score, float) and math.isnan(score)) else -math.inf
        return (-score, fresh is None, -(fresh or 0))
    return sorted(rows, key=order)


def unique(rows):
    """First row per key, in order."""
    seen, result = set(), []
    for row in rows:
        key = job_key(row)
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def select(mode, found, sent):
    """Jobs to send now. `found`: this run's ranked rows. `sent`: today's state from load_day.

    incremental: only jobs not sent earlier today. daily: every job found today, sent or not.
    """
    found = unique(found)
    new = [row for row in found if job_key(row) not in sent]
    if mode == 'incremental':
        return new, new
    if mode != 'daily':
        raise ValueError(f'Unknown mode: {mode}')
    current = {job_key(row): row for row in found}
    # A job found again now uses this run's fields; jobs no longer listed keep what was stored.
    everything = [current.pop(key, entry['job']) for key, entry in sent.items()] + list(current.values())
    return rank(everything), new


def record(sent, rows, moment):
    """State after delivery: rows not yet recorded today are added with their send time; earlier entries are kept."""
    updated = dict(sent)
    for row in rows:
        updated.setdefault(job_key(row), {'sent_at': moment.astimezone(timezone.utc).isoformat(), 'job': compact(row)})
    return updated
