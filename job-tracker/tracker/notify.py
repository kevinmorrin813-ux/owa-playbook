"""Phone push notifications through ntfy (free, no account needed).

Install the ntfy app (iOS / Android), subscribe to your private topic name, and set
that same name as the NTFY_TOPIC repository secret. Tapping a notification opens
the job posting.
"""

from __future__ import annotations

import json
import os
import urllib.request

MAX_INDIVIDUAL = int(os.environ.get("JOB_TRACKER_MAX_PUSHES", "5"))


def _publish(server: str, payload: dict, token: str | None) -> None:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(server.rstrip("/") + "/", data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def build_messages(new_jobs: list[dict], topic: str, app_url: str | None) -> list[dict]:
    msgs = []
    for job in new_jobs[:MAX_INDIVIDUAL]:
        first_line = (job.get("summary") or "").split("\n")[0].lstrip("• ").strip()
        body = f"{job.get('company') or 'Unknown company'} · {job.get('location') or 'Location n/a'}"
        if job.get("salary"):
            body += f" · {job['salary']}"
        if first_line:
            body += f"\n{first_line}"
        actions = [{"action": "view", "label": "Open posting", "url": job["url"]}] if job.get("url") else []
        if app_url:
            actions.append({"action": "view", "label": "Open app", "url": app_url})
        msgs.append({
            "topic": topic,
            "title": f"New job ({job.get('source_name')}): {job.get('title')}"[:200],
            "message": body[:1000],
            "click": job.get("url") or app_url or "",
            "tags": ["briefcase"],
            "actions": actions[:3],
        })
    rest = new_jobs[MAX_INDIVIDUAL:]
    if rest:
        lines = [f"• {j.get('title')} — {j.get('company')}" for j in rest[:15]]
        if len(rest) > 15:
            lines.append(f"…and {len(rest) - 15} more")
        msgs.append({
            "topic": topic,
            "title": f"{len(rest)} more new jobs",
            "message": "\n".join(lines),
            "click": app_url or "",
            "tags": ["card_index"],
        })
    return msgs


def notify(new_jobs: list[dict]) -> int:
    topic = os.environ.get("NTFY_TOPIC")
    if not new_jobs:
        return 0
    if not topic:
        print("  (NTFY_TOPIC not set — skipping push notifications)")
        return 0
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
    token = os.environ.get("NTFY_TOKEN")
    app_url = os.environ.get("APP_URL")
    sent = 0
    for msg in build_messages(new_jobs, topic, app_url):
        try:
            _publish(server, msg, token)
            sent += 1
        except Exception as e:  # never fail the whole run over a notification
            print(f"  ! notification failed: {e}")
    return sent
