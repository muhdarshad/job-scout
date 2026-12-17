"""Editable run preferences; adapter endpoints remain in the checked-in configuration."""
import ast, re
from pathlib import Path
import yaml
from pydantic import BaseModel, Field, field_validator
from scraper.job_rules import RULE_LISTS, default_rules
from scraper.job_countries import COUNTRIES, DEFAULT_COUNTRY, GERMANY_ONLY_PLATFORMS
from scraper.job_scoring import default_scoring

ROOT = Path(__file__).resolve().parents[1] / 'scraper'

def sites_config():
    return yaml.safe_load((ROOT / 'config/sites.yaml').read_text(encoding='utf-8'))

def jobspy_config():
    return yaml.safe_load((ROOT / 'config/jobspy.yaml').read_text(encoding='utf-8'))

def catalog():
    config = sites_config()
    return [{'id':f"{group}:{site['company']}", 'name':site['company'], 'platform':site.get('platform', 'workday'),
             'germany_only':GERMANY_ONLY_PLATFORMS.get(site.get('platform', 'workday')), 'fixed_countries':site.get('fixed_countries'),
             'max_results':site.get('max_results'), 'posted_within_days':site.get('posted_within_days')}
            for group in ('workday_sites','other_sites') for site in config.get(group, [])]

def defaults():
    ls = jobspy_config()
    tree = ast.parse((ROOT / 'job_ranker_v2.py').read_text(encoding='utf-8'))
    skills = next([key.value for key in node.value.keys] for node in tree.body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'SKILL_PATTERNS' for target in node.targets))
    sites = catalog()
    windows = [site['posted_within_days'] for site in sites if site['posted_within_days']]
    caps = [site['max_results'] for site in sites if site['max_results']]
    return {'enabled_sites':[site['id'] for site in sites], 'job_boards':ls['sites'], 'search_terms':ls['search_terms'], 'skills':skills,
            'exclude_linkedin_reposts':True, 'cleanup_archived':True,
            # Company career portals (CS)
            'posted_within_days':max(windows, default=1), 'result_cap':max(caps, default=None), 'countries':[DEFAULT_COUNTRY],
            # LinkedIn and Indeed (LS)
            'job_board_search':{'hours_old':ls.get('hours_old', 8), 'location':ls.get('location', 'Germany'), 'country_indeed':ls.get('country_indeed', 'Germany'),
                                'results_per_page':ls.get('results_per_page', 20), 'pages_per_term':ls.get('pages_per_term', 2)}}

def load_preferences(stored):
    """Saved preferences, with settings added after they were saved filled in from the defaults. Saved values always win."""
    base, stored = defaults(), dict(stored or {})
    legacy_caps = stored.pop('result_caps', None)
    if 'result_cap' not in stored and legacy_caps:
        # Per-portal caps became one cap: keep the largest saved cap, or no limit if any portal had none.
        stored['result_cap'] = None if None in legacy_caps.values() else max(legacy_caps.values())
    merged = {**base, **stored}
    merged['job_board_search'] = {**base['job_board_search'], **(merged.get('job_board_search') or {})}
    merged['countries'] = [c for c in merged.get('countries') or [] if c in COUNTRIES] or [DEFAULT_COUNTRY]
    return merged

LIST_LABELS = {'excluded_titles':'Excluded titles', 'excluded_seniority':'Excluded seniority / level', 'not_interested_titles':'Not-interested titles',
               'interested_titles':'Likely-interested titles', 'excluded_requirements':'Excluded description requirements'}

class BuiltinFilters(BaseModel):
    """Regular expressions (case-insensitive, one per entry) that replace the scraper's hard-coded lists."""
    excluded_titles: list[str] = Field(max_length=300)
    excluded_seniority: list[str] = Field(max_length=300)
    not_interested_titles: list[str] = Field(max_length=300)
    interested_titles: list[str] = Field(max_length=300)
    excluded_requirements: list[str] = Field(max_length=300)
    full_time_only: bool = True

    @field_validator(*RULE_LISTS)
    @classmethod
    def valid_patterns(cls, values, info):
        values = list(dict.fromkeys(value.strip() for value in values))
        for value in values:
            if not value or len(value) > 200:
                raise ValueError(f'{LIST_LABELS[info.field_name]}: each pattern must contain 1–200 characters.')
            try:
                re.compile(value, re.IGNORECASE)
                re.compile('(?:' + value + ')', re.IGNORECASE)
            except re.error as error:
                raise ValueError(f'{LIST_LABELS[info.field_name]}: invalid pattern “{value}” ({error}).') from None
        return values

    def overrides(self):
        """Only lists that differ from the built-in defaults are stored, so unchanged lists follow future updates."""
        defaults = default_rules()
        return {name: value for name, value in self.model_dump().items() if value != defaults[name]}

def _clean(values, limit, label, regex=False):
    values = list(dict.fromkeys(value.strip() for value in values if value.strip()))
    for value in values:
        if len(value) > limit:
            raise ValueError(f'{label}: each entry must contain at most {limit} characters.')
        if regex:
            try:
                re.compile('(?:' + value + ')', re.IGNORECASE)
            except re.error as error:
                raise ValueError(f'{label}: invalid pattern “{value}” ({error}).') from None
    return values

