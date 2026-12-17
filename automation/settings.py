"""Settings for a run without the database: the JSON blob from `python -m backend.export_settings`, or the defaults."""
import json
from pydantic import ValidationError
from backend.preferences import ExclusionsEdit, Preferences, load_preferences
from scraper.job_rules import DEFAULT_EXCLUDED_KEYWORDS, default_rules, resolve_rules
from scraper.job_scoring import default_scoring, resolve_scoring

FORMAT = 'job-scout-settings/1'


def defaults():
    return {'preferences': load_preferences({}), 'rules': default_rules(), 'scoring': default_scoring(),
            'keywords': list(DEFAULT_EXCLUDED_KEYWORDS)}


def _locations(error):
    # Field paths only: messages and inputs can contain the user's settings, and Actions logs are public.
    return ', '.join(sorted({'.'.join(str(part) for part in item['loc']) or '(root)' for item in error.errors(include_input=False)}))


def load_settings(raw):
    """Return (settings, warnings). Invalid or missing settings fall back to the built-in defaults."""
    if raw is None or not raw.strip():
        return defaults(), ['JOB_SCOUT_SETTINGS is not set; using the built-in default preferences, rules and ranking.']
    try:
        blob = json.loads(raw)
    except json.JSONDecodeError as error:
        return defaults(), [f'JOB_SCOUT_SETTINGS is not valid JSON (line {error.lineno}, column {error.colno}); using the defaults.']
    if not isinstance(blob, dict) or blob.get('format') != FORMAT:
        return defaults(), [f'JOB_SCOUT_SETTINGS is not a {FORMAT} blob from `python -m backend.export_settings`; using the defaults.']
    section = lambda name: {} if blob.get(name) is None else blob[name]
    preferences, filters, ranking = section('preferences'), section('builtin_filters'), section('ranking')
    keywords = blob.get('title_exclusions', DEFAULT_EXCLUDED_KEYWORDS)
    if not all(isinstance(value, dict) for value in (preferences, filters, ranking)):
        return defaults(), ['JOB_SCOUT_SETTINGS has a section of the wrong type; using the defaults.']
    try:
        merged = load_preferences(preferences)
        # The same models that validate a save in the Settings screen.
        Preferences.model_validate({**merged, 'builtin_filters': {**default_rules(), **filters}, 'ranking': {**default_scoring(), **ranking}})
        keywords = ExclusionsEdit.model_validate({'keywords': keywords}).keywords
    except ValidationError as error:
        return defaults(), [f'JOB_SCOUT_SETTINGS failed validation ({_locations(error)}); using the defaults. Export it again from the app.']
    except (TypeError, ValueError, AttributeError):
        return defaults(), ['JOB_SCOUT_SETTINGS could not be read; using the defaults. Export it again from the app.']
    # Resolved exactly as the local worker resolves the stored overrides.
    return {'preferences': merged, 'rules': resolve_rules(filters), 'scoring': resolve_scoring(ranking), 'keywords': keywords}, []
