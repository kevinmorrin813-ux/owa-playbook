# Job Radar — mobile job tracker

Job Radar watches **two job databases**. Every hour it:

1. **Tracks** postings that match your keywords and remembers which ones it has already seen.
2. **Summarizes** each one in about three lines. It uses Claude if you add an API key; without one it builds a summary from the posting text.
3. **Links** straight to the original posting.
4. **Notifies** your phone about new jobs. Tapping the alert opens the posting.

The app is a website you add to your home screen (a PWA). It works on iPhone and Android without an app store, and it costs nothing to run. GitHub Actions does the hourly checks, GitHub Pages hosts the app, and the free [ntfy](https://ntfy.sh) app delivers the alerts.

```
GitHub Actions (hourly) ──► fetch both databases ──► filter ──► diff vs. history
                                                              │
                     app/data/jobs.json ◄── summarize new ◄───┘
                            │                     └──► ntfy push ──► your phone
                            ▼
                GitHub Pages: Job Radar app (home-screen icon)
```

## One-time setup (about 10 minutes)

### 1. Choose your two job databases
Edit [`sources.json`](sources.json). It ships with two free, keyless public boards (Remotive and RemoteOK) so it works straight away. Change each entry's `type` to point at your own boards:

| type | Use for | Settings |
|---|---|---|
| `greenhouse` | Any company careers page on Greenhouse (`boards.greenhouse.io/<board>`) | `"board": "companyname"` |
| `lever` | Careers pages on Lever (`jobs.lever.co/<company>`) | `"company": "companyname"` |
| `ashby` | Careers pages on Ashby (`jobs.ashbyhq.com/<org>`) | `"organization": "orgname"` |
| `usajobs` | Federal jobs | `"keyword"`, `"location"`. Needs the `USAJOBS_API_KEY` and `USAJOBS_EMAIL` secrets ([free key](https://developer.usajobs.gov/)) |
| `rss` | Any job board with an RSS or Atom feed | `"url": "https://…"` |
| `json` | Any other JSON job API | `"url"`, `"list_path"`, `"fields"` (see below) |
| `remotive` / `remoteok` | Remote-job boards | `"category"` / `"tag"` |

Example: watching a careers page plus federal jobs:
```json
"sources": [
  { "id": "db1", "name": "Acme Careers", "type": "greenhouse", "board": "acme" },
  { "id": "db2", "name": "USAJOBS", "type": "usajobs", "keyword": "marketing", "location": "Mobile, Alabama" }
]
```
Example `json` source:
```json
{ "id": "db2", "name": "My Board", "type": "json", "url": "https://example.com/api/jobs",
  "list_path": "data.results",
  "fields": { "id": "id", "title": "title", "company": "company.name", "location": "city",
              "url": "link", "posted": "created_at", "description": "body" } }
```

**Filters.** `keywords` keeps only jobs whose title or tags contain one of the words. Leave the list empty (`[]`) to keep everything. `exclude_keywords` drops matches, and `max_age_days` ignores old postings. You can also put any of these inside a single source to override the global setting for that source.

### 2. Turn on the phone alerts
1. Install **ntfy** from the App Store or Google Play.
2. Make up a hard-to-guess topic name, for example `job-radar-k7x93q`. Anyone who knows the name can read the alerts, so treat it like a password.
3. In the ntfy app, tap **+** and subscribe to that topic.
4. In GitHub, go to **Settings → Secrets and variables → Actions → New repository secret**. Name it `NTFY_TOPIC` and paste the topic name as the value.

### 3. (Optional) Use Claude for the summaries
Add an `ANTHROPIC_API_KEY` repository secret. Each new job then gets a three-bullet summary covering the role, the requirements, and pay and location. Only new postings are summarized, at most 25 per run (`JOB_TRACKER_MAX_AI_SUMMARIES`). Without the key, the built-in summarizer is used.

### 4. Publish the app
1. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
2. The workflow (`.github/workflows/job-tracker.yml`) runs every hour at :17. It also runs when you click **Actions → Job Radar → Run workflow**.
3. Hourly runs only start once this code is on the repository's **default branch**, so merge it to `main` first. Under **Settings → Environments → github-pages**, check that the deployment branch rule allows that branch.
4. Open `https://<your-username>.github.io/owa-playbook/` on your phone, then add it to your home screen:
   - **iPhone (Safari):** Share → *Add to Home Screen*
   - **Android (Chrome):** ⋮ → *Install app*

## Using the app
- **New**: postings you haven't looked at yet. Tapping *Open*, *Save*, *Applied* or ✕ marks a job as seen.
- **All**: every open posting from both databases. Use the chips to show one database at a time.
- **Saved / Applied**: your shortlist and the jobs you've applied to. These are stored on your phone.
- Tap a summary to expand it. Postings that disappear from a database are marked *closed* and kept for 30 days.
- The footer shows when each database was last checked and whether that check failed.
- **First run:** the first check of a new source records a baseline and sends no alerts, so you aren't flooded with the whole backlog. Alerts start on the next run.

## Running locally
```bash
cd job-tracker
python -m tracker.main --dry-run          # fetch and print, write and send nothing
python -m tracker.main                    # full run (set NTFY_TOPIC to get alerts)
python -m unittest discover -s tests      # tests
python -m http.server -d app 8000         # preview the app at http://localhost:8000
```
The tracker uses only the Python standard library. `pip install anthropic` is needed only for Claude summaries.

## Settings (environment variables)
| Variable | Default | Purpose |
|---|---|---|
| `NTFY_TOPIC` | none | ntfy topic for alerts (no alerts if unset) |
| `NTFY_SERVER` / `NTFY_TOKEN` | `https://ntfy.sh` / none | Self-hosted or protected ntfy |
| `JOB_TRACKER_MAX_PUSHES` | `5` | Alerts sent one per job; any extra are grouped into one digest alert |
| `ANTHROPIC_API_KEY` | none | Turns on Claude summaries |
| `JOB_TRACKER_MODEL` | `claude-opus-5-5` | Model used for summaries |
