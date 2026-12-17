// Everything is client-side: jobs.json is built hourly by the GitHub Action, and live feeds
// (the Instagram poller) are fetched straight from the data branch every few minutes.

const PAGE = 100;
const LIVE_POLL_MS = 3 * 60 * 1000;
const DAY = 86400;

const store = {
  get(key, fallback) {
    try {
      const v = localStorage.getItem("radar." + key);
      return v === null ? fallback : JSON.parse(v);
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem("radar." + key, JSON.stringify(value));
    } catch {}
  },
};

const marks = {
  starred: new Set(store.get("starred", [])),
  applied: new Set(store.get("applied", [])),
  hidden: new Set(store.get("hidden", [])),
};
const filters = Object.assign(
  {
    type: "internship", view: "open", categories: [], term: "", degree: "", age: "0",
    hideCitizen: false, hideNoSponsor: false, remote: false,
  },
  store.get("filters", {}),
);
delete filters.category;
delete filters.sponsor;
const sourcesOff = new Set(store.get("sourcesOff", []));

// The apply runner opens the dashboard with #applied=<id,id,...> to sync what's in its tracker.
// It's a hash, so the list never leaves the browser; it's merged into the local marks and cleared.
{
  const m = location.hash.match(/applied=([\w,-]+)/);
  if (m) {
    for (const id of m[1].split(",")) if (id) marks.applied.add(id);
    store.set("applied", [...marks.applied]);
    history.replaceState(null, "", location.pathname + location.search);
  }
}

// "New" means first seen after the previous visit; the first visit ever treats the last day as new.
const now = Math.floor(Date.now() / 1000);
const lastVisit = store.get("lastVisit", now - DAY);
store.set("lastVisit", now);

let data = { sources: [], jobs: [], feed_ids: {} };
let jobs = [];
let liveJobs = [];
let filtered = [];
let shown = 0;

const $ = (id) => document.getElementById(id);

async function load() {
  const res = await fetch("data/jobs.json", { cache: "no-cache" });
  data = await res.json();
  rebuild();
  initControls();
  render();
  pollLive();
  setInterval(pollLive, LIVE_POLL_MS);
}

function prepare(job) {
  job.posted = job.date_posted || job.first_seen;
  job.hay = [job.company, job.title, job.locations.join(" "), job.category].join(" ").toLowerCase();
  job.srcIds = [...new Set(job.sources.map((s) => s[0]))];
  return job;
}

function rebuild() {
  const byId = new Map(data.jobs.map((j) => [j.id, j]));
  for (const j of data.jobs) j.sources = j.sources.filter((s) => !s.live);
  const extra = [];
  for (const item of liveJobs) {
    const match = item.match_id && byId.get(item.match_id);
    if (match) {
      if (!match.sources.some((s) => s[0] === item.source)) {
        const s = [item.source, item.url];
        s.live = true;
        match.sources.push(s);
      }
    } else {
      extra.push({
        id: "live-" + item.source + "-" + item.source_id,
        company: item.company,
        title: item.title,
        url: item.url,
        locations: item.locations || [],
        terms: item.terms || [],
        category: item.category || "Other",
        sponsorship: item.sponsorship || "unknown",
        degrees: item.degrees || [],
        domain: item.domain || "",
        type: item.type || "unknown",
        date_posted: item.date_posted || 0,
        first_seen: item.date_posted || now,
        sources: [[item.source, item.url]],
      });
    }
  }
  jobs = [...extra, ...data.jobs].map(prepare);
  jobs.sort((a, b) => b.posted - a.posted);
}

async function pollLive() {
  const feeds = data.sources.filter((s) => s.feed_url);
  const fresh = [];
  for (const feed of feeds) {
    try {
      const res = await fetch(feed.feed_url + "?t=" + Math.floor(Date.now() / 60000), { cache: "no-cache" });
      if (!res.ok) continue;
      const body = await res.json();
      const built = new Set(data.feed_ids?.[feed.id] || []);
      for (const item of body.jobs || []) {
        if (!built.has(item.source_id)) fresh.push({ ...item, source: feed.id });
      }
    } catch {}
  }
  const changed = JSON.stringify(fresh.map((f) => f.source_id)) !== JSON.stringify(liveJobs.map((f) => f.source_id));
  if (changed) {
    liveJobs = fresh;
    rebuild();
    render();
  }
}

