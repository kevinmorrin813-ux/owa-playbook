"use strict";

const DATA_URL = "data/jobs.json";
const STORE_KEY = "jobradar.v2";
const REFRESH_MS = 10 * 60 * 1000;
const DEFAULT_AREAS = ["Sales", "Marketing", "Business Development", "Operations", "Guest Services", "Facilities", "Commercial", "Residential"];
const FIELD_MAP = [
  ["Title", "Position Title"], ["Company", "Company"], ["Score", "Fit Score"], ["New when", "Row added to Notion"],
  ["Role", "Focus Area / Trade Type"], ["Pay", "Published Salary / Published Pay"],
  ["Why it fits", "Key Resonance Factors / Fit Assessment"], ["Link", "Job Posting URL"],
];

// ---------------------------------------------------------------- state
const store = load();
let data = { jobs: [], sources: [], alerts: {} };
let tab = "new";
let dbFilter = null;
let selKey = null;
let step = 1;
let bannerTimer = null;

function load() {
  const empty = { read: {}, saved: {}, prefs: null, onboarded: false, seeded: false };
  try { return { ...empty, ...JSON.parse(localStorage.getItem(STORE_KEY)) }; } catch { return empty; }
}
function persist() { localStorage.setItem(STORE_KEY, JSON.stringify(store)); }
function prefs() {
  if (!store.prefs) {
    const a = data.alerts || {};
    store.prefs = { dbs: {}, keywords: a.keywords || ["Director", "Electrician", "Partnerships"],
                    areas: a.areas || ["Sales", "Business Development", "Facilities"], minFit: a.min_fit ?? 75 };
  }
  return store.prefs;
}

// ---------------------------------------------------------------- helpers
const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const shortCo = (s) => (s || "").replace(/\s*\(.*\)\s*$/, "");
const place = (s) => (s || "").split(/ — |;/)[0].replace(/\s*\(.*?\)/g, "").trim();
const prio = (p) => (p ? p.split(" — ")[0] + " priority" : "");
function payShort(p) {
  if (!p) return "Pay not published";
  const m = p.replace(/\\/g, "").match(/\$[\d,.]+/g) || [];
  if (!m.length) return p;
  if (/hour|\/hr/i.test(p)) return m.join("–") + "/hr";
  return m.map((n) => "$" + Math.round(parseFloat(n.replace(/[$,]/g, "")) / 1000) + "k").join("–") + "/yr";
}
function ago(iso) {
  const t = new Date(iso).getTime();
  if (!iso || isNaN(t)) return "";
  const m = Math.max(0, (Date.now() - t) / 60000);
  return m < 1 ? "now" : m < 60 ? Math.floor(m) + "m" : m < 1440 ? Math.floor(m / 60) + "h" : Math.floor(m / 1440) + "d";
}
const source = (id) => (data.sources || []).find((s) => s.id === id) || { id, name: id, short: id, labels: {} };
const label = (j, k, fallback) => source(j.source).labels?.[k] || fallback;
const isUnread = (j) => !store.read[j.key];
const isSaved = (j) => !!store.saved[j.key];
function isMatch(j) {
  const p = prefs();
  const title = (j.title || "").toLowerCase();
  if ((j.areas || []).some((a) => p.areas.includes(a))) return true;
  if (p.keywords.some((w) => title.includes(w.toLowerCase()))) return true;
  return j.fit != null && j.fit >= p.minFit;
}
const dbOn = (id) => store.prefs?.dbs?.[id] !== false;
const live = () => data.jobs.filter((j) => j.status === "open" && dbOn(j.source));

// ---------------------------------------------------------------- data
async function refresh(manual) {
  const sync = $("#sync");
  sync.classList.add("spin");
  try {
    const res = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    const fresh = await res.json();
    const known = new Set(data.jobs.map((j) => j.key));
    const hadData = data.jobs.length > 0;
    data = fresh;
    seedReadState();
    const arrived = data.jobs.filter((j) => j.status === "open" && !known.has(j.key) && isUnread(j));
    if (hadData && arrived.length) announce(arrived);
  } catch {
    sync.textContent = navigator.onLine ? "Sync failed" : "Offline";
  } finally {
    sync.classList.remove("spin");
    render();
    if (!store.onboarded && data.sources.length) openSettings(1);
  }
}

// First time on this phone: rows older than 2 days count as already read.
function seedReadState() {
  if (store.seeded || !data.jobs.length) return;
  const cutoff = Date.now() - 2 * 86400000;
  for (const j of data.jobs) if (new Date(j.first_seen || j.posted).getTime() < cutoff && !j.is_new) store.read[j.key] = 1;
  store.seeded = true;
  persist();
}

