"""A self-contained HTML page of ranked jobs, styled like the app's Discover view, for reading on a phone.

Static HTML and CSS only: no scripts, fonts, images or other requests, so it opens offline in Telegram's
preview or any browser, and opening it tells no server anything. Every scraped value is escaped.
"""
import html, re
from backend.presentation import description_blocks
from .state import BERLIN, DESCRIPTION_LIMIT, _text
from .telegram import posted_label

SCORE_PARTS = (('skill_score', 'Skills'), ('language_score', 'Language'), ('industry_score', 'Industry'),
               ('location_score', 'Location'), ('contract_score', 'Contract'))

# Colours from src/styles.css; dark mode added for phones set to it.
STYLE = """
:root{--text:#131b34;--muted:#66718b;--faint:#768197;--bg:#f8f8fd;--card:#fff;--line:#e4e5ef;--accent:#7043f5;--accent-soft:#efeafe;
--interest:#176a50;--interest-bg:#e1f5ec;--industry:#254d73;--industry-bg:#e5eef8;--skill:#5b3c93;--skill-bg:#eee8fb;--source:#4a5570;--source-bg:#eef0f5;
--evidence:#b5a3f2;color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--text:#e8eaf3;--muted:#a3abc0;--faint:#8e97ad;--bg:#12141c;--card:#1b1e29;--line:#2c3040;--accent:#a68bff;--accent-soft:#2a2445;
--interest:#7fdcb6;--interest-bg:#173a2e;--industry:#9cc4ea;--industry-bg:#1d2f44;--skill:#c9b4f5;--skill-bg:#2e2546;--source:#b7bfd2;--source-bg:#262a37;--evidence:#5d4e94}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Inter,Arial,sans-serif;overflow-wrap:anywhere}
a{color:var(--accent)}
.wrap{max-width:760px;margin:0 auto;padding:20px 16px 40px}
header{margin-bottom:18px}
.eyebrow{margin:0;color:var(--accent);font-weight:700;font-size:13px;letter-spacing:.02em}
h1{margin:2px 0 4px;font-size:26px;line-height:1.25;letter-spacing:-.5px}
.meta{margin:0;color:var(--muted);font-size:14px}
.note{margin:10px 0 0;padding:8px 12px;border-radius:8px;background:var(--source-bg);color:var(--source);font-size:13px}
nav{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
nav a{padding:7px 12px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--text);text-decoration:none;font-size:13px;font-weight:600}
nav a span{color:var(--muted);font-weight:500;margin-left:4px}
h2{margin:26px 0 10px;font-size:18px;letter-spacing:-.3px}
h2 span{color:var(--muted);font-weight:500}
.empty{color:var(--muted);margin:0 0 8px}
.job{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:0 0 12px}
.job.likely{border-left:4px solid var(--interest)}
.head{display:flex;gap:12px;align-items:flex-start}
.head>div:first-child{flex:1;min-width:0}
h3{margin:0;font-size:17px;line-height:1.35;letter-spacing:-.2px}
h3 a{color:var(--text);text-decoration:none}
.score{flex-shrink:0;text-align:right;color:var(--accent);font-size:22px;font-weight:750;line-height:1.1}
.score small{display:block;color:var(--faint);font-size:11px;font-weight:500}
.where{margin:4px 0 0;color:var(--muted)}
.tags,.badges{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.tags span,.badges span{padding:3px 8px;border-radius:5px;font-size:12px;line-height:1.5}
.source{background:var(--source-bg);color:var(--source)}
.interest{background:var(--interest-bg);color:var(--interest);font-weight:650}
.fresh{background:var(--accent-soft);color:var(--accent);font-weight:650}
.industry{background:var(--industry-bg);color:var(--industry)}
.skill{background:var(--skill-bg);color:var(--skill)}
.req{margin:10px 0 0;font-size:13px;color:var(--muted)}
.req b{color:var(--text);font-weight:600}
.time{margin:10px 0 0;font-size:13px;color:var(--faint)}
.parts{display:flex;flex-wrap:wrap;gap:4px 12px;margin:8px 0 0;font-size:12px;color:var(--faint)}
.parts b{color:var(--text);font-weight:600}
details{margin-top:12px;border-top:1px solid var(--line);padding-top:10px}
summary{cursor:pointer;color:var(--accent);font-weight:600;font-size:14px;padding:4px 0}
.evidence{margin:12px 0}
.evidence div{border-left:2px solid var(--evidence);padding-left:12px;margin-bottom:12px}
.evidence small{display:block;color:var(--faint);font-size:12px}
.evidence p{margin:4px 0 0;font-size:13px;color:var(--muted)}
.evidence ul{margin:4px 0 0;padding-left:18px;font-size:13px;color:var(--muted)}
.description{font-size:14px;line-height:1.65}
.description h4{margin:16px 0 4px;font-size:14px}
.description p{margin:8px 0}
.description ul{margin:6px 0;padding-left:20px}
.trimmed{font-size:13px;color:var(--faint);font-style:italic}
.open{display:flex;align-items:center;justify-content:center;margin-top:14px;min-height:46px;border-radius:9px;background:var(--accent);color:#fff;font-weight:650;text-decoration:none}
footer{margin-top:28px;color:var(--faint);font-size:12px}
"""


