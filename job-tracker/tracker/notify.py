"""Phone push notifications through ntfy (free, no account needed).

Install the ntfy app (iOS / Android), subscribe to your private topic name, and set
that same name as the NTFY_TOPIC repository secret. Tapping a notification opens
the job posting.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request

MAX_INDIVIDUAL = int(os.environ.get("JOB_TRACKER_MAX_PUSHES", "5"))


def _publish(server: str, payload: dict, token: str | None) -> None:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(server.rstrip("/") + "/", data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def pay_short(pay: str) -> str:
    """'$140,000 - $165,000 a year' -> '$140k–$165k/yr'; '$27 - $30 an hour' -> '$27–$30/hr'."""
    if not pay:
        return "Pay not published"
    nums = re.findall(r"\$[\d,.]+", pay)
    if not nums:
        return pay
    if re.search(r"hour|/hr", pay, re.I):
        return "–".join(nums) + "/hr"
    try:
        return "–".join(f"${round(float(n.strip('$').replace(',', '')) / 1000)}k" for n in nums) + "/yr"
    except ValueError:
        return pay


def short_company(name: str) -> str:
    return re.sub(r"\s*\(.*\)\s*$", "", name or "")


def build_messages(new_jobs: list[dict], topic: str, app_url: str | None) -> list[dict]:
    msgs = []
    for job in new_jobs[:MAX_INDIVIDUAL]:
        fit = job.get("fit")
        sub = " · ".join([short_company(job.get("company")) or "Unknown company",
                          f"Fit {fit if fit is not None else '—'}", pay_short(job.get("salary"))])
        why = (job.get("summary") or "").split("\n")[0].lstrip("• ").strip()
        body = f"{job.get('title')}\n{sub}" + (f"\n{why[:240]}" if why else "")
        actions = []
        if job.get("url"):
            actions.append({"action": "view", "label": "Job posting", "url": job["url"]})
        if job.get("notion_url"):
            actions.append({"action": "view", "label": "Open in Notion", "url": job["notion_url"]})
        if app_url:
            actions.append({"action": "view", "label": "Job Radar", "url": app_url})
        msgs.append({
            "topic": topic,
            "title": f"New in {job.get('source_name')}"[:200],
            "message": body[:1000],
            "click": job.get("url") or job.get("notion_url") or app_url or "",
            "tags": ["briefcase"],
            "priority": 4 if (isinstance(fit, (int, float)) and fit >= 75) else 3,
            "actions": actions[:3],
        })
    rest = new_jobs[MAX_INDIVIDUAL:]
    if rest:
        lines = [f"• {j.get('title')} — {short_company(j.get('company'))}" for j in rest[:15]]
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
