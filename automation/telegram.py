"""Telegram Bot API delivery and message formatting."""
import html, time
from datetime import datetime, timezone
import requests
from .state import BERLIN, _text

API = 'https://api.telegram.org'
MESSAGE_LIMIT = 4096
# Measured on the HTML source, which is never shorter than the parsed text Telegram counts.
MESSAGE_BUDGET = 3900
CAPTION_LIMIT = 1024
RETRIES = 3


class TelegramError(RuntimeError):
    pass


class Telegram:
    def __init__(self, token, chat_id, timeout=60, sleep=time.sleep):
        self.token, self.chat_id, self.timeout, self.sleep = token, chat_id, timeout, sleep

    def _redact(self, text):
        # The token is part of the request URL, which requests puts into its error messages.
        return str(text).replace(self.token, '<TELEGRAM_BOT_TOKEN>') if self.token else str(text)

    def call(self, method, data, files=None):
        for attempt in range(RETRIES + 1):
            try:
                response = requests.post(f'{API}/bot{self.token}/{method}', data=data, files=files, timeout=self.timeout)
            except requests.RequestException as error:
                if attempt < RETRIES:
                    self.sleep(5 * (attempt + 1))
                    continue
                raise TelegramError(self._redact(f'{method} failed: {type(error).__name__}: {error}')) from None
            try:
                body = response.json()
            except ValueError:
                body = {}
            if response.status_code == 429 and attempt < RETRIES:
                self.sleep(min(int((body.get('parameters') or {}).get('retry_after', 5)), 120) + 1)
                continue
            if response.status_code >= 500 and attempt < RETRIES:
                self.sleep(5 * (attempt + 1))
                continue
            if response.status_code != 200 or not body.get('ok'):
                raise TelegramError(self._redact(f"{method} failed: HTTP {response.status_code}: {body.get('description', 'no description')}"))
            return body
        raise TelegramError(f'{method} failed after {RETRIES + 1} attempts')

    def send_message(self, text):
        return self.call('sendMessage', {'chat_id': self.chat_id, 'text': text, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'})

    def send_document(self, filename, content, caption=''):
        mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        return self.call('sendDocument', {'chat_id': self.chat_id, 'caption': caption[:CAPTION_LIMIT]},
                         files={'document': (filename, content, mime)})


def utf16_length(text):
    return len(text.encode('utf-16-le')) // 2


def _short(value, limit):
    value = ' '.join(_text(value).split())
    return value if len(value) <= limit else value[:limit - 1] + '…'


def posted_label(row):
    """Posting time in Berlin time when the source gives one, else the posting date."""
    posted_at = _text(row.get('posted_at'))
    if posted_at:
        try:
            stamp = datetime.fromisoformat(posted_at.replace('Z', '+00:00'))
            stamp = stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
            return stamp.astimezone(BERLIN).strftime('%Y-%m-%d %H:%M')
        except ValueError:
            pass
    return _text(row.get('date_posted'))[:10] or 'date unknown'


def score_label(row):
    score, maximum = row.get('total_score'), row.get('score_max')
    if not isinstance(score, (int, float)):
        return 'Score n/a'
    return f'Score {score:.1f}/{maximum:g}' if isinstance(maximum, (int, float)) else f'Score {score:.1f}'


def format_job(number, row):
    escape = lambda value, limit: html.escape(_short(value, limit), quote=False)
    lines = [f'<b>{number}. {escape(row.get("title") or "Untitled", 200)}</b>',
             f'{escape(row.get("company") or "Unknown company", 120)} · {escape(row.get("location") or "Location unknown", 120)}',
             f'{score_label(row)} · Posted {html.escape(posted_label(row), quote=False)}']
    url = _text(row.get('job_url'))
    link = html.escape(url, quote=True)
    # Bounded so one job always fits in a message.
    if url.lower().startswith(('https://', 'http://')) and len(link) <= 1500:
        lines.append(f'<a href="{link}">Open job</a>')
    return '\n'.join(lines)


def chunk(header, intro, entries, budget=MESSAGE_BUDGET):
    """Messages under Telegram's limit, split between jobs; every part repeats the header."""
    parts, current = [], [intro] if intro else []
    def size(items):
        return utf16_length(f'<b>{header} (99/99)</b>\n\n' + '\n\n'.join(items))
    for entry in entries:
        if current and size(current + [entry]) > budget:
            parts.append(current)
            current = []
        current.append(entry)
    if current or not parts:
        parts.append(current)
    total = len(parts)
    titled = lambda index: f'<b>{html.escape(header, quote=False)}{f" ({index}/{total})" if total > 1 else ""}</b>'
    return ['\n\n'.join([titled(index), *items]) for index, items in enumerate(parts, 1)]


def job_messages(mode, day, interested, total):
    """The "likely interested" listing for one run."""
    header = ('New jobs' if mode == 'incremental' else 'Full-day digest') + f' — likely interested — {day.isoformat()}'
    scope = 'new jobs' if mode == 'incremental' else 'jobs found today'
    if not interested:
        intro = f'None of the {total} {scope} matched your likely-interested titles. All {total} are in the attached workbook.'
    else:
        intro = f'{len(interested)} of {total} {scope} look relevant. The full ranked list is in the attached workbook.'
    return chunk(header, intro, [format_job(number, row) for number, row in enumerate(interested, 1)])


def status_message(mode, moment, note=''):
    local = moment.astimezone(BERLIN)
    text = (f'<b>No new jobs — {local:%Y-%m-%d %H:%M}</b>\nNothing new since the last notification today.' if mode == 'incremental'
            else f'<b>Full-day digest — {local:%Y-%m-%d}</b>\nNo jobs were found today.')
    return text + (f'\n{html.escape(note, quote=False)}' if note else '')