def esc(value):
    return html.escape(_text(value), quote=True)


def safe_url(url):
    url = _text(url)
    return url if re.match(r'^https?://', url, re.IGNORECASE) else ''


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else None


def skills(row):
    values = []
    for field in ('matched_skills', 'skills'):
        value = row.get(field)
        values += value if isinstance(value, list) else re.split(r'[,;|]', value) if isinstance(value, str) else []
    unique = {}
    for value in values:
        if isinstance(value, str) and value.strip():
            unique.setdefault(value.strip().casefold(), value.strip())
    return list(unique.values())


def plain(text):
    """Markdown emphasis some portals send (**Your tasks**) shown as plain text."""
    text = re.sub(r'\*\*(.+?)\*\*|__(.+?)__', lambda match: match.group(1) or match.group(2), text)
    # Clauses cut out of a sentence can keep half a pair ("*Experience**").
    return re.sub(r'\*{2,}', '', text)


def evidence_html(value):
    """The extractor joins quoted clauses with " | "; show them as a short list."""
    items = [re.sub(r'^[*•\-]\s*', '', plain(item).strip()) for item in _text(value).split(' | ')]
    items = [item for item in items if item]
    if not items:
        return '<p>No matching evidence extracted.</p>'
    return f'<p>{esc(items[0])}</p>' if len(items) == 1 else '<ul>' + ''.join(f'<li>{esc(item)}</li>' for item in items) + '</ul>'


def description_html(row):
    blocks, parts = description_blocks(row.get('description')), []
    for block in blocks:
        whole = re.fullmatch(r'\*\*(.+)\*\*:?', block.get('text', '').strip())
        if block['kind'] == 'paragraph' and whole and len(whole.group(1)) < 100:
            block = {'kind': 'heading', 'text': whole.group(1)}
        block = {**block, **({'text': plain(block['text'])} if 'text' in block else {}), **({'items': [plain(item) for item in block['items']]} if 'items' in block else {})}
        if block['kind'] == 'heading':
            parts.append(f'<h4>{esc(block["text"])}</h4>')
        elif block['kind'] == 'list':
            parts.append('<ul>' + ''.join(f'<li>{esc(item)}</li>' for item in block['items']) + '</ul>')
        else:
            parts.append(f'<p>{esc(block["text"])}</p>')
    if not parts:
        return '<p class="trimmed">No description available.</p>'
    if row.get('description_truncated') or len(_text(row.get('description'))) >= DESCRIPTION_LIMIT:
        parts.append('<p class="trimmed">Description shortened. Open the job for the full text.</p>')
    return ''.join(parts)


