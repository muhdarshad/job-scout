// Ranking weights in the Settings form: lists are edited as one entry per line, numbers as typed text.
export const TIER_SECTIONS = {
  seniority: {items: 'patterns', value: 'multiplier'},
  industry: {items: 'terms', value: 'points'},
  location: {items: 'terms', value: 'points'},
};
export const POINT_FIELDS = {
  skills: ['max_points', 'skills_for_full_points'],
  language: ['english_only', 'basic_german', 'german_mentioned', 'fluent_german'],
  industry: ['other'],
  location: ['other_germany', 'unknown', 'outside_germany'],
  contract: ['permanent', 'fixed_term', 'part_time'],
};
export const SECTIONS = ['skills', 'seniority', 'language', 'industry', 'location', 'contract'];

const lines = text => String(text ?? '').split('\n').map(value => value.trim()).filter(Boolean);

function mapTiers(tiers, name, convert) {
  const {items, value} = TIER_SECTIONS[name];
  return tiers.map(tier => ({label: String(tier.label ?? '').trim(), [items]: convert.items(tier[items]), [value]: convert.value(tier[value])}));
}

export function toDraft(ranking) {
  const draft = structuredClone(ranking);
  const convert = {items: values => (values || []).join('\n'), value: String};
  draft.seniority = mapTiers(ranking.seniority, 'seniority', convert);
  for (const name of ['industry', 'location']) draft[name].tiers = mapTiers(ranking[name].tiers, name, convert);
  for (const [name, fields] of Object.entries(POINT_FIELDS)) for (const field of fields) draft[name][field] = String(ranking[name][field]);
  return draft;
}

export function fromDraft(draft) {
  const ranking = structuredClone(draft);
  const convert = {items: lines, value: Number};
  ranking.seniority = mapTiers(draft.seniority, 'seniority', convert);
  for (const name of ['industry', 'location']) ranking[name].tiers = mapTiers(draft[name].tiers, name, convert);
  for (const [name, fields] of Object.entries(POINT_FIELDS)) for (const field of fields) ranking[name][field] = Number(draft[name][field]);
  return ranking;
}

// Highest reachable total: the same formula as max_total in scraper/job_scoring.py.
export function maxTotal(ranking) {
  const best = values => Math.max(...values.filter(Number.isFinite));
  const tiers = name => [...ranking[name].tiers.map(tier => tier.points), ...POINT_FIELDS[name].map(field => ranking[name][field])];
  return ranking.skills.max_points + best(Object.values(ranking.language)) + best(tiers('industry')) + best(tiers('location')) + best(Object.values(ranking.contract));
}

const canonical = value => Array.isArray(value) ? value.map(canonical)
  : value && typeof value === 'object' ? Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])])) : value;
export const sameSection = (a, b) => JSON.stringify(canonical(a)) === JSON.stringify(canonical(b));
export const changedSections = (draft, defaults) => {
  const ranking = fromDraft(draft);
  return SECTIONS.filter(name => !sameSection(ranking[name], defaults[name]));
};
