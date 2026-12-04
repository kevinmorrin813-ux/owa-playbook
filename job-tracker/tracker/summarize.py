"""Short job summaries.

If ANTHROPIC_API_KEY is set and the `anthropic` package is installed, new jobs get a
3-bullet summary from Claude. Otherwise a rule-based summary is built from the
posting text, so the app works with no API key at all.
"""

from __future__ import annotations

import os
import re

MODEL = os.environ.get("JOB_TRACKER_MODEL", "claude-opus-5-5")
MAX_AI_SUMMARIES_PER_RUN = int(os.environ.get("JOB_TRACKER_MAX_AI_SUMMARIES", "25"))

_SALARY_RE = re.compile(
    r"(\$\s?\d[\d,]*(?:\.\d+)?\s?[kK]?(?:\s?(?:-|–|to)\s?\$?\s?\d[\d,]*(?:\.\d+)?\s?[kK]?)?(?:\s?(?:/|per)\s?(?:yr|year|hour|hr))?)"
)
_YEARS_RE = re.compile(r"(\d+\+?\s*(?:-|–|to)?\s*\d*\+?\s*years?)(?: of)?[^.\n]{0,60}", re.I)
_SENT_RE = re.compile(r"(?<=[.!?])\s+")

_BOILERPLATE = re.compile(
    r"(equal opportunity|eeo|we are an|about us|about the company|benefits include|apply now|"
    r"click here|cookie|privacy|accommodation)", re.I)


def _work_mode(text: str, location: str) -> str:
    blob = f"{location} {text}".lower()
    if "hybrid" in blob:
        return "Hybrid"
    if "remote" in blob:
        return "Remote"
    if "on-site" in blob or "onsite" in blob or "in office" in blob:
        return "On-site"
    return ""


def rule_based_summary(job: dict) -> str:
    text = job.get("description", "") or ""
    facts = []
    mode = _work_mode(text, job.get("location", ""))
    if mode:
        facts.append(mode)
    # salary already shown on its own line when the feed provides it; only add one found in the text
    salary = "" if job.get("salary") else (m.group(1).strip() if (m := _SALARY_RE.search(text)) else "")
    if salary:
        facts.append(salary)
    if (m := _YEARS_RE.search(text)):
        facts.append(m.group(1).strip() + " exp.")

    sentences = []
    for chunk in text.split("\n"):
        for s in _SENT_RE.split(chunk):
            s = s.strip(" •-")
            if 40 <= len(s) <= 260 and not _BOILERPLATE.search(s):
                sentences.append(s)
            if len(sentences) == 2:
                break
        if len(sentences) == 2:
            break

    parts = []
    if facts:
        parts.append(" · ".join(facts))
    parts.extend(sentences)
    return "\n".join(parts) or "No description provided — open the posting for details."


def _ai_client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic
    except ImportError:
        return None
    return anthropic.Anthropic()


def ai_summary(client, job: dict) -> str | None:
    import anthropic

    prompt = (
        "Summarize this job posting for a busy job seeker reading on a phone. "
        "Reply with exactly 3 short bullet lines starting with '• ': "
        "(1) what the role does, (2) key requirements/seniority, "
        "(3) pay, location/remote and anything notable. No preamble. "
        "If a detail is not in the posting, say 'not listed' rather than guessing.\n\n"
        f"Title: {job.get('title')}\nCompany: {job.get('company')}\n"
        f"Location: {job.get('location')}\nSalary: {job.get('salary') or 'not listed'}\n\n"
        f"Posting:\n{(job.get('description') or '')[:12000]}"
    )
    try:
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=1024,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIStatusError as e:
        print(f"  ! Claude API error {e.status_code} for '{job.get('title')}': {e.message}")
        return None
    except anthropic.APIConnectionError:
        print(f"  ! Claude API unreachable for '{job.get('title')}'")
        return None
    if resp.stop_reason == "refusal":
        return None
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return text or None


def summarize_jobs(jobs: list[dict]) -> None:
    """Fill job['summary'] in place for jobs that don't have one yet."""
    client = _ai_client()
    ai_budget = MAX_AI_SUMMARIES_PER_RUN if client else 0
    for job in jobs:
        if job.get("summary"):
            continue
        summary = None
        if ai_budget > 0:
            ai_budget -= 1
            summary = ai_summary(client, job)
            if summary:
                job["summary_source"] = "ai"
        if not summary:
            summary = rule_based_summary(job)
            job["summary_source"] = "auto"
        job["summary"] = summary