function announce(jobs) {
  jobs.forEach((j) => (j._fresh = true));
  const top = [...jobs].sort((a, b) => (b.fit ?? 0) - (a.fit ?? 0))[0];
  const b = $("#banner");
  b.querySelector(".banner-head").textContent = jobs.length > 1 ? `${jobs.length} new rows` : `New in ${top.source_name}`;
  b.querySelector(".banner-title").textContent = top.title;
  b.querySelector(".banner-sub").textContent = `${shortCo(top.company)} · Fit ${top.fit ?? "—"}`;
  b.onclick = () => { b.classList.remove("show"); openDetail(top.key); };
  b.classList.add("show");
  clearTimeout(bannerTimer);
  bannerTimer = setTimeout(() => b.classList.remove("show"), 4200);
  setTimeout(() => { jobs.forEach((j) => delete j._fresh); renderGrid(); }, 2600);
  if (document.visibilityState !== "visible" && "Notification" in window && Notification.permission === "granted") {
    navigator.serviceWorker?.getRegistration().then((reg) => {
      const opts = { body: `${top.title}\n${shortCo(top.company)} · Fit ${top.fit ?? "—"}`, icon: "icons/icon-192.png", tag: "jobradar", data: { url: top.url || "./" } };
      reg ? reg.showNotification(jobs.length > 1 ? `${jobs.length} new jobs` : `New in ${top.source_name}`, opts) : null;
    });
  }
}

// ---------------------------------------------------------------- render: feed
function render() {
  const jobs = live();
  const unread = jobs.filter(isUnread);
  const saved = data.jobs.filter((j) => isSaved(j) && dbOn(j.source));
  $("#count-new").textContent = `${unread.length} unread`;
  $("#count-saved").textContent = String(saved.length);
  $("#tab-title").textContent = tab === "saved" ? "Saved" : "New jobs";
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tab));
  $("#sync").textContent = data.updated ? (ago(data.updated) === "now" ? "Synced just now" : `Synced ${ago(data.updated)} ago`) : "Not synced yet";
  if ("setAppBadge" in navigator) (unread.length ? navigator.setAppBadge(unread.length) : navigator.clearAppBadge()).catch(() => {});

  // database cells
  const cells = $("#db-cells");
  cells.replaceChildren(...(data.sources || []).filter((s) => dbOn(s.id)).map((s) => {
    const n = unread.filter((j) => j.source === s.id);
    const sv = saved.filter((j) => j.source === s.id);
    const c = el("button", "db-cell" + (dbFilter === s.id ? " on" : "") + (s.ok ? "" : " failed"));
    c.append(el("span", "eyebrow", s.short || s.name),
             el("span", "big", String(tab === "saved" ? sv.length : n.length)),
             el("span", "cap", !s.ok ? "last sync failed" : tab === "saved" ? "saved" : `new · ${n.filter(isMatch).length} match`));
    c.onclick = () => { dbFilter = dbFilter === s.id ? null : s.id; render(); };
    return c;
  }));
  cells.style.gridTemplateColumns = `repeat(${Math.max(1, cells.children.length)}, minmax(0, 1fr))`;
  renderGrid();
}

function visibleJobs() {
  let list = tab === "saved" ? data.jobs.filter((j) => isSaved(j) && dbOn(j.source)) : live();
  if (dbFilter) list = list.filter((j) => j.source === dbFilter);
  // unread first, matches first within, then newest
  return list.sort((a, b) =>
    (isUnread(b) - isUnread(a)) || (isMatch(b) - isMatch(a)) || String(b.posted || b.first_seen).localeCompare(String(a.posted || a.first_seen)));
}

function renderGrid() {
  const grid = $("#grid");
  const list = visibleJobs();
  if (!list.length) {
    const e = el("div", "empty");
    e.append(el("b", null, tab === "saved" ? "Nothing saved here" : data.updated ? "No rows yet" : "Waiting for the first sync"),
             el("span", null, tab === "saved" ? "Tap the bookmark on any job to keep it here." : "New rows appear here when they're added in Notion."));
    grid.replaceChildren(e);
    return;
  }
  const tpl = $("#card-tpl");
  grid.replaceChildren(...list.map((j) => card(tpl, j)));
}

