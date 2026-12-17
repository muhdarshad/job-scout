import React, {useState} from 'react';
import {TIER_SECTIONS, changedSections, fromDraft, maxTotal, toDraft} from './ranking.js';

export function RunProgress({run}) {
  const rows = run?.details?.progress || [];
  if (!run) return <p className="muted">No scrape has run yet.</p>;
  return <section className="run-progress" data-status={run.status} aria-label="Scrape progress"><h3>Current run · {run.status}</h3>{rows.map(row => <div className="progress-row" key={row.name}><div><strong>{row.name}</strong><span>{row.stage}</span></div><progress aria-label={row.name + ' progress'} max={row.total || 1} value={row.total ? row.completed || 0 : run.status === 'Running' ? undefined : 0}/>{row.total > 0 && <small>{row.completed || 0} / {row.total}</small>}</div>)}{!rows.length && <p>{run.status === 'Running' ? 'Preparing sources…' : 'Run finished. See Sources for results.'}</p>}</section>;
}

const FILTER_LISTS = [
  {name:'excluded_titles', title:'Excluded job titles', help:'Titles matching any pattern are skipped while scraping and again by the ranker (for example roles outside your field).'},
  {name:'excluded_seniority', title:'Excluded seniority / level', help:'Matched against the title (and job level in the ranker): students, interns, senior, lead, director and similar.'},
  {name:'not_interested_titles', title:'Not-interested title keywords', help:'The ranker drops matching titles, and they never get the “Likely interested” badge. Whole-word match.'},
  {name:'interested_titles', title:'Likely-interested title keywords', help:'Only drives the “Likely interested” badge and filter, not what is scraped. Whole-word match.'},
  {name:'excluded_requirements', title:'Excluded description requirements', help:'The ranker drops jobs whose description matches (nationality, 5+ years, fluent German and so on).'},
];
const toLines = values => (values || []).join('\n');
const lines = text => text.split('\n').map(value => value.trim()).filter(Boolean);
const DEFAULT_SEARCH = {hours_old:8, location:'Germany', country_indeed:'Germany', results_per_page:20, pages_per_term:2};

const LANGUAGE = [
  ['english_only', 'English only / German not mentioned'], ['basic_german', 'Basic German acceptable (A1–B2, “nice to have”)'],
  ['german_mentioned', 'German mentioned, level unclear'], ['fluent_german', 'Fluent or native German required'],
];
const CONTRACT = [['permanent', 'Full-time / permanent'], ['fixed_term', 'Fixed-term (befristet)'], ['part_time', 'Part-time']];
const LOCATION_FALLBACKS = [['other_germany', 'Elsewhere in Germany'], ['unknown', 'No location given'], ['outside_germany', 'Outside Germany']];

function NumberField({label, value, onChange, min = 0, max = 100, step = 'any'}) {
  return <label className="field number-field"><span>{label}</span><input type="number" required min={min} max={max} step={step} value={value} onChange={event => onChange(event.target.value)}/></label>;
}

function Changed({show}) { return show ? <em className="rule-changed">customised</em> : null; }

function TierEditor({name, tiers, onChange, itemsLabel, valueLabel, max = 100}) {
  const {items, value} = TIER_SECTIONS[name];
  const set = (index, patch) => onChange(tiers.map((tier, i) => i === index ? {...tier, ...patch} : tier));
  return <div className="tier-list">{tiers.map((tier, index) => <div className="tier" key={index}>
    <div className="tier-head"><label className="field"><span>Tier name</span><input required maxLength={60} value={tier.label} onChange={event => set(index, {label:event.target.value})}/></label>
      <NumberField label={valueLabel} value={tier[value]} max={max} onChange={next => set(index, {[value]:next})}/>
      <button type="button" aria-label={'Remove ' + tier.label} onClick={() => onChange(tiers.filter((_, i) => i !== index))}>Remove</button></div>
    <label className="field"><span>{itemsLabel}</span><textarea rows={3} spellCheck={false} value={tier[items]} onChange={event => set(index, {[items]:event.target.value})}/></label>
  </div>)}<button type="button" onClick={() => onChange([...tiers, {label:'New tier', [items]:'', [value]:value === 'multiplier' ? '1' : '0'}])}>Add tier</button></div>;
}