def card(rank, row, fresh=False):
    url, total, maximum = safe_url(row.get('job_url')), number(row.get('total_score')), number(row.get('score_max'))
    title = esc(row.get('title')) or 'Untitled'
    heading = f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{title}</a>' if url else title
    score = (f'<div class="score">{round(total)}<small>{f"of {maximum:g}" if maximum is not None else "score"}</small></div>'
             if total is not None else '')
    tags = [f'<span class="source">{esc(row.get("source_site") or row.get("source") or "Source not stated")}</span>']
    if row.get('likely_interested'):
        tags.append('<span class="interest">Likely interested</span>')
    if fresh:
        tags.append('<span class="fresh">New this run</span>')
    badges = [f'<span class="industry">Industry: {esc(row.get("company_industry")) or "Not stated"}</span>']
    badges += [f'<span class="skill">{esc(skill)}</span>' for skill in skills(row)]
    parts = [f'<span>{label} <b>{round(number(row[field]), 1):g}</b></span>' for field, label in SCORE_PARTS if number(row.get(field)) is not None]
    evidence = ''.join(f'<div><small>{label}</small><b>{esc(row.get(field)) or "Not stated"}</b>{evidence_html(row.get(proof))}</div>'
                       for label, field, proof in (('Experience', 'experience_required', 'experience_evidence'), ('German', 'german_required', 'german_evidence')))
    return (f'<article class="job{" likely" if row.get("likely_interested") else ""}" id="job-{rank}">'
            f'<div class="head"><div><h3>{heading}</h3>'
            f'<p class="where">{esc(row.get("company")) or "Company not stated"} · {esc(row.get("location")) or "Location not stated"}</p></div>{score}</div>'
            f'<div class="tags">{"".join(tags)}</div>'
            f'<p class="req">Experience: <b>{esc(row.get("experience_required")) or "Not stated"}</b> · German: <b>{esc(row.get("german_required")) or "Not stated"}</b></p>'
            f'<div class="badges">{"".join(badges)}</div>'
            f'<p class="time">Posted {esc(posted_label(row))} · #{rank} overall</p>'
            + (f'<p class="parts">{"".join(parts)}</p>' if parts else '')
            + f'<details><summary>Requirements &amp; description</summary><div class="evidence">{evidence}</div>'
            f'<div class="description">{description_html(row)}</div></details>'
            + (f'<a class="open" href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">Open job ↗</a>' if url else '')
            + '</article>')


def job_page(mode, now, rows, new_keys=(), note=''):
    """UTF-8 bytes of the page. `rows` in rank order; `new_keys`: job keys first sent in this run (marked in the digest)."""
    from .state import job_key
    local = now.astimezone(BERLIN)
    title = 'New jobs' if mode == 'incremental' else 'Full-day digest'
    stamp = f'{local:%d %b %Y, %H:%M}' if mode == 'incremental' else f'{local:%d %b %Y}'
    ranked = list(enumerate(rows, 1))
    likely = [(rank, row) for rank, row in ranked if row.get('likely_interested')]
    other = [(rank, row) for rank, row in ranked if not row.get('likely_interested')]
    new_keys = set(new_keys)
    fresh = lambda row: mode == 'daily' and job_key(row) in new_keys
    section = lambda anchor, heading, items, empty: (
        f'<section id="{anchor}"><h2>{heading} <span>{len(items)}</span></h2>'
        + (''.join(card(rank, row, fresh(row)) for rank, row in items) or f'<p class="empty">{empty}</p>') + '</section>')
    maxima = {number(row.get('score_max')) for row in rows} - {None}
    scale = f'0–{max(maxima):g}' if maxima else 'your'
    body = (f'<header><p class="eyebrow">Job Scout</p><h1>{title}</h1>'
            f'<p class="meta">{esc(stamp)} (Berlin) · {len(rows)} jobs · {len(likely)} likely interested</p>'
            + (f'<p class="note">{esc(note)}</p>' if note else '')
            + f'<nav><a href="#likely">Likely interested<span>{len(likely)}</span></a><a href="#other">Other jobs<span>{len(other)}</span></a></nav></header>'
            + section('likely', 'Likely interested', likely, 'No jobs matched your likely-interested titles.')
            + section('other', 'Other jobs', other, 'No other jobs.')
            + f'<footer>Ranked by your {scale} score, then by posting time, as in the app. Scores measure relevance, not your chances. '
              'Times are Europe/Berlin. Sent by the job-scout GitHub Action.</footer>')
    document = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:">'
                '<meta name="referrer" content="no-referrer">'
                f'<title>Job Scout · {title} · {esc(stamp)}</title><style>{STYLE}</style></head>'
                f'<body><div class="wrap">{body}</div></body></html>')
    return document.encode('utf-8')