function card(tpl, j) {
  const c = tpl.content.firstElementChild.cloneNode(true);
  c.classList.toggle("unread", isUnread(j));
  c.classList.toggle("fresh", !!j._fresh);
  c.querySelector(".kicker-text").textContent = (j.areas || []).join(" · ");
  c.querySelector(".c-title").textContent = j.title;
  c.querySelector(".c-company").textContent = shortCo(j.company);
  c.querySelector(".c-place").textContent = place(j.location) + (j.miles != null ? ` · ${j.miles} mi` : "");
  const pay = c.querySelector(".c-pay");
  pay.textContent = payShort(j.salary);
  pay.classList.toggle("none", !j.salary);
  c.querySelector(".c-meta").textContent = [prio(j.priority), j.level, j.stage].filter(Boolean).join(" · ");
  const fit = c.querySelector(".c-fit");
  fit.textContent = j.fit ?? "—";
  fit.classList.toggle("nofit", j.fit == null);
  fit.classList.toggle("hot", (j.fit ?? 0) >= 75);
  c.querySelector(".c-time").textContent = ago(j.posted || j.first_seen);
  const bar = c.querySelector(".fitbar");
  bar.querySelector("i").style.width = (j.fit ?? 0) + "%";
  bar.classList.toggle("hot", (j.fit ?? 0) >= 75);
  const save = c.querySelector(".c-save");
  save.classList.toggle("on", isSaved(j));
  save.onclick = (e) => { e.stopPropagation(); toggleSave(j); };
  c.onclick = () => openDetail(j.key);
  c.onkeydown = (e) => { if (e.key === "Enter") openDetail(j.key); };
  return c;
}

function toggleSave(j) {
  if (store.saved[j.key]) delete store.saved[j.key]; else store.saved[j.key] = new Date().toISOString();
  persist();
  render();
  if (selKey === j.key) fillDetail();
}

// ---------------------------------------------------------------- detail
function openDetail(key) {
  selKey = key;
  store.read[key] = 1;
  persist();
  fillDetail();
  $("#detail").classList.add("open");
  $("#detail").setAttribute("aria-hidden", "false");
  history.pushState({ v: "detail" }, "");
  render();
}
function closeDetail(fromPop) {
  $("#detail").classList.remove("open");
  $("#detail").setAttribute("aria-hidden", "true");
  if (!fromPop && history.state?.v === "detail") history.back();
}

function fillDetail() {
  const j = data.jobs.find((x) => x.key === selKey);
  if (!j) return;
  $("#back-label").textContent = tab === "saved" ? "Saved" : "New jobs";
  $("#d-db").textContent = j.source_name;
  $("#d-kicker").textContent = (j.areas || []).join(" · ");
  $("#d-title").textContent = j.title;
  $("#d-company").textContent = j.company;
  const fit = $("#d-fit");
  fit.textContent = j.fit ?? "—";
  fit.classList.toggle("hot", (j.fit ?? 0) >= 75);
  $("#d-priority").textContent = j.priority || "—";
  $("#d-stage").textContent = [j.stage && `Stage · ${j.stage}`, j.app_status && j.app_status !== "Not Applied" && j.app_status].filter(Boolean).join(" · ");
  const rows = [
    ["Company", j.company],
    [label(j, "areas", "Focus Area"), (j.areas || []).join(", ")],
    ["Level", j.level], ["Job Type", j.job_type],
    [label(j, "location", "Location"), j.location],
    ["Miles from Fairless Hills", j.miles != null ? `${j.miles} mi` : ""],
    [label(j, "salary", "Published Salary"), j.salary ? j.salary.replace(/\\/g, "") : "Not published"],
    ["Date Logged", j.logged || (j.posted || "").slice(0, 10)],
  ].filter(([, v]) => v);
  $("#d-props").replaceChildren(...rows.flatMap(([k, v]) => [el("dt", null, k), el("dd", null, v)]));
  $("#d-why-label").textContent = label(j, "why", "Why it fits");
  $("#d-why").textContent = j.summary || "—";
  $("#d-concerns-wrap").hidden = !j.concerns;
  $("#d-concerns-label").textContent = label(j, "concerns", "Concerns");
  $("#d-concerns").textContent = j.concerns || "";
  const url = $("#d-url");
  url.hidden = !j.url;
  if (j.url) url.href = j.url;
  const notion = $("#d-notion");
  if (j.notion_url) { notion.href = j.notion_url; notion.removeAttribute("aria-disabled"); }
  else { notion.removeAttribute("href"); notion.setAttribute("aria-disabled", "true"); }
  const save = $("#d-save");
  save.classList.toggle("on", isSaved(j));
  save.querySelector("span").textContent = isSaved(j) ? "Saved" : "Save";
  save.onclick = () => toggleSave(j);
  $("#detail .detail-body").scrollTop = 0;
}

