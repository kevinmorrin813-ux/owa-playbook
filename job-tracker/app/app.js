"use strict";

const DATA_URL = "data/jobs.json";
const STORE_KEY = "jobradar.v1";
const REFRESH_MS = 15 * 60 * 1000;

const store = loadStore();
let data = { jobs: [], sources: [] };
let view = "new";
let sourceFilter = "all";
let query = "";

function loadStore() {
  try {
    const s = JSON.parse(localStorage.getItem(STORE_KEY)) || {};
    return { seen: s.seen || {}, saved: s.saved || {}, applied: s.applied || {}, hidden: s.hidden || {}, initialized: !!s.initialized };
  } catch { return { seen: {}, saved: {}, applied: {}, hidden: {}, initialized: false }; }
}
function persist() { localStorage.setItem(STORE_KEY, JSON.stringify(store)); }

const $ = (sel) => document.querySelector(sel);

function timeAgo(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (isNaN(s)) return "";
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

function isUnseen(j) { return j.status === "open" && !store.seen[j.key]; }

async function load(manual = false) {
  const btn = $("#refresh");
  btn.classList.add("spin");
  try {
    const res = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    const fresh = await res.json();
    const before = new Set(data.jobs.filter(isUnseen).map((j) => j.key));
    data = fresh;
    firstRunSeed();
    const unseenNow = data.jobs.filter(isUnseen);
    const brandNew = unseenNow.filter((j) => !before.has(j.key));
    if (!manual && brandNew.length && document.visibilityState !== "visible") {
      localNotify(brandNew);
    }
  } catch (e) {
    $("#updated").textContent = navigator.onLine ? "Couldn't load jobs — showing saved copy." : "Offline — showing saved copy.";
  } finally {
    btn.classList.remove("spin");
    render();
  }
}

// First time this phone opens the app: treat everything older than 3 days as already seen,
// so the "New" tab isn't flooded with the whole backlog.
function firstRunSeed() {
  if (store.initialized) return;
  const cutoff = Date.now() - 3 * 86400 * 1000;
  for (const j of data.jobs) {
    if (!j.is_new && new Date(j.first_seen).getTime() < cutoff) store.seen[j.key] = 1;
  }
  store.initialized = true;
  persist();
}

function filtered() {
  const q = query.trim().toLowerCase();
  return data.jobs.filter((j) => {
    if (sourceFilter !== "all" && j.source !== sourceFilter) return false;
    if (view === "saved" && !store.saved[j.key]) return false;
    if (view === "applied" && !store.applied[j.key]) return false;
    if (view === "new" && !isUnseen(j)) return false;
    if ((view === "new" || view === "all") && store.hidden[j.key]) return false;
    if (view === "all" && j.status !== "open") return false;
    if (q && !`${j.title} ${j.company} ${j.location} ${j.summary || ""}`.toLowerCase().includes(q)) return false;
    return true;
  });
}

function render() {
  const updated = data.updated ? `Updated ${timeAgo(data.updated)} · ${new Date(data.updated).toLocaleString()}` : "No data yet — the tracker hasn't run.";
  $("#updated").textContent = updated;

  const open = data.jobs.filter((j) => j.status === "open" && !store.hidden[j.key]);
  setCount("#count-new", open.filter(isUnseen).length);
  setCount("#count-all", open.length);
  setCount("#count-saved", data.jobs.filter((j) => store.saved[j.key]).length);
  setCount("#count-applied", data.jobs.filter((j) => store.applied[j.key]).length);
  if ("setAppBadge" in navigator) {
    const n = open.filter(isUnseen).length;
    (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => {});
  }

  renderChips();
  renderStatus();

  const list = $("#list");
  list.replaceChildren();
  const jobs = filtered();
  if (!jobs.length) {
    const msg = { new: "You're all caught up. New postings will show up here.", saved: "Tap ☆ Save on a job to keep it here.",
                  applied: "Mark jobs as Applied to track them here.", all: "No jobs match." }[view];
    list.innerHTML = `<p class="empty">${msg}</p>`;
    return;
  }
  const tpl = $("#card-tpl");
  for (const j of jobs) list.appendChild(card(tpl, j));
}

function setCount(sel, n) { $(sel).textContent = n ? String(n) : ""; }

function card(tpl, j) {
  const el = tpl.content.firstElementChild.cloneNode(true);
  el.classList.toggle("unseen", isUnseen(j));
  el.classList.toggle("closed", j.status !== "open");
  el.querySelector(".source").textContent = j.source_name;
  el.querySelector(".age").textContent = j.posted ? `posted ${timeAgo(j.posted)}` : `found ${timeAgo(j.first_seen)}`;
  el.querySelector(".job-title").textContent = j.title;
  el.querySelector(".company").textContent = j.company || "—";
  el.querySelector(".location").textContent = j.location || "—";
  el.querySelector(".salary").textContent = j.salary || "";
  const sum = el.querySelector(".summary");
  sum.textContent = j.summary || "";
  sum.classList.add("collapsed");
  sum.addEventListener("click", () => sum.classList.toggle("collapsed"));

  const open = el.querySelector(".open");
  if (j.url) open.href = j.url; else open.remove();
  open?.addEventListener("click", () => { store.seen[j.key] = 1; persist(); setTimeout(render, 300); });

  const save = el.querySelector(".save");
  const syncSave = () => { save.textContent = store.saved[j.key] ? "★ Saved" : "☆ Save"; save.classList.toggle("on", !!store.saved[j.key]); };
  syncSave();
  save.addEventListener("click", () => { toggle("saved", j.key); store.seen[j.key] = 1; persist(); render(); });

  const applied = el.querySelector(".applied");
  applied.classList.toggle("on", !!store.applied[j.key]);
  applied.textContent = store.applied[j.key] ? "✓ Applied" : "Applied";
  applied.addEventListener("click", () => { toggle("applied", j.key); store.seen[j.key] = 1; persist(); render(); });

  el.querySelector(".hide").addEventListener("click", () => { store.hidden[j.key] = 1; store.seen[j.key] = 1; persist(); render(); });
  return el;
}

function toggle(bucket, key) {
  if (store[bucket][key]) delete store[bucket][key]; else store[bucket][key] = new Date().toISOString();
}

function renderChips() {
  const wrap = $("#source-chips");
  const opts = [{ id: "all", name: "Both databases" }, ...(data.sources || [])];
  wrap.replaceChildren(...opts.map((s) => {
    const b = document.createElement("button");
    b.className = "chip" + (sourceFilter === s.id ? " active" : "");
    b.textContent = s.name;
    b.onclick = () => { sourceFilter = s.id; render(); };
    return b;
  }));
}

function renderStatus() {
  const wrap = $("#source-status");
  wrap.replaceChildren(...(data.sources || []).map((s) => {
    const row = document.createElement("div");
    row.className = "status-row";
    const left = document.createElement("span");
    left.textContent = s.name;
    const right = document.createElement("span");
    if (s.ok) right.textContent = `${s.count} matching · checked ${timeAgo(s.checked)}`;
    else { right.textContent = "last check failed"; right.className = "bad"; right.title = s.error || ""; }
    row.append(left, right);
    return row;
  }));
}

async function localNotify(jobs) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  const reg = await navigator.serviceWorker?.getRegistration();
  const title = jobs.length === 1 ? `New job: ${jobs[0].title}` : `${jobs.length} new jobs`;
  const body = jobs.slice(0, 4).map((j) => `${j.title} — ${j.company}`).join("\n");
  const opts = { body, icon: "icons/icon-192.png", tag: "jobradar", data: { url: jobs.length === 1 ? jobs[0].url : "./" } };
  if (reg) reg.showNotification(title, opts); else new Notification(title, opts);
}

function setupNotifyButton() {
  const b = $("#enable-notify");
  if (!("Notification" in window) || Notification.permission !== "default") return;
  b.hidden = false;
  b.onclick = async () => { await Notification.requestPermission(); b.hidden = true; };
}

// ---- wire up
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
  t.classList.add("active");
  view = t.dataset.view;
  render();
}));
$("#search").addEventListener("input", (e) => { query = e.target.value; render(); });
$("#refresh").addEventListener("click", () => load(true));
$("#mark-all-seen").addEventListener("click", () => {
  data.jobs.forEach((j) => { store.seen[j.key] = 1; });
  persist(); render();
});
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") load(true); });
setInterval(() => load(false), REFRESH_MS);

if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
setupNotifyButton();
load(true);
