"""Scrape, rank and send new jobs to Telegram. Run by .github/workflows/telegram_notifications.yml.

    python -m automation.scheduled_run --mode incremental --state-dir .telegram-state
    python -m automation.scheduled_run --mode daily --state-dir .telegram-state
    python -m automation.scheduled_run --mode incremental --state-dir /tmp/state --dry-run --save-attachments preview

NOTIFY_ATTACHMENTS picks the attached files: html (default, a page for phones), xlsx, or html,xlsx.

incremental: jobs not sent earlier on the same Europe/Berlin day. daily: every job found that day.
State is written only after Telegram accepted every message, so a failed delivery is retried next run.
GitHub Actions logs are public for a public repository: outside --dry-run the scraper's own output is
discarded and only counts and failed portal names are logged.
"""
import argparse, contextlib, io, json, logging, os, sys
from datetime import datetime, timezone
from pathlib import Path
from . import state as day_state
from .settings import load_settings
from .telegram import BERLIN, Telegram, TelegramError, job_messages, posted_label, status_message

TRUE = {'1', 'true', 'yes', 'on'}
# What each run attaches: a phone-friendly page (default), the Excel workbook, or both ("html,xlsx").
ATTACHMENTS = {'html': ('text/html', 'the attached page'), 'xlsx': ('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'the attached workbook')}
WORKBOOK_COLUMNS = ('Rank', 'Title', 'Company', 'Location', 'Score', 'Score max', 'Likely interested', 'Posted (Berlin)', 'Matched skills',
                    'Experience required', 'German required', 'Job type', 'Source', 'Website', 'Job URL', 'First sent (Berlin)', 'Description')


class ConfigError(RuntimeError):
    pass


def log(message):
    print(f'[telegram-notifier] {message}', file=sys.stderr, flush=True)


def default_collect(settings, include_ls):
    from backend.collection import collect_jobs
    return collect_jobs(settings['preferences'], settings['rules'], settings['scoring'], settings['keywords'], include_ls)


def credentials(env):
    token, chat_id = (env.get(name, '').strip() for name in ('TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID'))
    missing = [name for name, value in (('TELEGRAM_BOT_TOKEN', token), ('TELEGRAM_CHAT_ID', chat_id)) if not value]
    if missing:
        raise ConfigError(f'Missing environment variable(s): {", ".join(missing)}. Add them as repository secrets '
                          '(Settings → Secrets and variables → Actions), or use --dry-run.')
    return token, chat_id


def attachment_kinds(env):
    kinds = [kind.strip().lower() for kind in env.get('NOTIFY_ATTACHMENTS', 'html').split(',') if kind.strip()]
    unknown = sorted(set(kinds) - set(ATTACHMENTS))
    if not kinds or unknown:
        raise ConfigError(f'NOTIFY_ATTACHMENTS must list html and/or xlsx, separated by commas (got {env.get("NOTIFY_ATTACHMENTS")!r}).')
    return list(dict.fromkeys(kinds))


def workbook_rows(rows, sent):
    def first_sent(row):
        entry = sent.get(day_state.job_key(row))
        return datetime.fromisoformat(entry['sent_at']).astimezone(BERLIN).strftime('%Y-%m-%d %H:%M') if entry else 'this message'
    text = lambda row, name: day_state._text(row.get(name))
    return [{'Rank': rank, 'Title': text(row, 'title'), 'Company': text(row, 'company'), 'Location': text(row, 'location'),
             'Score': round(row['total_score'], 1) if isinstance(row.get('total_score'), (int, float)) else None,
             'Score max': row.get('score_max') if isinstance(row.get('score_max'), (int, float)) else None,
             'Likely interested': 'yes' if row.get('likely_interested') else '', 'Posted (Berlin)': posted_label(row),
             'Matched skills': ', '.join(row.get('matched_skills') or []) if isinstance(row.get('matched_skills'), list) else text(row, 'matched_skills'),
             'Experience required': text(row, 'experience_required'), 'German required': text(row, 'german_required'),
             'Job type': text(row, 'job_type'), 'Source': text(row, 'source'), 'Website': text(row, 'source_site'),
             'Job URL': text(row, 'job_url'), 'First sent (Berlin)': first_sent(row), 'Description': text(row, 'description')}
            for rank, row in enumerate(rows, 1)]


def build_payloads(mode, now, to_send, sent, note='', attachments=('html',)):
    """[('document', filename, bytes, caption, mime) | ('message', html)] in delivery order."""
    local, day = now.astimezone(BERLIN), day_state.berlin_day(now)
    if not to_send:
        return [('message', status_message(mode, now, note))]
    interested = [row for row in to_send if row.get('likely_interested')]
    if mode == 'incremental':
        stem, caption = f'job-scout_{local:%Y-%m-%d_%H%M}', f'{len(to_send)} new jobs, ranked — {local:%Y-%m-%d %H:%M} (Berlin)'
    else:
        stem, caption = f'job-scout_digest_{day.isoformat()}', f'Full-day digest: {len(to_send)} jobs found on {day.isoformat()}, ranked'
    caption += f'. {note}' if note else ''
    documents = []
    for kind in attachments:
        if kind == 'html':
            from .page import job_page
            new_keys = {day_state.job_key(row) for row in to_send} - set(sent)
            content = job_page(mode, now, to_send, new_keys, note)
        else:
            from backend.excel import safe_workbook
            content = safe_workbook(workbook_rows(to_send, sent), WORKBOOK_COLUMNS, sheet_title='Ranked jobs', long_column='Description')
        # Only the first file carries the caption.
        documents.append(('document', f'{stem}.{kind}', content, caption if not documents else '', ATTACHMENTS[kind][0]))
    attached = ATTACHMENTS[attachments[0]][1] if len(attachments) == 1 else 'the attached files'
    return [*documents, *(('message', text) for text in job_messages(mode, day, interested, len(to_send), attached))]


def deliver(payloads, telegram):
    for payload in payloads:
        if payload[0] == 'document':
            telegram.send_document(payload[1], payload[2], payload[3], payload[4])
        else:
            telegram.send_message(payload[1])


def print_payloads(payloads, out):
    for payload in payloads:
        if payload[0] == 'document':
            shown = {'method': 'sendDocument', 'chat_id': '$TELEGRAM_CHAT_ID', 'filename': payload[1], 'bytes': len(payload[2]), 'caption': payload[3]}
        else:
            shown = {'method': 'sendMessage', 'chat_id': '$TELEGRAM_CHAT_ID', 'parse_mode': 'HTML', 'characters': len(payload[1]), 'text': payload[1]}
        print(json.dumps(shown, ensure_ascii=False, indent=2), file=out)


@contextlib.contextmanager
def scraper_output(dry_run):
    """The scraper prints job URLs and titles while it works. Actions logs are public, so outside a dry run that
    output is discarded; in a dry run it goes to stderr so stdout holds only the payloads."""
    root, silence = logging.getLogger(), logging.NullHandler()
    if not dry_run:
        root.addHandler(silence)  # any root handler stops logging's last-resort printing to stderr
    try:
        with contextlib.redirect_stdout(sys.stderr if dry_run else io.StringIO()):
            yield
    finally:
        root.removeHandler(silence)


def run(mode, state_dir, *, dry_run=False, now=None, env=None, collect=None, telegram=None, out=None, save_dir=None):
    """One notifier run. Returns the process exit code."""
    env = os.environ if env is None else env
    out = out or sys.stdout
    now = now or datetime.now(timezone.utc)
    if mode not in ('incremental', 'daily'):
        raise ConfigError(f'Unknown mode: {mode}')
    attachments = attachment_kinds(env)
    if not dry_run and telegram is None:
        telegram = Telegram(*credentials(env))
    settings, warnings = load_settings(env.get('JOB_SCOUT_SETTINGS'))
    for warning in warnings:
        log(f'Warning: {warning}')
    include_ls = env.get('INCLUDE_JOB_BOARDS', 'false').strip().lower() in TRUE
    day = day_state.berlin_day(now)
    if not dry_run:
        for path in day_state.prune(state_dir, day):
            log(f'Pruned {path.name}')
    sent = day_state.load_day(state_dir, day)
    log(f'{mode} run for Berlin day {day.isoformat()}: {len(sent)} jobs already sent today; LinkedIn/Indeed {"on" if include_ls else "off"}.')

    with scraper_output(dry_run):
        rows, sites = (collect or default_collect)(settings, include_ls)
    failed = [site for site in sites if site.get('status') not in ('Complete', 'Skipped')]
    log(f'Scraped {len(rows)} ranked jobs from {len(sites)} sources ({len(failed)} failed).')
    if failed:
        # Portal names come from the public sites.yaml; their error texts can contain job URLs, so they are not logged.
        log('Failed sources: ' + ', '.join(sorted(str(site.get('source_site')) for site in failed)))
    if sites and len(failed) == len(sites) and mode == 'incremental':
        # Not a quiet hour: a blocked runner or a network outage. Fail the run instead of reporting "no new jobs".
        log('Every source failed; nothing sent and state left unchanged.')
        return 1
    note = f'{len(failed)} of {len(sites)} sources failed this run.' if failed else ''

    from scraper.job_rules import likely_interested
    to_send, new = day_state.select(mode, rows, sent)
    for row in to_send:
        row['likely_interested'] = likely_interested(row.get('title') or '', settings['keywords'], settings['rules'])
    payloads = build_payloads(mode, now, to_send, sent, note, attachments)
    log(f'Sending {len(to_send)} jobs ({len(new)} new, {sum(bool(row["likely_interested"]) for row in to_send)} likely interested) '
        f'in {len(payloads)} Telegram request(s).')

    if dry_run:
        print_payloads(payloads, out)
        for payload in payloads:
            if save_dir and payload[0] == 'document':
                Path(save_dir).mkdir(parents=True, exist_ok=True)
                (Path(save_dir) / payload[1]).write_bytes(payload[2])
                log(f'Saved {Path(save_dir) / payload[1]}')
        log('Dry run: nothing sent, state unchanged.')
        return 0
    try:
        deliver(payloads, telegram)
    except TelegramError as error:
        log(f'Telegram delivery failed, state unchanged so the next run retries: {error}')
        return 1
    updated = day_state.record(sent, to_send, now)
    day_state.save_day(state_dir, day, updated)
    log(f'Delivered. {len(updated)} jobs recorded as sent on {day.isoformat()}.')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Send new job-scout jobs to Telegram.')
    parser.add_argument('--mode', choices=('incremental', 'daily'), required=True)
    parser.add_argument('--state-dir', required=True, help='Directory with one sent-YYYY-MM-DD.csv per Europe/Berlin day')
    parser.add_argument('--dry-run', action='store_true', help='Print the Telegram payloads instead of sending them; no token needed, state unchanged')
    parser.add_argument('--settings-file', help='Read the settings blob from this file instead of $JOB_SCOUT_SETTINGS')
    parser.add_argument('--save-attachments', metavar='DIR', help='With --dry-run: also save the attached files in DIR')
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    env = dict(os.environ)
    if args.settings_file:
        env['JOB_SCOUT_SETTINGS'] = Path(args.settings_file).read_text(encoding='utf-8')
    try:
        return run(args.mode, args.state_dir, dry_run=args.dry_run, env=env, save_dir=args.save_attachments)
    except ConfigError as error:
        log(f'Error: {error}')
        return 2


if __name__ == '__main__':
    sys.exit(main())
