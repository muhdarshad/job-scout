# Job Scout

A local-first job discovery and application tracker. Job Scout regularly scrapes company career portals (Airbus, Lufthansa, BMW, Siemens, Bosch and more) and, optionally, LinkedIn and Indeed. It ranks the results and lets you review, filter and track applications in your browser.

It runs as a React frontend, a FastAPI backend, a PostgreSQL database and a scheduled Python scraping worker, all started together with Docker Compose.

## Screenshots

**Discover**: new jobs, ranked and filterable, with extracted requirements and skills.

![Discover view](docs/screenshots/discover.png)

**Applications**: a board for tracking application stages, including custom stages.

![Applications board](docs/screenshots/applications.png)

**Settings**: search terms, skills, tracking options and the editable scraper filters.

![Settings](docs/screenshots/settings.png)

## Tech stack

| Layer | Tools |
| --- | --- |
| Frontend | React 19, Vite, plain CSS, Phosphor Icons, browser Notification and Web Locks APIs |
| Backend | Python 3.12, FastAPI, Uvicorn, SQLAlchemy 2 |
| Database | PostgreSQL 17 (SQLite for demo mode) |
| Scraping and data | Requests, BeautifulSoup, pandas, PyYAML, a vendored JobSpy fork (LinkedIn/Indeed) |
| Export | openpyxl (Excel) |
| DevOps | Docker, Docker Compose (multi-stage build, health checks), GitHub Actions CI |
| Testing | pytest, httpx, Node test runner |

## Engineering highlights

- **20+ scraper adapters** for company career portals (Workday, SuccessFactors, custom APIs and HTML pages) that all produce one common job schema. They run in parallel with a thread pool and are paced to avoid overloading the sites.
- **NLP-style requirement extraction**: German level, years of experience and skills are pulled out of free-text descriptions in German and English, then fed into a personalized ranking.
- **One scheduled worker at a time**: a PostgreSQL advisory lock stops two workers from scraping at once. Runs are spaced from when the last one finished, and an unfinished run is marked *Interrupted* after a restart.
- **Stop a scrape**: while a run is going, **Stop scrape** (next to *Check for jobs*) ends it: each source stops at its next request or page, which for most sources takes a few seconds. A LinkedIn / Indeed search first finishes the page it is fetching, which can take a minute or two; the button shows *Stopping…* until then. Jobs from sources that already finished are kept, and the run is marked *Stopped*. A queued scrape that has not started can be cancelled the same way.
- **Edits don't overwrite each other**: each job has a version number, so a stale edit is rejected instead of silently replacing a newer one. Bulk status changes and undo succeed or fail as a whole.
- **Duplicate-free storage**: jobs are keyed by source and source ID, so scraped fields refresh while your notes and statuses stay. Deleted jobs leave only a hash marker, which stops them from coming back.
- **Rules you can edit at runtime**: the scraper filters used to be hard-coded. They are now validated regular-expression lists that you change from the UI.
- **Safe Excel export**: scraped text is written in a way that can't turn into spreadsheet formulas, and long descriptions are split across cells.
- **Runs only on your machine**: Docker Compose binds the app to localhost, runs it as a non-root container user and keeps the database in a persistent volume. CI runs the backend, scraper and frontend tests on every push.

