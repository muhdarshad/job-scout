"""Ranking weights and term lists: the defaults reproduce the original ranker, every value can be overridden."""
import copy
import re
from functools import lru_cache

DEFAULT_SCORING = {
    # Skill fit = min(matched skills / skills_for_full_points, 1) × max_points × seniority multiplier.
    'skills': {'max_points': 40, 'skills_for_full_points': 3},
    # First tier whose pattern matches the job level + title sets the multiplier; no match = 1.0.
    'seniority': [
        {'label': 'Senior / lead / expert', 'patterns': ['senior', 'lead', 'principal', 'head of', 'director', r'5\+', 'expert'], 'multiplier': 0.2},
        {'label': 'Mid-senior (3–5 years)', 'patterns': ['mid-senior', r'\b3\s*[-–]\s*5\b'], 'multiplier': 0.6},
        {'label': 'Associate (2–4 years)', 'patterns': ['associate', r'\b2\s*[-–]\s*4\b'], 'multiplier': 0.9},
    ],
    'language': {'english_only': 10, 'basic_german': 10, 'german_mentioned': 7, 'fluent_german': 0},
    # Highest-scoring tier with a term found in the industry + first 2,000 characters of the job text.
    'industry': {
        'tiers': [
            {'label': 'Aerospace & aviation', 'terms': ['aerospace', 'aviation', 'defense and space', 'aerospace & defense'], 'points': 10},
            {'label': 'Automotive', 'terms': ['automotive', 'motor vehicle'], 'points': 9},
            {'label': 'Research', 'terms': ['research', 'biotechnology research'], 'points': 8},
            {'label': 'Mechanical & machinery', 'terms': ['mechanical', 'machinery manufacturing', 'industrial machinery', 'engineering services'], 'points': 7},
            {'label': 'Energy', 'terms': ['energy', 'renewable energy', 'utilities', 'oil and gas'], 'points': 6},
        ],
        'other': 4,
    },
    # Highest-scoring tier with a term found in the job location.
    'location': {
        'tiers': [
            {'label': 'NRW', 'points': 10, 'terms': [
                'nrw', 'nordrhein-westfalen', 'nordrhein westfalen', 'north rhine-westphalia', 'north rhine', 'westfalen', 'westphalia', 'ruhr',
                'köln', 'koeln', 'cologne', 'düsseldorf', 'dusseldorf', 'duesseldorf', 'dortmund', 'essen',
                'duisburg', 'bochum', 'wuppertal', 'bielefeld', 'bonn', 'münster', 'muenster', 'munster',
                'gladbach', 'mönchengladbach', 'moenchengladbach', 'gelsenkirchen', 'aachen', 'krefeld', 'oberhausen', 'hagen',
                'hamm', 'mülheim', 'muelheim', 'mulheim', 'leverkusen', 'solingen', 'herne', 'neuss',
                'paderborn', 'bottrop', 'recklinghausen', 'remscheid', 'moers', 'siegen', 'gütersloh', 'guetersloh',
                'gutersloh', 'iserlohn', 'düren', 'dueren', 'ratingen', 'lünen', 'luenen', 'velbert',
                'marl', 'minden', 'viersen', 'troisdorf', 'arnsberg', 'lippstadt', 'herford', 'dinslaken',
                'gladbeck', 'detmold', 'kerpen', 'grevenbroich', 'dormagen', 'hürth', 'huerth', 'sankt augustin',
                'wesel', 'lüdenscheid', 'luedenscheid', 'jülich', 'juelich', 'witten',
            ]},
            {'label': 'Hesse & Baden-Württemberg', 'points': 8, 'terms': [
                'hesse', 'hessen', 'baden-württemberg', 'baden-wurttemberg', 'frankfurt', 'stuttgart', 'wiesbaden', 'darmstadt',
                'mannheim', 'karlsruhe',
            ]},
            {'label': 'Other major cities', 'points': 6, 'terms': [
                'berlin', 'hamburg', 'bremen', 'dresden', 'leipzig', 'hannover',
            ]},
        ],
        'other_germany': 4, 'unknown': 4, 'outside_germany': 0,
    },
    'contract': {'permanent': 10, 'fixed_term': 5, 'part_time': 0},
}

POINT_FIELDS = {
    'skills': ('max_points', 'skills_for_full_points'),
    'language': ('english_only', 'basic_german', 'german_mentioned', 'fluent_german'),
    'contract': ('permanent', 'fixed_term', 'part_time'),
}
TIER_SECTIONS = {'industry': ('other',), 'location': ('other_germany', 'unknown', 'outside_germany')}


def default_scoring():
    return copy.deepcopy(DEFAULT_SCORING)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _tiers(value, items, number):
    return isinstance(value, list) and all(
        isinstance(tier, dict) and isinstance(tier.get('label'), str) and _number(tier.get(number))
        and isinstance(tier.get(items), list) and all(isinstance(item, str) for item in tier[items]) for tier in value)