function RankingSection({data, ranking, setRanking}) {
  const defaults = data.ranking_defaults, changed = changedSections(ranking, defaults);
  const set = (section, patch) => setRanking({...ranking, [section]:{...ranking[section], ...patch}});
  const reset = section => setRanking({...ranking, [section]:toDraft(defaults)[section]});
  const header = (section, title) => <h3>{title}<Changed show={changed.includes(section)}/>{changed.includes(section) && <button type="button" className="link-button" onClick={() => reset(section)}>Reset</button>}</h3>;
  const total = maxTotal(fromDraft(ranking));
  return <section className="settings-section"><h2>Ranking methodology</h2>
    <p>Each job's score is the sum of five parts: skills, language, industry, location and contract. Jobs with equal totals are listed newest first. With the weights below a job can score at most <strong>{Number.isFinite(total) ? Math.round(total * 10) / 10 : '—'}</strong> points. Saving re-scores the jobs already stored and applies to every later scrape.</p>
    <details className="methodology"><summary>Saved methodology in plain words</summary><ul>{(data.methodology || []).map(line => <li key={line}>{line}</li>)}</ul></details>
    <div className="rank-grid">
      <div className="rank-card">{header('skills', 'Skills & role fit')}
        <div className="number-row"><NumberField label="Maximum points" value={ranking.skills.max_points} onChange={value => set('skills', {max_points:value})}/><NumberField label="Skills for full points" min={1} max={50} step={1} value={ranking.skills.skills_for_full_points} onChange={value => set('skills', {skills_for_full_points:value})}/></div>
        <small>Points = min(matched skills ÷ skills for full points, 1) × maximum points × seniority multiplier. The skills come from the list above.</small>
        {header('seniority', 'Seniority multiplier')}
        <small>Checked against the job level and title. The first tier with a matching pattern sets the multiplier; jobs matching none keep × 1. Patterns are regular expressions, one per line.</small>
        <TierEditor name="seniority" tiers={ranking.seniority} onChange={tiers => setRanking({...ranking, seniority:tiers})} itemsLabel="Patterns" valueLabel="Multiplier" max={2}/>
      </div>
      <div className="rank-card">{header('language', 'Language')}
        {LANGUAGE.map(([field, label]) => <NumberField key={field} label={label} value={ranking.language[field]} onChange={value => set('language', {[field]:value})}/>)}
        <small>Detected from the job text with fixed English and German phrases (for example “fließend Deutsch” or “German nice to have”).</small>
        {header('contract', 'Contract')}
        {CONTRACT.map(([field, label]) => <NumberField key={field} label={label} value={ranking.contract[field]} onChange={value => set('contract', {[field]:value})}/>)}
      </div>
      <div className="rank-card">{header('location', 'Location')}
        <small>Terms are plain text, one per line, matched anywhere in the job location regardless of case. The highest-scoring matching tier counts.</small>
        <TierEditor name="location" tiers={ranking.location.tiers} onChange={tiers => set('location', {tiers})} itemsLabel="Places (one per line)" valueLabel="Points"/>
        {LOCATION_FALLBACKS.map(([field, label]) => <NumberField key={field} label={label} value={ranking.location[field]} onChange={value => set('location', {[field]:value})}/>)}
      </div>
      <div className="rank-card">{header('industry', 'Industry')}
        <small>Terms are plain text, one per line, matched in the company industry and the first 2,000 characters of the job text. The highest-scoring matching tier counts.</small>
        <TierEditor name="industry" tiers={ranking.industry.tiers} onChange={tiers => set('industry', {tiers})} itemsLabel="Terms (one per line)" valueLabel="Points"/>
        <NumberField label="Any other industry" value={ranking.industry.other} onChange={value => set('industry', {other:value})}/>
      </div>
    </div>
    <button type="button" disabled={!changed.length} onClick={() => setRanking(toDraft(defaults))}>Reset all ranking weights to defaults</button>
  </section>;
}

export function CopyActionsSettings() {
  const [status, setStatus] = useState('');
  const copy = async () => {
    setStatus('Copying…');
    try {
      const response = await fetch('/api/settings/export');
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const text = JSON.stringify(await response.json());
      await navigator.clipboard.writeText(text);
      const size = new TextEncoder().encode(text).length;
      setStatus(`Copied ${(size / 1024).toFixed(1)} KB.` + (size > 40 * 1024 ? ' This is close to GitHub’s 48 KB limit for a variable.' : ''));
    } catch (error) {
      setStatus('Could not copy the settings: ' + error.message);
    }
  };
  return <section className="settings-section"><h2>Telegram notifications (GitHub Actions)</h2>
    <p>The scheduled GitHub Action that sends Telegram notifications cannot read this database. Copy your <strong>saved</strong> settings and paste them into the repository Actions variable <code>JOB_SCOUT_SETTINGS</code> (GitHub → Settings → Secrets and variables → Actions → Variables). Save first, and copy again whenever you change these settings.</p>
    <div className="settings-actions"><button type="button" onClick={copy}>Copy settings for GitHub Actions</button></div>
    {status && <p role="status">{status}</p>}</section>;
}

