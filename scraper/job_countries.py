"""Countries a company-portal search can target, and the portals that can only search Germany."""

# Canonical name: (ISO 3166 alpha-2, alpha-3, other spellings portals use)
COUNTRIES = {
    'Germany': ('DE', 'DEU', ('deutschland',)),
    'Austria': ('AT', 'AUT', ('österreich', 'oesterreich')),
    'Switzerland': ('CH', 'CHE', ('schweiz', 'suisse', 'svizzera')),
    'Netherlands': ('NL', 'NLD', ('the netherlands', 'nederland', 'holland')),
    'Belgium': ('BE', 'BEL', ('belgien', 'belgique', 'belgië')),
    'Luxembourg': ('LU', 'LUX', ('luxemburg',)),
    'France': ('FR', 'FRA', ('frankreich',)),
    'Italy': ('IT', 'ITA', ('italien', 'italia')),
    'Spain': ('ES', 'ESP', ('spanien', 'españa', 'espana')),
    'Portugal': ('PT', 'PRT', ()),
    'United Kingdom': ('GB', 'GBR', ('uk', 'great britain', 'england', 'scotland', 'wales', 'vereinigtes königreich')),
    'Ireland': ('IE', 'IRL', ('irland',)),
    'Denmark': ('DK', 'DNK', ('dänemark', 'danmark')),
    'Sweden': ('SE', 'SWE', ('schweden', 'sverige')),
    'Norway': ('NO', 'NOR', ('norwegen', 'norge')),
    'Finland': ('FI', 'FIN', ('finnland', 'suomi')),
    'Poland': ('PL', 'POL', ('polen', 'polska')),
    'Czech Republic': ('CZ', 'CZE', ('czechia', 'tschechien')),
    'Hungary': ('HU', 'HUN', ('ungarn',)),
    'Romania': ('RO', 'ROU', ('rumänien',)),
    'United Arab Emirates': ('AE', 'ARE', ('uae', 'vereinigte arabische emirate')),
    'Qatar': ('QA', 'QAT', ('katar',)),
    'Saudi Arabia': ('SA', 'SAU', ('saudi-arabien',)),
    'United States': ('US', 'USA', ('united states of america', 'usa', 'vereinigte staaten')),
    'Canada': ('CA', 'CAN', ('kanada',)),
    'India': ('IN', 'IND', ('indien',)),
    'Singapore': ('SG', 'SGP', ('singapur',)),
}
DEFAULT_COUNTRY = 'Germany'

# These portals are scoped to Germany by a fixed ID, URL or German-city list, so they only run when Germany is selected.
GERMANY_ONLY_PLATFORMS = {
    'man': 'its portal lists German site names only',
    'alten': 'it is ALTEN’s German career site',
    'boeing': 'its listing URL is Boeing’s Germany page',
    'siemens_energy': 'its filter uses Siemens Energy’s Germany ID',
    'siemens_ag': 'its filter uses Siemens AG’s Germany ID',
    'mtu': 'its inventory marks German roles only',
    'mercedes_successfactors': 'it recognises German cities only',
}


def country_name(config=None):
    """The single country one adapter call searches (the pipeline sets it per call)."""
    name = (config or {}).get('country') or DEFAULT_COUNTRY
    if name not in COUNTRIES:
        raise ValueError(f'Unsupported country: {name}')
    return name


def country_code(config=None):
    return COUNTRIES[country_name(config)][0]


def in_country(value, config=None):
    """Whether a portal's country value (name, ISO code or local spelling) is the searched country."""
    if isinstance(value, dict):
        value = value.get('name') or value.get('@id')
    value = str(value or '').strip().casefold()
    name = country_name(config)
    alpha2, alpha3, aliases = COUNTRIES[name]
    return bool(value) and value in {name.casefold(), alpha2.casefold(), alpha3.casefold(), *aliases}


def targets(platform, countries):
    """The countries a portal is searched in, given the user's countries."""
    countries = list(dict.fromkeys(countries or [DEFAULT_COUNTRY]))
    return [c for c in countries if c == 'Germany'] if platform in GERMANY_ONLY_PLATFORMS else countries