function initControls() {
  const terms = new Map();
  for (const j of jobs) for (const t of j.terms) terms.set(t, (terms.get(t) || 0) + 1);
  fillSelect($("term"), [...terms].sort((a, b) => b[1] - a[1]));

  for (const id of ["term", "degree", "age"]) {
    $(id).value = filters[id];
    $(id).onchange = () => setFilter(id, $(id).value);
  }
  for (const id of ["hideCitizen", "hideNoSponsor", "remote"]) {
    $(id).checked = filters[id];
    $(id).onchange = () => setFilter(id, $(id).checked);
  }
  for (const id of ["type", "view"]) {
    const seg = $(id);
    for (const b of seg.querySelectorAll("button")) {
      b.classList.toggle("on", b.dataset.v === filters[id]);
      b.onclick = () => {
        for (const o of seg.querySelectorAll("button")) o.classList.toggle("on", o === b);
        setFilter(id, b.dataset.v);
      };
    }
  }
  let t;
  $("q").oninput = () => {
    clearTimeout(t);
    t = setTimeout(render, 120);
  };

  new IntersectionObserver((entries) => {
    if (entries[0].isIntersecting) renderMore();
  }, { rootMargin: "600px" }).observe($("more"));

  $("theme").onclick = () => {
    const dark = matchMedia("(prefers-color-scheme: dark)").matches;
    const cur = document.documentElement.dataset.theme || (dark ? "dark" : "light");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    store.set("theme", next);
  };
}

function fillSelect(sel, entries) {
  for (const [value, n] of entries) {
    const o = document.createElement("option");
    o.value = value;
    o.textContent = `${value} (${n})`;
    sel.append(o);
  }
}

function setFilter(key, value) {
  filters[key] = value;
  store.set("filters", filters);
  render();
}

function renderCategories() {
  const counts = new Map();
  for (const j of jobs) counts.set(j.category, (counts.get(j.category) || 0) + 1);
  const box = $("categories");
  box.replaceChildren();
  const picked = new Set(filters.categories);
  const all = document.createElement("button");
  all.className = "chip" + (picked.size ? "" : " on");
  all.textContent = "All roles";
  all.onclick = () => setFilter("categories", []);
  box.append(all);
  for (const [cat, n] of [...counts].sort((a, b) => b[1] - a[1])) {
    const chip = document.createElement("button");
    chip.className = "chip" + (picked.has(cat) ? " on" : "");
    const c = document.createElement("span");
    c.className = "n";
    c.textContent = n;
    chip.append(cat + " ", c);
    chip.onclick = () => {
      picked.has(cat) ? picked.delete(cat) : picked.add(cat);
      setFilter("categories", [...picked]);
    };
    box.append(chip);
  }
}

function openToUndergrads(j) {
  return !j.degrees.length || j.degrees.includes("Bachelor's");
}

function renderSources() {
  const counts = new Map();
  for (const j of jobs) for (const s of j.srcIds) counts.set(s, (counts.get(s) || 0) + 1);
  const box = $("sources");
  box.replaceChildren();
  for (const s of data.sources) {
    const chip = document.createElement("button");
    chip.className = "chip" + (sourcesOff.has(s.id) ? " off" : "") + (s.ok ? "" : " err");
    chip.title = s.ok ? `Toggle ${s.name}` : `Last build failed: ${s.error}`;
    const n = document.createElement("span");
    n.className = "n";
    n.textContent = s.ok ? counts.get(s.id) || 0 : "error";
    chip.append(s.name + " ", n);
    chip.onclick = () => {
      sourcesOff.has(s.id) ? sourcesOff.delete(s.id) : sourcesOff.add(s.id);
      store.set("sourcesOff", [...sourcesOff]);
      render();
    };
    box.append(chip);
  }
}

function matches(j, q) {
  if (!j.srcIds.some((s) => !sourcesOff.has(s))) return false;
  const v = filters.view;
  if (v === "hidden") {
    if (!marks.hidden.has(j.id)) return false;
  } else {
    if (marks.hidden.has(j.id)) return false;
    if (v === "starred" && !marks.starred.has(j.id)) return false;
    if (v === "applied" && !marks.applied.has(j.id)) return false;
    if (v === "new" && j.posted <= lastVisit) return false;
  }
  if (filters.type !== "all" && j.type !== filters.type && !(filters.type === "internship" && j.type === "unknown")) return false;
  if (filters.categories.length && !filters.categories.includes(j.category)) return false;
  if (filters.degree === "undergrad" && !openToUndergrads(j)) return false;
  if (filters.degree && filters.degree !== "undergrad" && !j.degrees.includes(filters.degree)) return false;
  if (filters.term && !j.terms.includes(filters.term)) return false;
  if (filters.age !== "0" && j.posted < now - Number(filters.age) * DAY) return false;
  if (filters.hideCitizen && j.sponsorship === "citizen") return false;
  if (filters.hideNoSponsor && j.sponsorship === "no") return false;
  if (filters.remote && !/remote/i.test(j.locations.join(" "))) return false;
  if (q && !q.every((w) => j.hay.includes(w))) return false;
  return true;
}

