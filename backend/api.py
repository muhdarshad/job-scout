import io, os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from .tracking import assign, undo
from scraper.job_rules import default_rules
from scraper.job_scoring import default_scoring, max_total, methodology_lines
from scraper.job_countries import COUNTRIES
from .preferences import ExclusionsEdit, Preferences, catalog, defaults as preference_defaults, load_preferences
from .db import Job, Run, Setting, Session, init, load_rules, load_scoring, rescore, serialize

@asynccontextmanager
async def lifespan(app):
    init()
    if os.getenv('DEMO_MODE') == '1':
        from .seed import seed
        seed()
    yield

app = FastAPI(title='Job Scout', lifespan=lifespan)

@app.middleware('http')
async def same_origin(request: Request, call_next):
    origin = request.headers.get('origin')
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and origin and origin.rstrip('/') != str(request.base_url).rstrip('/'):
        # Vite forwards the original Host; Docker serves the app on the API origin.
        from urllib.parse import urlsplit
        if urlsplit(origin).netloc != request.headers.get('host'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail': 'Cross-origin writes are not allowed'}, status_code=403)
    return await call_next(request)

@app.get('/api/health')
def health():
    with Session() as s:
        s.execute(select(Setting.key).limit(1))
    return {'ok': True}

@app.get('/api/state')
def state():
    with Session() as s:
        runs = s.scalars(select(Run).order_by(Run.id.desc()).limit(20)).all()
        keywords, rules, scoring = s.get(Setting, 'title_exclusions').data, load_rules(s), load_scoring(s)
        return {'jobs': [serialize(j, keywords, rules) for j in s.scalars(select(Job))],
                'title_exclusions': keywords, 'preferences':load_preferences(s.get(Setting, 'preferences').data), 'sites':catalog(), 'countries':list(COUNTRIES), 'preference_defaults':preference_defaults(),
                'ranking':scoring, 'ranking_defaults':default_scoring(), 'score_max':max_total(scoring), 'methodology':methodology_lines(scoring), 'builtin_filters':rules, 'builtin_filter_defaults':default_rules(), 'can_undo':bool(s.get(Setting, 'last_assignment').data),
                'statuses': s.get(Setting, 'statuses').data, 'schedule': s.get(Setting, 'schedule').data,
                'requested': s.get(Setting, 'run_requested').data,
                'stopping': bool(runs) and runs[0].status == 'Running' and s.get(Setting, 'stop_requested').data == runs[0].id, 'demo': os.getenv('DEMO_MODE') == '1',
                'runs': [{'id': r.id, 'started': r.started, 'finished': r.finished, 'status': r.status, 'details': r.details} for r in runs]}

class JobEdit(BaseModel):
    status: str = Field(min_length=1, max_length=80)
    notes: str = Field(max_length=20000)
    version: int

@app.patch('/api/jobs/{key}')
def edit(key: str, body: JobEdit):
    with Session.begin() as s:
        from types import SimpleNamespace
        assign(s, [SimpleNamespace(key=key, version=body.version)], body.status, body.notes)
        return serialize(s.get(Job, key), s.get(Setting, 'title_exclusions').data, load_rules(s))

class BulkJob(BaseModel):
    key: str = Field(min_length=64, max_length=64)
    version: int = Field(ge=1)

class BulkStatusEdit(BaseModel):
    jobs: list[BulkJob] = Field(min_length=1, max_length=1000)
    status: str = Field(min_length=1, max_length=80)

@app.post('/api/jobs/bulk-status')
def bulk_status(body: BulkStatusEdit):
    if len({job.key for job in body.jobs}) != len(body.jobs):
        raise HTTPException(400, 'Duplicate job selection')
    # One transaction: a stale/missing row rolls back the entire batch.
    with Session.begin() as s:
        assign(s, body.jobs, body.status)
    return {'updated': len(body.jobs)}

@app.post('/api/jobs/undo')
def undo_assignment():
    with Session.begin() as s:
        return {'updated':undo(s)}

@app.put('/api/preferences')
def preferences(body: Preferences):
    with Session.begin() as s:
        previous = (load_preferences(s.get(Setting, 'preferences').data)['skills'], load_scoring(s))
        data = body.model_dump(exclude={'builtin_filters', 'ranking'})
        if data['job_board_search'] is None:
            data.pop('job_board_search')
        s.get(Setting, 'preferences').data = data
        for key, model in (('builtin_filters', body.builtin_filters), ('ranking', body.ranking)):
            if model is not None:
                row = s.get(Setting, key)
                if row is None:
                    s.add(Setting(key=key, data=model.overrides()))
                else:
                    row.data = model.overrides()
        s.flush()
        # Demo jobs carry illustrative scores without the text needed to recompute them.
        if os.getenv('DEMO_MODE') != '1' and (body.skills, load_scoring(s)) != previous:
            rescore(s, body.skills, load_scoring(s))
    return body

@app.put('/api/title-exclusions')
def title_exclusions(body: ExclusionsEdit):
    with Session.begin() as s:
        s.get(Setting, 'title_exclusions').data = body.keywords
    return body

class StatusEdit(BaseModel):
    old: str | None = None
    name: str = Field(min_length=1, max_length=80)

@app.post('/api/statuses')
def statuses(body: StatusEdit):
    name = body.name.strip()
    with Session.begin() as s:
        setting = s.get(Setting, 'statuses', with_for_update=True)
        values = list(setting.data)
        if not name or name in values or len(values) >= 20 and not body.old:
            raise HTTPException(400, 'Use a unique status name (maximum 20 statuses).')
        if body.old:
            if body.old in ('New', 'Not interested', 'Not fit') or body.old not in values:
                raise HTTPException(400, 'This status cannot be renamed.')
            values[values.index(body.old)] = name
            s.execute(update(Job).where(Job.status == body.old).values(status=name, version=Job.version + 1))
        else:
            values.append(name)
        setting.data = values
        return values

class ScheduleEdit(BaseModel):
    enabled: bool
    interval_minutes: int = Field(ge=30, le=1440)
    include_ls: bool

@app.put('/api/schedule')
def schedule(body: ScheduleEdit):
    with Session.begin() as s:
        s.get(Setting, 'schedule').data = body.model_dump()
    return body

@app.post('/api/scrape')
def scrape():
    if os.getenv('DEMO_MODE') == '1':
        raise HTTPException(400, 'Live scraping is disabled in the demo preview. Run Docker locally to scrape.')
    with Session.begin() as s:
        s.get(Setting, 'run_requested').data = True
    return {'queued': True}

@app.post('/api/scrape/stop')
def stop_scrape():
    """Stop the running scrape at its sources' next checkpoint, and cancel a queued one."""
    if os.getenv('DEMO_MODE') == '1':
        raise HTTPException(400, 'Live scraping is disabled in the demo preview.')
    with Session.begin() as s:
        running = s.scalar(select(Run).where(Run.status == 'Running').order_by(Run.id.desc()).limit(1))
        queued = s.get(Setting, 'run_requested')
        if running is None and not queued.data:
            raise HTTPException(409, 'No scrape is running or queued.')
        cancelled = bool(queued.data)
        queued.data = False
        if running is not None:
            s.get(Setting, 'stop_requested').data = running.id
        return {'stopping': running is not None, 'cancelled_queue': cancelled}

class ExportSelection(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=1000)
    filename: str | None = Field(default=None, pattern=r'^jobscope_\d{4}_\d{6}\.xlsx$')

    @field_validator('keys')
    @classmethod
    def valid_keys(cls, keys):
        import re
        if len(set(keys)) != len(keys) or any(not re.fullmatch(r'[0-9a-f]{64}', key) for key in keys):
            raise ValueError('Select unique, valid jobs.')
        return keys

@app.post('/api/export')
def export(body: ExportSelection):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from .excel import safe_workbook
    filename = body.filename or datetime.now(ZoneInfo('Europe/Berlin')).strftime('jobscope_%H%M_%d%m%y.xlsx')
    columns = ['title', 'company', 'location', 'total_score', 'experience_required', 'german_required', 'status', 'notes', 'job_url', 'first_seen', 'last_seen', 'scraped_at', 'first_scraped_at', 'likely_interested', 'excluded_keyword', 'description']
    with Session() as s:
        keywords, rules = s.get(Setting, 'title_exclusions').data, load_rules(s)
        rows = [serialize(job, keywords, rules) for job in s.scalars(select(Job).where(Job.key.in_(body.keys)))]
        if len(rows) != len(body.keys):
            raise HTTPException(409, 'Some selected jobs no longer exist. Refresh and select again.')
    data = io.BytesIO(safe_workbook(rows, columns, sheet_title='Jobs'))
    return StreamingResponse(data, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers={'Content-Disposition': f'attachment; filename="{filename}"'})

@app.get('/api/settings/export')
def settings_export():
    """Read-only: the settings blob for the GitHub Actions variable JOB_SCOUT_SETTINGS."""
    from .export_settings import settings_blob
    with Session() as s:
        return settings_blob(s)

if Path('dist/client').exists():
    app.mount('/', StaticFiles(directory='dist/client', html=True), name='web')