def resolve_scoring(stored=None):
    """Defaults overlaid with saved sections; malformed sections fall back to the defaults."""
    scoring = default_scoring()
    for name, value in (stored or {}).items():
        if name in POINT_FIELDS and isinstance(value, dict):
            scoring[name].update({key: value[key] for key in POINT_FIELDS[name] if _number(value.get(key))})
        elif name == 'seniority' and _tiers(value, 'patterns', 'multiplier'):
            scoring[name] = copy.deepcopy(value)
        elif name in TIER_SECTIONS and isinstance(value, dict):
            if _tiers(value.get('tiers'), 'terms', 'points'):
                scoring[name]['tiers'] = copy.deepcopy(value['tiers'])
            scoring[name].update({key: value[key] for key in TIER_SECTIONS[name] if _number(value.get(key))})
    return scoring


def max_total(scoring):
    """Highest total a job can reach with these weights (80 with the defaults)."""
    tiers = lambda name: [tier['points'] for tier in scoring[name]['tiers']] + [scoring[name][key] for key in TIER_SECTIONS[name]]
    return (scoring['skills']['max_points'] + max(scoring['language'].values()) + max(tiers('industry'))
            + max(tiers('location')) + max(scoring['contract'].values()))


@lru_cache(maxsize=256)
def _pattern(patterns):
    return re.compile('|'.join(f'(?:{pattern})' for pattern in patterns), re.IGNORECASE) if patterns else None


def seniority_multiplier(text, scoring):
    for tier in scoring['seniority']:
        pattern = _pattern(tuple(tier['patterns']))
        if pattern and pattern.search(text):
            return tier['multiplier']
    return 1.0


def tier_points(text, section):
    """Best tier whose plain-text term occurs in the text (case-insensitive), else None."""
    text = text.casefold()
    return max((tier['points'] for tier in section['tiers'] if any(term.strip() and term.casefold() in text for term in tier['terms'])), default=None)


def language_points(text, scoring):
    points, text = scoring['language'], text.lower()
    if re.search(r"fluent german|native german|fließend deutsch|deutsch.{0,3}muttersprache|verhandlungssicher.{0,25}deutsch", text):
        return points['fluent_german']
    if re.search(r"basic german|grundkenntnisse.{0,10}deutsch|deutsch.{0,10}(a1|a2|b1|b2)|conversational german|german.{0,15}(nice to have|of advantage|a plus)", text):
        return points['basic_german']
    if re.search(r"fluent english|business.?fluent english|english.{0,15}(fluent|proficient|required)", text) and "german" not in text:
        return points['english_only']
    return points['english_only'] if "german" not in text and "deutsch" not in text else points['german_mentioned']


def location_points(location, scoring):
    section = scoring['location']
    text = '' if location is None or location != location else str(location).strip().lower()  # None / NaN
    if not text:
        return section['unknown']
    best = tier_points(text, section)
    if best is not None:
        return best
    return section['other_germany'] if 'germany' in text or re.search(r',\s*de$', text) else section['outside_germany']


def contract_points(text, job_type, scoring):
    points, text, job_type = scoring['contract'], text.lower(), str(job_type or '').lower()
    if ("befristet" in text and "unbefristet" not in text) or re.search(r"\blimited contract\b|\bfixed[- ]term\b|\btemporary contract\b", text):
        return points['fixed_term']
    return points['part_time'] if "part time" in job_type and "full time" not in job_type else points['permanent']


def methodology_lines(scoring):
    """Plain-language description of the active weights, shared by the workbook and the API."""
    skills, language, contract = scoring['skills'], scoring['language'], scoring['contract']
    tiers = lambda name: '; '.join(f"{tier['label']} = {tier['points']:g}" for tier in scoring[name]['tiers'])
    seniority = '; '.join(f"{tier['label']} × {tier['multiplier']:g}" for tier in scoring['seniority'])
    location = scoring['location']
    return [
        f"Skills & Role Fit (0-{skills['max_points']:g}): {skills['max_points']:g} points for {skills['skills_for_full_points']:g} or more matching profile skills, proportionally fewer below that, multiplied by seniority ({seniority}; otherwise × 1).",
        f"Language: English only / no German mentioned = {language['english_only']:g}; basic German acceptable = {language['basic_german']:g}; German mentioned without a level = {language['german_mentioned']:g}; fluent or native German required = {language['fluent_german']:g}.",
        f"Industry: {tiers('industry')}; other = {scoring['industry']['other']:g}.",
        f"Location: {tiers('location')}; elsewhere in Germany = {location['other_germany']:g}; no location = {location['unknown']:g}; outside Germany = {location['outside_germany']:g}.",
        f"Contract: full-time / permanent = {contract['permanent']:g}; fixed-term = {contract['fixed_term']:g}; part-time = {contract['part_time']:g}.",
        f"Total Score (0-{max_total(scoring):g}) is the sum. Equal totals are ordered by freshness.",
    ]