Points = Field(ge=0, le=100)

class Tier(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    terms: list[str] = Field(max_length=200)
    points: float = Points

    @field_validator('terms')
    @classmethod
    def clean_terms(cls, values):
        return _clean(values, 80, 'Tier terms')

class SeniorityTier(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    patterns: list[str] = Field(max_length=100)
    multiplier: float = Field(ge=0, le=2)

    @field_validator('patterns')
    @classmethod
    def clean_patterns(cls, values):
        return _clean(values, 200, 'Seniority', regex=True)

class SkillWeights(BaseModel):
    max_points: float = Points
    skills_for_full_points: int = Field(ge=1, le=50)

class LanguageWeights(BaseModel):
    english_only: float = Points
    basic_german: float = Points
    german_mentioned: float = Points
    fluent_german: float = Points

class IndustryWeights(BaseModel):
    tiers: list[Tier] = Field(max_length=20)
    other: float = Points

class LocationWeights(BaseModel):
    tiers: list[Tier] = Field(max_length=20)
    other_germany: float = Points
    unknown: float = Points
    outside_germany: float = Points

class ContractWeights(BaseModel):
    permanent: float = Points
    fixed_term: float = Points
    part_time: float = Points

class Scoring(BaseModel):
    """Every weight and term list the ranker uses; the defaults live in scraper/job_scoring.py."""
    skills: SkillWeights
    seniority: list[SeniorityTier] = Field(max_length=10)
    language: LanguageWeights
    industry: IndustryWeights
    location: LocationWeights
    contract: ContractWeights

    def overrides(self):
        """Only sections that differ from the defaults are stored, so unchanged sections follow future updates."""
        defaults = default_scoring()
        return {name: value for name, value in self.model_dump().items() if value != defaults[name]}

class JobBoardSearch(BaseModel):
    hours_old: int = Field(default=8, ge=1, le=720)
    location: str = Field(min_length=1, max_length=80)
    country_indeed: str = Field(min_length=1, max_length=60)
    results_per_page: int = Field(ge=1, le=100)
    pages_per_term: int = Field(ge=1, le=10)

    @field_validator('location', 'country_indeed')
    @classmethod
    def strip(cls, value):
        return value.strip()

    @field_validator('country_indeed')
    @classmethod
    def indeed_country(cls, value):
        try:
            from jobspy.model import Country
        except ImportError:  # JobSpy missing here: the scrape itself reports an unsupported country.
            return value
        try:
            Country.from_string(value)
        except ValueError:
            raise ValueError(f'Indeed does not support the country “{value}”. Use an English country name such as Germany or Austria.') from None
        return value

class Preferences(BaseModel):
    enabled_sites: list[str] = Field(max_length=100)
    job_boards: list[str] = Field(max_length=2)
    search_terms: list[str] = Field(max_length=100)
    skills: list[str] = Field(max_length=200)
    exclude_linkedin_reposts: bool = True
    cleanup_archived: bool = True
    builtin_filters: BuiltinFilters | None = None
    posted_within_days: int = Field(default=1, ge=1, le=30)
    result_cap: int | None = Field(default=100, ge=1, le=1000)
    countries: list[str] = Field(default_factory=lambda: [DEFAULT_COUNTRY], min_length=1, max_length=len(COUNTRIES))
    job_board_search: JobBoardSearch | None = None
    ranking: Scoring | None = None

    @field_validator('countries')
    @classmethod
    def known_countries(cls, values):
        unknown = [value for value in values if value not in COUNTRIES]
        if unknown:
            raise ValueError(f'Unsupported country: {", ".join(unknown)}.')
        return list(dict.fromkeys(values))

    @field_validator('search_terms','skills')
    @classmethod
    def clean_text(cls, values):
        values = list(dict.fromkeys(value.strip() for value in values))
        if any(not value or len(value) > 120 for value in values):
            raise ValueError('Each entry must contain 1–120 characters.')
        return values

    @field_validator('enabled_sites')
    @classmethod
    def sites(cls, values):
        if not set(values) <= {site['id'] for site in catalog()}:
            raise ValueError('Unknown source site.')
        return list(dict.fromkeys(values))

    @field_validator('job_boards')
    @classmethod
    def boards(cls, values):
        if not set(values) <= {'linkedin','indeed'}:
            raise ValueError('Unknown job board.')
        return list(dict.fromkeys(values))

class ExclusionsEdit(BaseModel):
    keywords: list[str] = Field(max_length=200)

    @field_validator('keywords')
    @classmethod
    def clean(cls, words):
        cleaned = []
        for word in words:
            word = word.strip()
            if not 2 <= len(word) <= 80:
                raise ValueError('Each keyword must contain 2–80 characters.')
            if word.casefold() not in {item.casefold() for item in cleaned}:
                cleaned.append(word)
        return cleaned
