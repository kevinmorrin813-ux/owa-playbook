# Job Radar: phone alerts for your two Notion job trackers

Job Radar watches two databases on your **'26–'27 Goal Setting and Vision Board** page in Notion:

- **Executive Job Search Tracker**, shown in the app as *Executive*
- **Local Electrician Job Search Tracker**, shown in the app as *Electrician*

Every hour it:

1. **Tracks** new rows. Rows whose Stage is *Closed* are skipped.
2. **Summarizes** each row from your Key Resonance Factors / Fit Assessment and Concerns / Meaningful Gaps fields.
3. **Links** to the Job Posting URL and to the row in Notion.
4. **Notifies** your phone with the title, company, fit score and pay. Rows with a fit score of 75 or more get a high-priority alert.

The app is a website you add to your home screen (a PWA). It costs nothing to run. GitHub Actions does the hourly check, GitHub Pages hosts the app, and the free [ntfy](https://ntfy.sh) app delivers the alerts.

```
GitHub Actions (hourly) ──► Notion API: both trackers ──► diff vs. last run
                                                              │
                     app/data/jobs.json ◄─────────────────────┤
                            │                                 └──► ntfy push ──► your phone
                            ▼
                GitHub Pages: Job Radar app (home-screen icon)
```

## One-time setup (about 10 minutes)

### 1. Give Job Radar read access to Notion
1. Go to <https://www.notion.so/profile/integrations> and click **New integration**. Name it "Job Radar", pick your workspace, and choose type **Internal**.
2. Under **Capabilities**, turn on **Read content** only. Save, then copy the **Internal Integration Secret**.
3. In Notion, open **Executive Job Search Tracker**. Click **•••**, then **Connections**, then **Job Radar**. Do the same for **Local Electrician Job Search Tracker**. You can instead connect the parent '26–'27 Goal Setting page, which shares everything beneath it.

### 2. Add the secrets to GitHub
In the repository, open **Settings**, then **Secrets and variables**, then **Actions**, and add:

| Secret | Value |
|---|---|
| `NOTION_TOKEN` | The integration secret from step 1 |
| `NTFY_TOPIC` | A long, hard-to-guess name such as `kevin-jobs-8f3k2q`. Anyone who knows it can read your alerts. |

### 3. Get the alerts on your phone
Install **ntfy** ([iPhone](https://apps.apple.com/app/ntfy/id1625396347) or [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy)). Tap **+** and subscribe to the same topic name.

### 4. Turn on the app
1. Open **Settings**, then **Pages**, and set **Source** to **GitHub Actions**.
2. Merge this branch into `main`. The workflow then runs every hour at :17. To run it straight away, open **Actions**, choose **Job Radar**, and click **Run workflow**.
3. On your phone, open `https://<your-github-username>.github.io/owa-playbook/`. On iPhone, tap **Share**, then **Add to Home Screen**. On Android, tap **⋮**, then **Install app**.

The first run records what is already in both trackers and sends no alerts. After that, each new row triggers one alert. If more than five arrive at once, you get a single digest instead.

## Using the app

- **Feed:** one card per row, with unread rows first, then matches, then newest. Tap the *Executive* or *Electrician* cell at the top to filter.
- **Card:** focus area or trade type, title, company, location and miles, pay, priority and stage, plus a fit-score bar that turns red at 75 or above.
- **Detail:** every tracked field, why it fits, concerns, and buttons for **Job Posting URL** and **Open in Notion**. Tap the bookmark to save it to the *Saved* tab.
- **Settings (gear):** turn either database on or off, edit title keywords and focus areas, and view sync status.

## What counts as a match

Matches are counted in the header and sorted first. A row matches if any of these is true:

- its title contains one of your keywords
- its Focus Area or Trade Type is one you selected
- its Fit Score is 75 or more

The defaults live under `alerts` in [`sources.json`](sources.json). Set `"only_matching": true` if you want push alerts only for matches. Changes you make in the app's settings are saved on that phone only and affect what the app shows, not which alerts are sent.

## If your Notion columns change

Each source in `sources.json` has a `fields` map from Job Radar's names to your Notion column names, for example `"salary": "Published Pay"`. If you rename a column in Notion, update it here too. A missing column is left blank; nothing breaks.

## Running it locally

```bash
cd job-tracker
python -m unittest discover tests        # offline tests using sample Notion rows
NOTION_TOKEN=secret_… python -m tracker.main   # real fetch; add NTFY_TOPIC to send alerts
python -m http.server -d app 8000        # open http://localhost:8000
```

Only the Python standard library is needed.