function render() {
  const q = $("q").value.toLowerCase().split(/\s+/).filter(Boolean);
  filtered = jobs.filter((j) => matches(j, q));
  renderCategories();
  renderSources();
  const newCount = jobs.filter((j) => j.posted > lastVisit && !marks.hidden.has(j.id)).length;
  const built = new Date(data.generated_at * 1000);
  $("meta").textContent =
    `${jobs.length.toLocaleString()} jobs · updated ${ago(data.generated_at)}` +
    (liveJobs.length ? ` · ${liveJobs.length} live from Instagram` : "") +
    (newCount ? ` · ${newCount} new since your last visit` : "");
  $("meta").title = built.toLocaleString();
  $("count").textContent = `${filtered.length.toLocaleString()} shown`;
  $("list").replaceChildren();
  shown = 0;
  renderMore();
}

function renderMore() {
  const list = $("list");
  const tpl = $("row").content;
  const names = new Map(data.sources.map((s) => [s.id, s.name]));
  const frag = document.createDocumentFragment();
  for (const j of filtered.slice(shown, shown + PAGE)) {
    const li = tpl.firstElementChild.cloneNode(true);
    li.querySelector(".company").textContent = j.company;
    fillLogo(li.querySelector(".logo"), j);
    const a = li.querySelector(".title");
    a.textContent = j.title;
    a.href = j.url;
    const bits = [j.locations.slice(0, 3).join(" · ") + (j.locations.length > 3 ? ` +${j.locations.length - 3}` : "")];
    if (j.terms.length) bits.push(j.terms.join(", "));
    bits.push(ago(j.posted));
    li.querySelector(".line3").textContent = bits.filter(Boolean).join("  —  ");

    const badges = li.querySelector(".badges");
    if (j.posted > lastVisit) badges.append(badge("new", "new"));
    if (j.type === "new_grad") badges.append(badge("new grad"));
    badges.append(badge(j.category));
    if (j.degrees.length && !openToUndergrads(j)) {
      badges.append(badge(j.degrees.join(" / ") + " only", "warn"));
    } else if (j.degrees.length) {
      badges.append(badge(j.degrees.map((d) => DEGREE_SHORT[d] || d).join(" · "), "deg"));
    }
    if (j.sponsorship === "no") badges.append(badge("no sponsorship", "warn"));
    if (j.sponsorship === "citizen") badges.append(badge("US citizens", "warn"));
    for (const s of j.sources) {
      const b = badge(names.get(s[0]) || s[0], "src");
      b.title = s[1];
      badges.append(b);
    }

    li.classList.toggle("applied-on", marks.applied.has(j.id));
    wireMark(li, j, "star", "starred");
    wireMark(li, j, "applied", "applied");
    wireMark(li, j, "hide", "hidden");
    frag.append(li);
  }
  shown += PAGE;
  list.append(frag);
}

function wireMark(li, job, cls, set) {
  const btn = li.querySelector("." + cls);
  const on = marks[set].has(job.id);
  btn.classList.toggle("on", on);
  if (cls === "star") btn.textContent = on ? "★" : "☆";
  btn.onclick = () => {
    marks[set].has(job.id) ? marks[set].delete(job.id) : marks[set].add(job.id);
    store.set(set, [...marks[set]]);
    if (set === "hidden" || filters.view === set) {
      li.remove();
    } else {
      const isOn = marks[set].has(job.id);
      btn.classList.toggle("on", isOn);
      if (cls === "star") btn.textContent = isOn ? "★" : "☆";
      if (set === "applied") li.classList.toggle("applied-on", isOn);
    }
  };
}

const DEGREE_SHORT = { "Bachelor's": "BS", "Master's": "MS", PhD: "PhD" };

// Google's favicon service is free and keyless; jobs without a known domain get a letter tile.
function fillLogo(box, job) {
  box.textContent = (job.company.match(/[A-Za-z0-9]/) || ["?"])[0].toUpperCase();
  if (!job.domain) return;
  const img = new Image(28, 28);
  img.alt = "";
  img.loading = "lazy";
  img.referrerPolicy = "no-referrer";
  img.onload = () => {
    // Unknown domains come back as a 16px generic globe; keep the letter tile for those.
    if (img.naturalWidth < 32) return;
    box.replaceChildren(img);
    box.classList.add("has-img");
  };
  img.src = `https://www.google.com/s2/favicons?domain=${encodeURIComponent(job.domain)}&sz=64`;
}

function badge(text, kind = "") {
  const b = document.createElement("span");
  b.className = "badge " + kind;
  b.textContent = text;
  return b;
}

function ago(ts) {
  if (!ts) return "";
  const s = now - ts;
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m ago`;
  if (s < DAY) return `${Math.round(s / 3600)}h ago`;
  if (s < 30 * DAY) return `${Math.round(s / DAY)}d ago`;
  return new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

const theme = store.get("theme", null);
if (theme) document.documentElement.dataset.theme = theme;

load().catch((e) => {
  $("meta").textContent = "Could not load jobs.json: " + e.message;
});
