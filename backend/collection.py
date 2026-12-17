"""Scrape and rank with the user's settings, without touching the database.

The local worker loads the settings from PostgreSQL; the scheduled cloud job passes them in from an
exported JSON blob. Both run this same code path.
"""
import json, os, sys, tempfile
from pathlib import Path
import yaml
from .preferences import ROOT as SCRAPER_ROOT

sys.path.insert(0, str(SCRAPER_ROOT))


def collect_jobs(preferences, rules, scoring, keywords, include_ls, report=None, should_stop=None):
    """Return (ranked rows, per-source stats) for merged preferences, resolved rules and scoring."""
    from src.webscraper.pipeline import run_pipeline
    from job_ranker_v2 import rank_dataframe
    # Empty per-run history directory disables workbook-based duplicate removal.
    # Database source identity preserves records and user tracking across runs.
    with tempfile.TemporaryDirectory() as directory:
        csv = str(Path(directory) / 'jobs.csv')
        config = yaml.safe_load((SCRAPER_ROOT / 'config/sites.yaml').read_text(encoding='utf-8'))
        for group in ('workday_sites', 'other_sites'):
            config[group] = [site for site in config.get(group, []) if f"{group}:{site['company']}" in preferences['enabled_sites']]
            # Company portals share one posting window, result cap (None = no limit) and country list.
            for site in config[group]:
                site.update(posted_within_days=preferences['posted_within_days'], max_results=preferences['result_cap'],
                            countries=preferences['countries'])
        ls_config = yaml.safe_load((SCRAPER_ROOT / 'config/jobspy.yaml').read_text(encoding='utf-8'))
        search = preferences['job_board_search']
        ls_config.update(sites=preferences['job_boards'], search_terms=preferences['search_terms'], exclude_reposts=preferences['exclude_linkedin_reposts'],
                         hours_old=search['hours_old'], google_days=max(1, -(-search['hours_old'] // 24)),
                         location=search['location'], country_indeed=search['country_indeed'],
                         results_per_page=search['results_per_page'], pages_per_term=search['pages_per_term'])
        config_file, ls_file = Path(directory) / 'sites.yaml', Path(directory) / 'jobspy.yaml'
        config_file.write_text(yaml.safe_dump(config), encoding='utf-8')
        ls_file.write_text(yaml.safe_dump(ls_config), encoding='utf-8')
        frame = run_pipeline(workers=int(os.getenv('SCRAPE_WORKERS', '4')),
            include_ls=include_ls and bool(preferences['job_boards']) and bool(preferences['search_terms']), output_path=csv, progress=False, excluded_keywords=keywords,
            config_path=config_file, ls_config_path=ls_file, report=report, skill_keywords=preferences['skills'], rules=rules, should_stop=should_stop)
        if report:
            report('Ranking', 'Scoring jobs', None, None)
        ranked = rank_dataframe(csv, directory, skill_keywords=preferences['skills'], rules=rules, scoring=scoring)
        if not ranked.empty:
            ranked['matched_skills'] = ranked['matched_skills'].map(sorted)
        rows = json.loads(ranked.to_json(orient='records'))
        if report:
            report('Ranking', 'Complete', 1, 1)
        return rows, frame.attrs.get('site_stats', [])
