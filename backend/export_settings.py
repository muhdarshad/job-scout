"""Print the saved preferences, rules, ranking and title exclusions as one JSON blob.

The Telegram notifier in GitHub Actions cannot reach the local database; it reads this blob from the
repository Actions variable JOB_SCOUT_SETTINGS. Update it after changing Settings:

    docker compose exec -T app python -m backend.export_settings | gh variable set JOB_SCOUT_SETTINGS
"""
import json, sys

FORMAT = 'job-scout-settings/1'
# GitHub limits one configuration variable to 48 KB; warn a little before that.
VARIABLE_LIMIT_BYTES = 48 * 1024
WARN_BYTES = 40 * 1024


def settings_blob(s):
    """The settings the scraper and ranker use. Rules and ranking hold only the user's overrides, as stored."""
    from .db import Setting
    from .preferences import load_preferences
    row = lambda key, default: (s.get(Setting, key).data if s.get(Setting, key) is not None else default)
    return {'format': FORMAT, 'preferences': load_preferences(row('preferences', {})), 'builtin_filters': row('builtin_filters', {}),
            'ranking': row('ranking', {}), 'title_exclusions': row('title_exclusions', [])}


def dumps(blob):
    # ASCII-only output survives shells that re-encode piped text (Windows PowerShell 5.1 does).
    return json.dumps(blob, separators=(',', ':'), sort_keys=True)


def size_warning(text):
    size = len(text.encode('utf-8'))
    if size > VARIABLE_LIMIT_BYTES:
        return f'Settings blob is {size:,} bytes, over GitHub\'s 48 KB limit for an Actions variable; `gh variable set` will reject it.'
    if size > WARN_BYTES:
        return f'Settings blob is {size:,} bytes, close to GitHub\'s 48 KB limit for an Actions variable.'
    return None


def main():
    from .db import Session, engine, init
    if engine.dialect.name != 'postgresql':
        # Outside Docker, DATABASE_URL falls back to the demo SQLite file, whose settings are not yours.
        print('export_settings reads your saved settings from PostgreSQL, but DATABASE_URL does not point at it.\n'
              'Run it inside the app container instead:\n'
              '  docker compose exec -T app python -m backend.export_settings | gh variable set JOB_SCOUT_SETTINGS', file=sys.stderr)
        return 2
    init()
    with Session() as s:
        text = dumps(settings_blob(s))
    warning = size_warning(text)
    if warning:
        print(f'Warning: {warning}', file=sys.stderr)
    print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