export function Settings({data, busy, save, openStatuses, openExclusions, openSchedule}) {
  const [draft, setDraft] = useState(data.preferences), [terms, setTerms] = useState(data.preferences.search_terms.join('\n')), [skills, setSkills] = useState(data.preferences.skills.join('\n'));
  const defaults = data.builtin_filter_defaults || {}, hasRules = Boolean(data.builtin_filters), hasRanking = Boolean(data.ranking && data.ranking_defaults);
  const [rules, setRules] = useState(() => Object.fromEntries(FILTER_LISTS.map(({name}) => [name, toLines(data.builtin_filters?.[name])]))), [fullTime, setFullTime] = useState(data.builtin_filters?.full_time_only ?? true);
  const [ranking, setRanking] = useState(() => hasRanking ? toDraft(data.ranking) : null);
  const [cap, setCap] = useState(String(draft.result_cap ?? ''));
  const [search, setSearch] = useState(() => Object.fromEntries(Object.entries({...DEFAULT_SEARCH, ...draft.job_board_search}).map(([key, value]) => [key, String(value)])));
  const [windowDays, setWindowDays] = useState(String(draft.posted_within_days ?? 1));
  const countries = draft.countries?.length ? draft.countries : ['Germany'], supported = data.countries || ['Germany'];
  const toggle = (field, value) => { const current = field === 'countries' ? countries : draft[field]; setDraft({...draft,[field]:current.includes(value) ? current.filter(item => item !== value) : [...current,value]}); };
  const submit = event => {
    event.preventDefault();
    save({...draft, search_terms:lines(terms), skills:lines(skills), posted_within_days:Number(windowDays),
      result_cap:cap.trim() === '' ? null : Number(cap), countries,
      job_board_search:{...search, hours_old:Number(search.hours_old), results_per_page:Number(search.results_per_page), pages_per_term:Number(search.pages_per_term)},
      ...(hasRules && {builtin_filters:{...Object.fromEntries(FILTER_LISTS.map(({name}) => [name, lines(rules[name])])), full_time_only:fullTime}}),
      ...(hasRanking && {ranking:fromDraft(ranking)})});
  };
  const perTerm = Number(search.results_per_page) * Number(search.pages_per_term);
  return <div className="settings-page"><RunProgress run={data.runs[0]}/><form onSubmit={submit}>
    <section className="settings-section"><h2>Sources &amp; search scope</h2>
      <p>Company career portals (CS) and LinkedIn / Indeed (LS) have separate settings. Each setting applies to every source in its group.</p>
      <div className="scope-block"><h3>Company career portals (CS)</h3>
        <div className="scope-fields">
          <label className="field window-field"><span>Posting window</span><span className="inline-input">Jobs posted in the last <input type="number" required min={1} max={30} step={1} value={windowDays} onChange={event => setWindowDays(event.target.value)} aria-label="Career portal posting window in days"/> days</span></label>
          <label className="field window-field"><span>Result cap</span><span className="inline-input">At most <input type="number" min={1} max={1000} step={1} placeholder="No limit" value={cap} onChange={event => setCap(event.target.value)} aria-label="Career portal result cap"/> jobs per portal per scrape</span></label>
        </div>
        <p>Portals compare posting dates, so 1 day keeps jobs posted today or yesterday; portals that filter by date skip jobs with no posting date. The cap counts jobs after the country and date checks, across all selected countries. Leave it empty for no limit.</p>
        <fieldset className="country-field"><legend>Countries to search</legend><div className="country-grid">{supported.map(country => <label key={country}><input type="checkbox" checked={countries.includes(country)} disabled={countries.length === 1 && countries.includes(country)} onChange={() => toggle('countries', country)}/>{country}</label>)}</div></fieldset>
        <p>Every portal searches each selected country in turn. Portals marked “Germany only” are tied to Germany by a fixed ID, URL or city list, and are skipped when Germany is not selected. Portals marked with their own countries, such as “United Arab Emirates only”, always search just those countries, whatever is selected here. Countries other than Germany use each portal’s own country filter and have not been tried on every portal, so check the Sources page after the first run.</p>
        <table className="source-table"><thead><tr><th>Run</th><th>Portal</th><th>Countries searched</th></tr></thead><tbody>{data.sites.map(site => <tr key={site.id}>
          <td><input type="checkbox" aria-label={'Run ' + site.name} checked={draft.enabled_sites.includes(site.id)} onChange={() => toggle('enabled_sites',site.id)}/></td>
          <td>{site.name}</td>
          <td className={site.germany_only ? 'muted-cell' : ''} title={site.germany_only ? 'Germany only: ' + site.germany_only : undefined}>{site.germany_only ? (countries.includes('Germany') ? 'Germany only' : 'Skipped · Germany only') : site.fixed_countries ? site.fixed_countries.join(', ') + ' only' : countries.join(', ')}</td></tr>)}</tbody></table>
      </div>
      <div className="scope-block"><h3>LinkedIn &amp; Indeed (LS)</h3>
        <div className="settings-sites">{['linkedin','indeed'].map(site => <label key={site}><input type="checkbox" checked={draft.job_boards.includes(site)} onChange={() => toggle('job_boards',site)}/>{site}</label>)}</div>
        <label className="field window-field"><span>Posting window</span><span className="inline-input">Jobs posted in the last <input type="number" required min={1} max={720} step={1} value={search.hours_old} onChange={event => setSearch({...search, hours_old:event.target.value})} aria-label="Job board posting window in hours"/> hours</span></label>
        <div className="board-fields">
          <label className="field"><span>Search location</span><input required maxLength={80} value={search.location} onChange={event => setSearch({...search, location:event.target.value})}/></label>
          <label className="field"><span>Indeed country</span><input required maxLength={60} value={search.country_indeed} onChange={event => setSearch({...search, country_indeed:event.target.value})}/></label>
          <NumberField label="Results per page" min={1} max={100} step={1} value={search.results_per_page} onChange={value => setSearch({...search, results_per_page:value})}/>
          <NumberField label="Pages per search term" min={1} max={10} step={1} value={search.pages_per_term} onChange={value => setSearch({...search, pages_per_term:value})}/>
        </div>
        <p>LinkedIn and Indeed filter by hours since posting (up to 720 hours, or 30 days). Each search term fetches up to {Number.isFinite(perTerm) ? perTerm : '—'} jobs per board and stops early at an empty page. Job boards run only when enabled in the schedule.</p><button type="button" onClick={openSchedule}>Schedule · {data.schedule.enabled ? data.schedule.interval_minutes + ' minutes' : 'paused'}</button>
      </div></section>
    <section className="settings-section"><h2>Search terms &amp; skills</h2><div className="settings-columns"><label className="field">LinkedIn / Indeed search terms<textarea rows={9} value={terms} onChange={event => setTerms(event.target.value)}/></label><label className="field">Skills used for extraction and ranking<textarea rows={9} value={skills} onChange={event => setSkills(event.target.value)}/></label></div><p>One entry per line. Changes apply to the next scrape; skill changes also re-score stored jobs. Empty skills means no skill-match points.</p></section>
    {hasRanking && <RankingSection data={data} ranking={ranking} setRanking={setRanking}/>}
    <section className="settings-section"><h2>Filters &amp; tracking</h2><div className="settings-actions"><button type="button" onClick={openExclusions}>Title exclusions</button><button type="button" onClick={openStatuses}>Customize statuses</button></div><label className="check-field"><input type="checkbox" checked={draft.exclude_linkedin_reposts} onChange={event => setDraft({...draft,exclude_linkedin_reposts:event.target.checked})}/>Skip explicitly labeled LinkedIn reposts</label><p>Unknown repost status is kept. Public pages may not expose a repost label; dates alone are not used to infer one.</p><label className="check-field"><input type="checkbox" checked={draft.cleanup_archived} onChange={event => setDraft({...draft,cleanup_archived:event.target.checked})}/>Delete Not interested / Not fit jobs after 24 hours</label><p>The timer starts at assignment. Undo or restore a job before it expires. The running worker deletes job details and notes; only an identity hash remains to prevent re-import. Existing archive entries get a fresh 24-hour timer on upgrade.</p></section>
    {hasRules && <section className="settings-section"><h2>Built-in scraper filters</h2><p>These rules used to be fixed in the scraper code. One regular expression per line, case-insensitive (for example <code>\bsenior\b</code>). Leave a list empty to turn it off. Changes apply to the next scrape and are checked when you save; stored jobs are not removed retroactively, but the “Likely interested” badge updates immediately.</p>
      <div className="rule-grid">{FILTER_LISTS.map(({name,title,help}) => { const changed = rules[name] !== toLines(defaults[name]); return <div className="rule-card" key={name}><label className="field"><span>{title}{changed && <em className="rule-changed">customised</em>}</span><textarea rows={8} spellCheck={false} value={rules[name]} onChange={event => setRules({...rules,[name]:event.target.value})}/></label><small>{help}</small><button type="button" disabled={!changed} onClick={() => setRules({...rules,[name]:toLines(defaults[name])})}>Reset to defaults</button></div>; })}</div>
      <label className="check-field"><input type="checkbox" checked={fullTime} onChange={event => setFullTime(event.target.checked)}/>Keep only full-time jobs (or jobs with no stated job type)</label>
      <p>“Title exclusions” above adds plain keywords on top of these rules. Posting windows, result cap, countries and job-board search are under Sources &amp; search scope.</p></section>}
    <button className="primary" disabled={busy}>Save settings</button>
  </form><CopyActionsSettings/></div>;
}
