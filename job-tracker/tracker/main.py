"""Fetch both job databases, find new postings, summarize them, notify, save.

Run:  python -m tracker.main            (from the job-tracker/ folder)
      python -m tracker.main --dry-run  (fetch + print, write nothing, send nothing)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .notify import notify
from .sources import fetch_source
from .summarize import summarize_jobs

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(os.environ.get("JOB_TRACKER_CONFIG", ROOT / "sources.json"))
DATA_PATH = Path(os.environ.get("JOB_TRACKER_DATA", ROOT / "app" / "data" / "jobs.json"))
CLOSED_RETENTION_DAYS = 30


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _parse(iso: str):
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def _word_match(words: list[str], text: str) -> bool:
    return any(re.search(rf"\b{re.escape(w.lower())}\b", text) for w in words)


def matches_filters(job: dict, cfg: dict, source_cfg: dict) -> bool:
    keywords = source_cfg.get("keywords", cfg.get("keywords")) or []
    exclude = source_cfg.get("exclude_keywords", cfg.get("exclude_keywords")) or []
    haystack = " ".join([job.get("title", ""), " ".join(t for t in job.get("tags", []) if t)]).lower()
    if exclude and _word_match(exclude, haystack):
        return False
    if keywords and not _word_match(keywords, haystack):
        return False
    max_age = source_cfg.get("max_age_days", cfg.get("max_age_days"))
    posted = _parse(job.get("posted", ""))
    if max_age and posted and posted < datetime.now(timezone.utc) - timedelta(days=max_age):
        return False
    return True


def is_match(job: dict, rules: dict) -> bool:
    """Design rule: a chosen Focus Area/Trade Type, a keyword in the title, or a high Fit Score."""
    areas = set(rules.get("areas") or [])
    words = rules.get("keywords") or []
    min_fit = rules.get("min_fit")
    if not areas and not words and min_fit is None:
        return True
    if areas & set(job.get("areas") or job.get("tags") or []):
        return True
    if words and _word_match(words, (job.get("title") or "").lower()):
        return True
    fit = job.get("fit")
    return isinstance(fit, (int, float)) and min_fit is not None and fit >= min_fit


def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def merge(existing: list[dict], fetched_by_source: dict[str, list[dict]], failed: set[str], ts: str):
    """Returns (all_jobs, new_jobs, seeded_sources)."""
    by_key = {j["key"]: j for j in existing}
    seen_sources = {j["source"] for j in existing}
    seeded = set()
    new_jobs = []
    current_keys = set()

    for source_id, jobs in fetched_by_source.items():
        first_time = source_id not in seen_sources
        if first_time:
            seeded.add(source_id)
        for job in jobs:
            key = job["key"]
            current_keys.add(key)
            old = by_key.get(key)
            if old:
                # refresh mutable fields, keep tracking metadata
                # keep first_seen; keep an old summary only if the source didn't supply one
                keep_keys = ("first_seen",) if job.get("summary") else ("first_seen", "summary", "summary_source")
                keep = {k: old[k] for k in keep_keys if k in old}
                old.update(job, **keep)
                old["last_seen"] = ts
                old["status"] = "open"
                old.pop("closed_at", None)
            else:
                job.update(first_seen=ts, last_seen=ts, status="open")
                by_key[key] = job
                if not first_time:
                    new_jobs.append(job)

    cutoff = datetime.now(timezone.utc) - timedelta(days=CLOSED_RETENTION_DAYS)
    for key, job in list(by_key.items()):
        if job["source"] in failed or job["source"] not in fetched_by_source:
            continue  # don't mark closed if we couldn't check
        if key not in current_keys and job.get("status") == "open":
            job["status"] = "closed"
            job["closed_at"] = ts
        closed_at = _parse(job.get("closed_at", ""))
        if job.get("status") == "closed" and closed_at and closed_at < cutoff:
            del by_key[key]

    all_jobs = sorted(by_key.values(), key=lambda j: (j.get("first_seen", ""), j.get("posted", "")), reverse=True)
    return all_jobs, new_jobs, seeded


def run(dry_run: bool = False) -> int:
    cfg = load_json(CONFIG_PATH, None)
    if not cfg or not cfg.get("sources"):
        print(f"No sources configured in {CONFIG_PATH}")
        return 1

    previous = load_json(DATA_PATH, {"jobs": []})
    ts = now_iso()
    fetched: dict[str, list[dict]] = {}
    failed: set[str] = set()
    source_status = []

    for src in cfg["sources"]:
        sid, name = src["id"], src.get("name", src["id"])
        print(f"Fetching {name} ({src['type']})…")
        try:
            raw = fetch_source(src)
        except Exception as e:
            print(f"  ! {name} failed: {e}")
            failed.add(sid)
            source_status.append({"id": sid, "name": name, "short": src.get("short", name), "ok": False,
                                  "error": str(e)[:300], "checked": ts, "labels": src.get("labels", {})})
            continue
        kept = []
        for job in raw:
            if not job.get("title"):
                continue
            job.update(source=sid, source_name=name, key=f"{sid}:{job['id']}")
            if matches_filters(job, cfg, src):
                kept.append(job)
        print(f"  {len(raw)} postings, {len(kept)} match your filters")
        fetched[sid] = kept
        source_status.append({"id": sid, "name": name, "short": src.get("short", name), "ok": True,
                              "count": len(kept), "total": len(raw), "checked": ts,
                              "notion_db": src.get("notion_db", ""), "labels": src.get("labels", {})})

    all_jobs, new_jobs, seeded = merge(previous.get("jobs", []), fetched, failed, ts)

    # summarize newest first so the AI budget goes to fresh postings
    summarize_jobs([j for j in all_jobs if j.get("status") == "open"])

    print(f"New since last run: {len(new_jobs)}" + (f" (first run for {', '.join(sorted(seeded))}: baseline saved, no alerts)" if seeded else ""))
    for j in new_jobs:
        print(f"  + [{j['source_name']}] {j['title']} — {j.get('company')}  {j.get('url')}")

    if dry_run:
        return 0

    new_keys = {j["key"] for j in new_jobs}
    rules = cfg.get("alerts", {})
    for j in all_jobs:
        j["is_new"] = j["key"] in new_keys
        j["match"] = is_match(j, rules)
    # keep last run's failed-source info so the app can still show those jobs
    if failed:
        prev_status = {s["id"]: s for s in previous.get("sources", [])}
        for st in source_status:
            if not st["ok"] and st["id"] in prev_status:
                st["count"] = prev_status[st["id"]].get("count")
    out = {
        "updated": ts,
        "new_count": len(new_jobs),
        "sources": source_status,
        "alerts": {k: v for k, v in rules.items() if not k.startswith("_")},
        "jobs": all_jobs,
    }
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    to_push = [j for j in new_jobs if j["match"]] if rules.get("only_matching") else new_jobs
    sent = notify(to_push)
    print(f"Saved {len(all_jobs)} jobs to {DATA_PATH}; sent {sent} notification(s)")
    # fail the run only if every source failed
    return 2 if failed and not fetched else 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    sys.exit(run(dry_run=ap.parse_args().dry_run))


if __name__ == "__main__":
    main()