## Requirements

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows, macOS or Linux), installed and running
- [Git](https://git-scm.com/downloads) to download the project (or download the ZIP from GitHub)

## Quick start

1. **Download the project**

   ```bash
   git clone https://github.com/muhdarshad/job-scout.git
   cd job-scout
   ```

2. **Create your environment file**

   ```bash
   # macOS/Linux
   cp .env.example .env
   # Windows PowerShell
   Copy-Item .env.example .env
   ```

   Open `.env` and replace the example `POSTGRES_PASSWORD` with a long random alphanumeric password.

3. **Build and start everything**

   ```bash
   docker compose up --build -d
   ```

   The first build takes a few minutes.

4. **Open the app** at <http://localhost:8000>.

The database starts empty. The worker runs its first scrape right away, which can take several minutes, and then runs again 30 minutes after each scrape finishes. New jobs appear on their own because the page refreshes automatically.

Scraping only happens while your computer is awake and Docker is running. To get notifications while it is off, set up [Telegram notifications](#telegram-notifications-github-actions).

## Everyday commands

| Task | Command |
| --- | --- |
| Follow scraper logs | `docker compose logs -f worker` |
| Stop the app | `docker compose stop` |
| Start it again | `docker compose start` |
| Update to the latest version | `git pull` then `docker compose up --build -d` |

Your data is stored in a Docker volume and survives stops, restarts, updates and `docker compose down`.

> **Warning:** `docker compose down -v` deletes the database volume and all your jobs and notes.

### Backup

```bash
docker compose exec db pg_dump -U scout -d jobscout -Fc -f /tmp/jobscout.dump
docker compose cp db:/tmp/jobscout.dump ./jobscout.dump
```

Keep backups outside the repository (`*.dump` is already git-ignored).

## Features

- **Discover**: review new jobs. Filter by company, source (`CS` = company site, `LS` = LinkedIn/Indeed job board), German requirement and required experience. Search titles, companies, locations and notes.
- **Applications board**: move jobs between Shortlisted, Applied and Interview by dragging them or from the details dialog. You can add and rename stages, and **Undo last assignment** reverses the last status change.
- **Job details**: shows the original description, the requirements extracted from it, matched skills and a personalized ranking (0–80 with the default weights) with its five parts: skills, language, industry, location and contract. The ranking is a relevance score, not a probability.
- **Bulk actions**: select jobs to assign a status, open their links, or **Export selected** to Excel. The export includes notes, statuses and full descriptions.
- **Archive**: *Not interested* and *Not fit* jobs are collapsed into an archive. They are deleted automatically after 24 hours, and you can turn that off in Settings.
- **Result alerts**: you can opt into a sound or desktop notification when a scrape finds new jobs. Alerts only work while the tab is open.
- **Sources**: shows run history, live progress, per-source errors and pause/resume controls.

## Configuration

Most options are in the app's **Settings** screen:

- turn individual company sources and LinkedIn/Indeed on or off, and edit search terms
- set company career portals (CS) and LinkedIn/Indeed (LS) separately. CS has a **posting window** in days, one **result cap** per portal, and the **countries to search**. Seven portals are tied to Germany and are skipped without it. LS has its own posting window in hours, plus search location, Indeed country and pagination
- set the skills used for extraction and ranking
- edit the **Ranking methodology**: points for skills (and seniority multipliers), language, industry tiers, location tiers (North Rhine-Westphalia scores highest by default) and contract type. Defaults live in `scraper/job_scoring.py`; saving re-scores stored jobs
- set the scrape schedule and interval
- customize the application statuses
- set **Title exclusions**: plain keywords that hide unwanted jobs, which you can reveal again with *Show keyword-excluded jobs*
- edit the **Built-in scraper filters**: the regular expressions for excluded titles, seniority levels, requirements and "likely interested" keywords. Each list can be reset to its defaults, which live in `scraper/job_rules.py`

Settings take effect on the next scrape. Jobs that are already stored are not removed retroactively; ranking and skill changes re-score them immediately.

Settings saved in the app are kept in the Postgres volume (`postgres_data`). Rebuilding or restarting the containers keeps them; only `docker compose down -v` or deleting the volume removes them. The defaults for a fresh install come from `scraper/config/sites.yaml` and `scraper/config/jobspy.yaml`: one day for career portals and eight hours for LinkedIn/Indeed. If the app has been offline for a long time, widen these windows for one catch-up run.

## Telegram notifications (GitHub Actions)

The local worker only scrapes while your computer is on. A scheduled GitHub Action, `.github/workflows/telegram_notifications.yml`, runs the same scrape and ranking in the cloud and sends the results to Telegram, so notifications keep arriving while your computer is off. It uses the code path the local worker uses (enabled portals, posting window, result cap, countries, skills, rules and ranking), without Docker or a database. The local worker never sends Telegram messages, so you get no duplicates.

| Run | When (Europe/Berlin) | Sends |
| --- | --- | --- |
| Incremental | hourly at :17, 07:17–18:17 | jobs not already sent earlier that day |
| Daily digest | 19:10 | every job found that day, sent or not, ranked together |

Each run sends one page with every job it found, then a message that lists only the *likely interested* jobs: title, company, location, score, posting date and time, and link. Long lists are split across several messages. If an incremental run finds nothing new, you get one short "No new jobs" message and no file.

The page is a single HTML file made for phones, laid out like the app's Discover view. Likely-interested jobs come first. Each card shows the score and its five parts, the requirements, skills and posting time, and a large **Open job** button; tap **Requirements & description** to read the full text. It uses no JavaScript and loads nothing from the internet, so it works offline: tap the file in Telegram to open it in Telegram's viewer or your browser. It follows your phone's light or dark mode. To get the Excel workbook as well, set `NOTIFY_ATTACHMENTS: 'html,xlsx'` in the workflow, or `xlsx` for the workbook only. LinkedIn and Indeed are off in the cloud, because they often block GitHub's runner IP addresses. To try them anyway, set `INCLUDE_JOB_BOARDS: 'true'` in the workflow.

### 1. Create the bot and find your chat ID

1. In Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot`, and choose a name and a username ending in `bot`. BotFather replies with a **bot token** such as `123456789:AA…`. Treat it like a password.
2. Open a chat with your new bot and send it any message. A bot cannot message you until you have written to it first.
3. In a browser, open `https://api.telegram.org/bot<TOKEN>/getUpdates`, with your token in place of `<TOKEN>`. In the reply, the number at `"chat":{"id":…` is your **chat ID**. For a group, add the bot to the group, send a message there and use the group's ID, which is negative. Don't share this URL, because it contains the token.

### 2. Add the secrets and the settings variable

Use the [GitHub CLI](https://cli.github.com/) from the repository folder. `gh secret set` asks for each value, so the values stay out of your shell history:

```bash
gh secret set TELEGRAM_BOT_TOKEN
gh secret set TELEGRAM_CHAT_ID
```

Your preferences, rules and ranking weights are stored in the local database, which the Action can't reach. Export them into the repository **Actions variable** `JOB_SCOUT_SETTINGS`. Rebuild the app first so the container has the export command (`docker compose up --build -d`), then run:

```bash
docker compose exec -T app python -m backend.export_settings | gh variable set JOB_SCOUT_SETTINGS
```

Run it again whenever you change Settings. You can also click **Copy settings for GitHub Actions** at the bottom of Settings and paste the result under GitHub → Settings → Secrets and variables → Actions → Variables. Both copy what is *saved*, so save your changes first. The blob is checked with the same validation as the Settings screen. If it is missing or invalid, the Action uses the built-in defaults and writes a warning in the run log. GitHub limits one variable to 48 KB, and the export warns above 40 KB.

The settings are not committed, because this repository is public. Run logs of a public repository are public too, so outside a dry run the notifier throws away the scraper's own output and logs only counts and the names of failed portals: no job titles, URLs or settings.

### 3. Test it

Scheduled workflows run from the default branch, so merge to `main` first. Then go to **Actions → Telegram notifications → Run workflow**, pick a mode and run it, or use the CLI:

```bash
gh workflow run telegram_notifications.yml -f mode=incremental
gh run watch
```

The **dry_run** option prints the Telegram payloads in the run log instead of sending them. That log is public, so prefer a local dry run, which needs no token and doesn't change any state:

```bash
pip install -r requirements.txt
python -m automation.scheduled_run --mode incremental --state-dir .telegram-state --dry-run --save-attachments preview
```

### How state is kept

Jobs are deduplicated per Berlin day, so the first run each morning sends again any job from the day before that is still listed. With the default one-day posting window that includes yesterday's postings.

The Action records what it sent in one CSV per Berlin day and keeps 30 days. The state is stored with `actions/cache`, never committed, so your job search stays private. Each run restores the newest state, then saves a new cache only if the run succeeded. The state is written only after Telegram has accepted every message, so a failed delivery is retried on the next run. GitHub removes caches that haven't been used for 7 days. If the state is lost, the next run counts as the first run of the day and re-sends that day's jobs once.

If every source fails, for example because the runner is blocked, the run fails and GitHub emails you. You don't get a misleading "No new jobs" message.

### Limits of scheduled workflows

- **Disabled after 60 days without activity.** In a public repository, GitHub disables scheduled workflows when there has been no repository activity for 60 days, and emails you before it does. To turn it back on, open **Actions → Telegram notifications → Enable workflow**, or run `gh workflow enable telegram_notifications.yml`. A push to the repository also counts as activity.
- **Runs can start late.** When GitHub Actions is busy, especially at the top of the hour, scheduled runs can start several minutes late, and under very high load some are dropped. The schedules use :17 and :10 to avoid the busiest minute, but a notification can still arrive later than the times above.
- **Daylight saving time** is handled by the schedule's `timezone: Europe/Berlin` setting, so runs keep their Berlin times all year.

## Development

You need Python 3.12 and Node.js 22.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt pytest httpx
npm ci
```

**Run without Docker (demo mode).** This uses a local SQLite database (`preview.db`) filled with sample data. Scraping is disabled.

```bash
# macOS/Linux
DEMO_MODE=1 uvicorn backend.api:app --port 8000
# Windows PowerShell
$env:DEMO_MODE='1'; uvicorn backend.api:app --port 8000
```

In a second terminal, run `npm run dev` and open the URL it prints (usually <http://localhost:5173>). The scheduled worker needs PostgreSQL, so use Docker for real scraping.

**Tests** (GitHub Actions also runs these on every push):

```bash
python -m pytest tests/test_app.py tests/test_notifier.py -q
cd scraper && python -m pytest tests -q && cd ..
npm run test:unit
npm run build
npm run test:sites
```

## Project layout

```
backend/     FastAPI API, database models and scheduled worker
automation/  Telegram notifier run by GitHub Actions
src/         React frontend
scraper/     Scraper platforms, JobSpy fork, requirement extractor and ranker
scraper/config/  Source configuration (sites.yaml, jobspy.yaml)
tests/       Backend and frontend tests
```

## Notes and limitations

- The app is reachable only from your own computer (`127.0.0.1`) and has no login. Do not expose it to a network or the internet without adding authentication and HTTPS.
- Career portals change without notice, so individual scrapers can break. Check the **Sources** screen for per-source errors.
- All jobs are loaded into the browser for filtering. A very large database may need server-side pagination.
- Company logos are small website favicons. See `public/logos/SOURCES.md` for where they came from.

## License

[MIT](LICENSE). The bundled JobSpy fork is under its own license in `scraper/vendor/JobSpy/LICENSE`.