// ---------------------------------------------------------------- settings / onboarding
function openSettings(n) {
  step = n || 1;
  renderSettings();
  $("#settings").classList.add("open");
  $("#settings").setAttribute("aria-hidden", "false");
}
function closeSettings() {
  store.onboarded = true;
  persist();
  $("#settings").classList.remove("open");
  $("#settings").setAttribute("aria-hidden", "true");
  render();
}

function renderSettings() {
  const p = prefs();
  $("#step-label").textContent = `Step ${step} / 3`;
  document.querySelectorAll("#progress i").forEach((i, n) => i.classList.toggle("on", n < step));
  document.querySelectorAll(".step").forEach((s) => s.classList.toggle("on", +s.dataset.step === step));
  $("#step-back").style.visibility = step > 1 ? "visible" : "hidden";
  $("#step-next span").textContent = step < 3 ? "Continue" : store.onboarded ? "Done" : "Start";

  // step 1: databases
  $("#db-toggles").replaceChildren(...(data.sources || []).map((s) => {
    const b = el("button", "db-toggle" + (dbOn(s.id) ? " on" : ""));
    const txt = el("div");
    txt.append(el("b", null, s.notion_db || s.name), el("span", null, `${s.count ?? 0} open rows · shown as “${s.short || s.name}”`));
    b.append(el("i", "box"), txt);
    b.onclick = () => { p.dbs[s.id] = !dbOn(s.id); persist(); renderSettings(); };
    return b;
  }));
  $("#field-map").replaceChildren(...FIELD_MAP.flatMap(([a, b]) => [el("dt", null, a), el("dd", null, b)]));

  // step 2: match rules
  $("#kw-list").replaceChildren(...p.keywords.map((w) => {
    const k = el("button", "kw");
    k.append(el("span", null, w), el("span", null, "✕"));
    k.onclick = () => { p.keywords = p.keywords.filter((x) => x !== w); persist(); renderSettings(); };
    return k;
  }));
  const seen = new Set(DEFAULT_AREAS);
  data.jobs.forEach((j) => (j.areas || []).forEach((a) => seen.add(a)));
  $("#area-grid").replaceChildren(...[...seen].map((a) => {
    const b = el("button", "area" + (p.areas.includes(a) ? " on" : ""), a);
    b.onclick = () => { p.areas = p.areas.includes(a) ? p.areas.filter((x) => x !== a) : [...p.areas, a]; persist(); renderSettings(); };
    return b;
  }));
  const l = live();
  $("#match-preview").textContent = `${l.filter(isMatch).length} of the ${l.length} open rows match.`;

  // step 3: alerts + sync status
  const nb = $("#enable-notify");
  nb.hidden = !("Notification" in window) || Notification.permission === "granted";
  $("#source-status").replaceChildren(...(data.sources || []).map((s) => {
    const r = el("div", "status-row");
    const right = el("span", s.ok ? null : "bad", s.ok ? `${s.count} rows · ${ago(s.checked)} ago` : "failed");
    if (!s.ok) right.title = s.error || "";
    r.append(el("span", null, s.name), right);
    return r;
  }));
}

// ---------------------------------------------------------------- wire up
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => { tab = t.dataset.tab; render(); $("#grid").scrollTop = 0; }));
$("#sync").addEventListener("click", () => refresh(true));
$("#open-settings").addEventListener("click", () => openSettings(1));
$("#close-detail").addEventListener("click", () => closeDetail(false));
$("#close-settings").addEventListener("click", closeSettings);
$("#step-back").addEventListener("click", () => { step = Math.max(1, step - 1); renderSettings(); });
$("#step-next").addEventListener("click", () => { if (step < 3) { step++; renderSettings(); } else closeSettings(); });
$("#kw-input").addEventListener("keydown", (e) => {
  const v = e.target.value.trim();
  if (e.key === "Enter" && v) { const p = prefs(); if (!p.keywords.includes(v)) p.keywords.push(v); e.target.value = ""; persist(); renderSettings(); }
});
$("#enable-notify").addEventListener("click", async () => { await Notification.requestPermission(); renderSettings(); });
window.addEventListener("popstate", () => { if ($("#detail").classList.contains("open")) closeDetail(true); });
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refresh(false); });
setInterval(() => refresh(false), REFRESH_MS);
setInterval(() => { if (document.visibilityState === "visible") render(); }, 60000);

if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
refresh(true);
