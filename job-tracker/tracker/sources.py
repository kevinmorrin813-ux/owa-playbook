"""Adapters that turn each job database's feed into one common job shape.

Every adapter returns a list of dicts with these keys:
    id, title, company, location, url, posted (ISO-8601 or ""), salary,
    description (plain text), tags (list of str)
The caller adds the source id/name.
"""

from __future__ import annotations

import html
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

USER_AGENT = "job-tracker/1.0 (+https://github.com)"
TIMEOUT = 30


# --------------------------------------------------------------------------- helpers

def http_get(url: str, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def get_json(url: str, headers: dict | None = None):
    return json.loads(http_get(url, headers).decode("utf-8"))


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\r\f\v]+")


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    text = html.unescape(text)  # some feeds double-escape their HTML
    text = re.sub(r"(?i)<\s*(br|/p|/li|/h\d|/div)\s*/?>", "\n", text)
    text = re.sub(r"(?i)<\s*li[^>]*>", "\n• ", text)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    lines = [_WS_RE.sub(" ", ln).strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def to_iso(value) -> str:
    """Best-effort conversion of the many date formats feeds use."""
    if value in (None, ""):
        return ""
    try:
        if isinstance(value, (int, float)):
            # epoch seconds or milliseconds
            if value > 10_000_000_000:
                value = value / 1000
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
        s = str(value).strip()
        if s.isdigit():
            return to_iso(int(s))
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return ""


def dig(obj, path: str, default=None):
    """dig({'a': {'b': 1}}, 'a.b') -> 1 ; supports list indexes: 'a.0.b'."""
    cur = obj
    for part in path.split("."):
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return default
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return default
        if cur is None:
            return default
    return cur


# --------------------------------------------------------------------------- adapters

def fetch_remotive(cfg: dict) -> list[dict]:
    params = {k: cfg[k] for k in ("category", "search", "limit") if cfg.get(k)}
    url = "https://remotive.com/api/remote-jobs"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return parse_remotive(get_json(url))


def parse_remotive(data: dict) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        out.append({
            "id": str(j.get("id")),
            "title": j.get("title", ""),
            "company": j.get("company_name", ""),
            "location": j.get("candidate_required_location") or "Remote",
            "url": j.get("url", ""),
            "posted": to_iso(j.get("publication_date")),
            "salary": j.get("salary") or "",
            "description": strip_html(j.get("description")),
            "tags": [t for t in (j.get("tags") or []) if isinstance(t, str)] + [j.get("job_type") or ""],
        })
    return out


def fetch_remoteok(cfg: dict) -> list[dict]:
    url = "https://remoteok.com/api"
    if cfg.get("tag"):
        url += "?" + urllib.parse.urlencode({"tag": cfg["tag"]})
    return parse_remoteok(get_json(url))


def parse_remoteok(data: list) -> list[dict]:
    out = []
    for j in data:
        if not isinstance(j, dict) or "id" not in j or "position" not in j:
            continue  # first element is a legal notice
        lo, hi = j.get("salary_min") or 0, j.get("salary_max") or 0
        salary = f"${lo:,}–${hi:,}" if lo and hi else (f"${lo or hi:,}+" if (lo or hi) else "")
        out.append({
            "id": str(j["id"]),
            "title": j.get("position", ""),
            "company": j.get("company", ""),
            "location": j.get("location") or "Remote",
            "url": j.get("apply_url") or j.get("url", ""),
            "posted": to_iso(j.get("date") or j.get("epoch")),
            "salary": salary,
            "description": strip_html(j.get("description")),
            "tags": j.get("tags") or [],
        })
    return out


def fetch_greenhouse(cfg: dict) -> list[dict]:
    board = cfg["board"]
    return parse_greenhouse(get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"))


def parse_greenhouse(data: dict) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        out.append({
            "id": str(j.get("id")),
            "title": j.get("title", ""),
            "company": dig(j, "company_name", "") or "",
            "location": dig(j, "location.name", "") or "",
            "url": j.get("absolute_url", ""),
            "posted": to_iso(j.get("first_published") or j.get("updated_at")),
            "salary": "",
            "description": strip_html(j.get("content")),
            "tags": [d.get("name", "") for d in j.get("departments", []) if isinstance(d, dict)],
        })
    return out


def fetch_lever(cfg: dict) -> list[dict]:
    return parse_lever(get_json(f"https://api.lever.co/v0/postings/{cfg['company']}?mode=json"), cfg.get("company", ""))


def parse_lever(data: list, company: str = "") -> list[dict]:
    out = []
    for j in data:
        cats = j.get("categories") or {}
        sal = j.get("salaryRange") or {}
        salary = ""
        if sal.get("min") and sal.get("max"):
            salary = f"{sal.get('currency', '')} {sal['min']:,}–{sal['max']:,}".strip()
        out.append({
            "id": str(j.get("id")),
            "title": j.get("text", ""),
            "company": company,
            "location": cats.get("location", ""),
            "url": j.get("hostedUrl", ""),
            "posted": to_iso(j.get("createdAt")),
            "salary": salary,
            "description": j.get("descriptionPlain") or strip_html(j.get("description")),
            "tags": [v for v in (cats.get("team"), cats.get("commitment")) if v],
        })
    return out


def fetch_ashby(cfg: dict) -> list[dict]:
    org = cfg["organization"]
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{org}?includeCompensation=true")
    return parse_ashby(data, cfg.get("company", org))


def parse_ashby(data: dict, company: str = "") -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        out.append({
            "id": str(j.get("id")),
            "title": j.get("title", ""),
            "company": company,
            "location": j.get("location", ""),
            "url": j.get("jobUrl", ""),
            "posted": to_iso(j.get("publishedAt")),
            "salary": dig(j, "compensation.compensationTierSummary", "") or "",
            "description": j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
            "tags": [v for v in (j.get("department"), j.get("employmentType")) if v],
        })
    return out


def fetch_usajobs(cfg: dict) -> list[dict]:
    """Needs USAJOBS_API_KEY and USAJOBS_EMAIL secrets (free: developer.usajobs.gov)."""
    key, email = os.environ.get("USAJOBS_API_KEY"), os.environ.get("USAJOBS_EMAIL")
    if not key or not email:
        raise RuntimeError("USAJOBS_API_KEY and USAJOBS_EMAIL must be set for the usajobs source")
    params = {k: v for k, v in {
        "Keyword": cfg.get("keyword"),
        "LocationName": cfg.get("location"),
        "ResultsPerPage": cfg.get("limit", 100),
        "DatePosted": cfg.get("date_posted_days", 30),
    }.items() if v}
    data = get_json("https://data.usajobs.gov/api/search?" + urllib.parse.urlencode(params),
                    {"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": key})
    return parse_usajobs(data)


def parse_usajobs(data: dict) -> list[dict]:
    out = []
    for item in dig(data, "SearchResult.SearchResultItems", []) or []:
        d = item.get("MatchedObjectDescriptor", {})
        pay = (d.get("PositionRemuneration") or [{}])[0]
        salary = ""
        if pay.get("MinimumRange"):
            salary = f"${float(pay['MinimumRange']):,.0f}–${float(pay.get('MaximumRange', 0)):,.0f} {pay.get('Description', '')}".strip()
        summary = dig(d, "UserArea.Details.JobSummary", "") or d.get("QualificationSummary", "")
        out.append({
            "id": str(d.get("PositionID") or item.get("MatchedObjectId")),
            "title": d.get("PositionTitle", ""),
            "company": d.get("OrganizationName", ""),
            "location": d.get("PositionLocationDisplay", ""),
            "url": d.get("PositionURI", ""),
            "posted": to_iso(d.get("PublicationStartDate")),
            "salary": salary,
            "description": strip_html(summary),
            "tags": [c.get("Name", "") for c in d.get("PositionSchedule", []) if isinstance(c, dict)],
        })
    return out


def fetch_rss(cfg: dict) -> list[dict]:
    return parse_rss(http_get(cfg["url"]), cfg.get("company", ""))


def parse_rss(raw: bytes, company: str = "") -> list[dict]:
    root = ET.fromstring(raw)
    atom = "{http://www.w3.org/2005/Atom}"
    out = []
    items = root.iter("item")
    entries = list(items) or list(root.iter(f"{atom}entry"))
    for it in entries:
        def t(*names):
            for n in names:
                el = it.find(n)
                if el is not None:
                    return (el.text or el.get("href") or "").strip()
            return ""
        link = t("link", f"{atom}link")
        out.append({
            "id": t("guid", f"{atom}id") or link,
            "title": t("title", f"{atom}title"),
            "company": company or t("author", "{http://purl.org/dc/elements/1.1/}creator"),
            "location": t("location", "{http://www.indeed.com/about/}location"),
            "url": link,
            "posted": to_iso(t("pubDate", f"{atom}published", f"{atom}updated")),
            "salary": "",
            "description": strip_html(t("description", f"{atom}summary", f"{atom}content")),
            "tags": [c.text for c in it.findall("category") if c.text],
        })
    return out


def fetch_json(cfg: dict) -> list[dict]:
    """Any JSON API. cfg: url, list_path (dot path to the array, '' for root),
    fields: {id,title,company,location,url,posted,salary,description} -> dot paths,
    optional url_template like 'https://site/jobs/{id}', optional headers."""
    return parse_json(get_json(cfg["url"], cfg.get("headers")), cfg)


def parse_json(data, cfg: dict) -> list[dict]:
    rows = dig(data, cfg["list_path"]) if cfg.get("list_path") else data
    fields = cfg.get("fields", {})
    out = []
    for r in rows or []:
        job = {k: dig(r, fields[k], "") if k in fields else "" for k in
               ("id", "title", "company", "location", "url", "posted", "salary", "description")}
        job["id"] = str(job["id"] or job["url"] or job["title"])
        if not job["url"] and cfg.get("url_template"):
            job["url"] = cfg["url_template"].format(**{k: v for k, v in job.items()})
        job["posted"] = to_iso(job["posted"])
        job["description"] = strip_html(str(job["description"]))
        job["company"] = job["company"] or cfg.get("company", "")
        job["tags"] = []
        out.append({k: (str(v) if k != "tags" else v) for k, v in job.items()})
    return out


# --------------------------------------------------------------------------- Notion

NOTION_API = "https://api.notion.com/v1"


def notion_prop(prop: dict | None):
    """Plain value of any Notion property (text, number, select, multi-select, status, url, date...)."""
    if not prop:
        return None
    t = prop.get("type")
    v = prop.get(t)
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in v or []).strip()
    if t in ("select", "status"):
        return (v or {}).get("name")
    if t == "multi_select":
        return [x.get("name") for x in v or [] if x.get("name")]
    if t == "date":
        return (v or {}).get("start")
    if t == "formula":
        return (v or {}).get((v or {}).get("type"))
    if t == "unique_id":
        return f"{(v or {}).get('prefix') or ''}{(v or {}).get('number')}"
    if t == "people":
        return [x.get("name", "") for x in v or []]
    if t == "relation":
        return [x.get("id") for x in v or []]
    return v  # number, url, checkbox, email, phone_number, created_time, ...


def _notion_post(path: str, body: dict, version: str) -> dict:
    token = os.environ.get("NOTION_TOKEN")
    if not token:
        raise RuntimeError("NOTION_TOKEN must be set for notion sources")
    req = urllib.request.Request(
        NOTION_API + path, data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Notion-Version": version,
                 "Content-Type": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _notion_query_all(cfg: dict) -> list[dict]:
    """Newest rows first. Uses the data-source endpoint, falling back to the older database endpoint."""
    body = {"page_size": 100, "sorts": [{"timestamp": "created_time", "direction": "descending"}]}
    max_pages = int(cfg.get("max_pages", 3))
    attempts = []
    if cfg.get("data_source_id"):
        attempts.append((f"/data_sources/{cfg['data_source_id']}/query", "2025-09-03"))
    if cfg.get("database_id"):
        attempts.append((f"/databases/{cfg['database_id']}/query", "2022-06-28"))
    last_err = None
    for path, version in attempts:
        rows, cursor = [], None
        try:
            for _ in range(max_pages):
                data = _notion_post(path, {**body, **({"start_cursor": cursor} if cursor else {})}, version)
                rows.extend(data.get("results", []))
                if not data.get("has_more"):
                    break
                cursor = data.get("next_cursor")
            return rows
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            last_err = RuntimeError(f"Notion {e.code} on {path}: {detail}")
    raise last_err or RuntimeError("notion source needs data_source_id or database_id")


NOTION_FIELDS = ("title", "company", "location", "salary", "url", "logged", "areas", "level",
                 "priority", "stage", "fit", "why", "concerns", "miles", "job_type", "app_status")


def fetch_notion(cfg: dict) -> list[dict]:
    return parse_notion(_notion_query_all(cfg), cfg)


def parse_notion(rows: list[dict], cfg: dict) -> list[dict]:
    fields = cfg.get("fields", {})
    skip = {k: set(v) for k, v in (cfg.get("skip_if") or {}).items()}
    out = []
    for row in rows:
        if row.get("archived") or row.get("in_trash"):
            continue
        props = row.get("properties", {})
        f = {k: notion_prop(props.get(fields[k])) if k in fields else None for k in NOTION_FIELDS}
        if any(f.get(k) in vals for k, vals in skip.items()):
            continue
        areas = f["areas"] if isinstance(f["areas"], list) else ([f["areas"]] if f["areas"] else [])
        why = f["why"] or ""
        concerns = f["concerns"] or ""
        fit = f["fit"]
        out.append({
            "id": row["id"].replace("-", ""),
            "title": f["title"] or "",
            "company": f["company"] or "",
            "location": f["location"] or "",
            "url": f["url"] or row.get("url", ""),
            "notion_url": row.get("url", ""),
            "posted": to_iso(row.get("created_time")),
            "logged": f["logged"] or "",
            "salary": f["salary"] or "",
            "description": "\n".join(x for x in (why, concerns) if x),
            "summary": why,
            "summary_source": "notion" if why else None,
            "tags": areas,
            "areas": areas,
            "level": f["level"] or "",
            "priority": f["priority"] or "",
            "stage": f["stage"] or "",
            "app_status": f["app_status"] or "",
            "fit": round(fit) if isinstance(fit, (int, float)) else None,
            "miles": f["miles"],
            "job_type": f["job_type"] or "",
            "concerns": concerns,
        })
    return out


ADAPTERS = {
    "remotive": fetch_remotive,
    "remoteok": fetch_remoteok,
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "usajobs": fetch_usajobs,
    "rss": fetch_rss,
    "json": fetch_json,
    "notion": fetch_notion,
}


def fetch_source(cfg: dict) -> list[dict]:
    try:
        adapter = ADAPTERS[cfg["type"]]
    except KeyError:
        raise ValueError(f"Unknown source type '{cfg.get('type')}'. Use one of: {', '.join(ADAPTERS)}")
    return adapter(cfg)
