const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : "");
const STATUSES = ["Saved", "Applied", "Screening", "Interview", "Offer", "Rejected", "Withdrawn"];
const today = new Date().toISOString().slice(0, 10);
const D = { jobs: [], companies: [], careers: [], exams: [] };
let me = null, apps = [], appFilter = "all", authMode = "login";

async function api(path, method = "GET", body) {
  const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
}
function toast(msg) {
  const t = $("toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 2800);
}
const company = (name) => D.companies.find((c) => c.name === name) || {};
const badge = (t, cls = "") => (t ? `<span class="badge ${esc(cls)}">${esc(t)}</span>` : "");
const isClosed = (j) => j.last_date && j.last_date < today;
const fmt = (d) => (d ? new Date(d + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "");

/* ---------- jobs ---------- */
function fillSelect(id, values) {
  const el = $(id);
  [...new Set(values.filter(Boolean))].sort().forEach((v) => el.insertAdjacentHTML("beforeend", `<option>${esc(v)}</option>`));
}
function visibleJobs() {
  const q = $("q").value.trim().toLowerCase();
  const f = { sector: $("f-sector").value, category: $("f-category").value, state: $("f-state").value, type: $("f-type").value, mode: $("f-mode").value };
  let list = D.jobs.filter((j) => {
    const co = company(j.company);
    if (f.sector !== "all" && co.type !== f.sector) return false;
    if (f.category !== "all" && j.category !== f.category) return false;
    if (f.state !== "all" && j.state !== f.state) return false;
    if (f.type !== "all" && j.job_type !== f.type) return false;
    if (f.mode !== "all" && j.mode !== f.mode) return false;
    if ($("f-open").checked && isClosed(j)) return false;
    if (q && !`${j.title} ${j.company} ${j.location} ${j.state} ${j.category} ${j.description}`.toLowerCase().includes(q)) return false;
    return true;
  });
  if ($("f-sort").value === "close") list.sort((a, b) => (a.last_date || "9999").localeCompare(b.last_date || "9999"));
  else list.sort((a, b) => (b.posted || "").localeCompare(a.posted || ""));
  return list;
}
function renderJobs() {
  const list = visibleJobs();
  const tracked = new Set(apps.filter((a) => a.job_id).map((a) => a.job_id));
  $("jobcount").textContent = `${list.length} job${list.length === 1 ? "" : "s"} found`;
  $("jobgrid").innerHTML = list.length ? list.map((j) => {
    const co = company(j.company);
    const url = safeUrl(j.apply_url) || safeUrl(co.website);
    return `<article class="card ${isClosed(j) ? "closed" : ""}">
      <h4>${esc(j.title)}</h4>
      <div><button class="co" data-co="${esc(j.company)}">${esc(j.company)}</button></div>
      <div class="badges">${badge(co.type, co.type)}${badge(j.category)}${badge(j.job_type)}${badge(j.mode)}${isClosed(j) ? badge("Closed", "closed") : ""}</div>
      <p class="meta">${esc([j.location, j.state].filter(Boolean).join(", "))}</p>
      <p><b>Qualification:</b> ${esc(j.qualification || "See notification")}<br><b>Experience:</b> ${esc(j.experience || "Not specified")}<br><b>Pay:</b> ${esc(j.salary || "Not specified")}</p>
      <p class="meta">${j.posted ? "Posted " + fmt(j.posted) : ""}${j.last_date ? " · Last date " + fmt(j.last_date) : " · Open until filled"}</p>
      <p>${esc(j.description || "")}</p>
      <div class="actions">
        <button class="btn small" data-track="${j.id}" ${tracked.has(j.id) ? "disabled" : ""}>${tracked.has(j.id) ? "Tracking" : "Track this job"}</button>
        ${url ? `<a class="btn small ghost" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Apply on official site</a>` : ""}
      </div></article>`;
  }).join("") : `<p class="note">No jobs match these filters. Clear a filter or search for something broader.</p>`;
}

/* ---------- companies, careers, exams ---------- */
let ctype = "all", coutlook = "all";
function renderCompanies() {
  const list = D.companies.filter((c) => ctype === "all" || c.type === ctype);
  $("cogrid").innerHTML = list.map((c) => {
    const n = D.jobs.filter((j) => j.company === c.name && !isClosed(j)).length;
    return `<article class="card"><h4>${esc(c.name)}</h4>
      <div class="badges">${badge(c.type, c.type)}${badge(c.sector)}</div>
      <p class="meta">${esc(c.hq || "")}</p><p>${esc(c.about || "")}</p>
      <div class="actions"><button class="btn small" data-co="${esc(c.name)}">${n} open job${n === 1 ? "" : "s"}</button>
      ${safeUrl(c.website) ? `<a class="btn small ghost" href="${esc(c.website)}" target="_blank" rel="noopener noreferrer">Website</a>` : ""}</div></article>`;
  }).join("");
}
function renderCareers() {
  $("cagrid").innerHTML = D.careers.filter((c) => coutlook === "all" || c.outlook === coutlook).map((c) =>
    `<article class="card"><h4>${esc(c.title)}</h4>
      <div class="badges">${badge(c.outlook, c.outlook === "Emerging" ? "emerging" : "")}${badge(c.category)}</div>
      <p>${esc(c.description)}</p>
      <p><b>Skills:</b> ${esc(c.skills || "")}<br><b>Education:</b> ${esc(c.education || "")}<br><b>How to enter:</b> ${esc(c.routes || "")}</p></article>`).join("");
}
function renderExams() {
  $("exgrid").innerHTML = D.exams.map((e) =>
    `<article class="card"><h4>${esc(e.name)}</h4>
      <div class="badges">${badge(e.body)}</div>
      <p><b>Leads to:</b> ${esc(e.sector || "")}<br><b>Eligibility:</b> ${esc(e.eligibility || "")}<br><b>Stages:</b> ${esc(e.stages || "")}</p>
      ${safeUrl(e.website) ? `<div class="actions"><a class="btn small ghost" href="${esc(e.website)}" target="_blank" rel="noopener noreferrer">Official site</a></div>` : ""}</article>`).join("");
}

/* ---------- company dialog ---------- */
function openCompany(name) {
  const c = company(name); if (!c.name) return;
  const jobs = D.jobs.filter((j) => j.company === name);
  $("codlg").innerHTML = `<div class="dlghead"><h3 id="codlgtitle">${esc(c.name)}</h3><button class="x" data-close aria-label="Close">&times;</button></div>
    <div class="badges">${badge(c.type, c.type)}${badge(c.sector)}</div>
    <p class="meta">${esc(c.hq || "")}</p><p>${esc(c.about || "")}</p>
    ${safeUrl(c.website) ? `<p><a href="${esc(c.website)}" target="_blank" rel="noopener noreferrer">Visit official website</a></p>` : ""}
    <h4>Jobs listed here (${jobs.length})</h4>
    <ul>${jobs.map((j) => `<li>${esc(j.title)}${isClosed(j) ? " (closed)" : ""}</li>`).join("") || "<li>No jobs listed right now.</li>"}</ul>`;
  $("codlg").showModal();
}

/* ---------- auth ---------- */
function setAuthMode(m) {
  authMode = m;
  $("authtabs").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.m === m));
  $("authtitle").textContent = m === "login" ? "Log in" : "Create account";
  $("authsubmit").textContent = m === "login" ? "Log in" : "Create account";
  $("namerow").hidden = m === "login";
  $("authform").elements.name.required = m === "register";
  $("authform").elements.password.autocomplete = m === "login" ? "current-password" : "new-password";
  $("autherr").textContent = "";
}
function openAuth(m = "login") { setAuthMode(m); $("authdlg").showModal(); }
function renderAcct() {
  $("who").hidden = !me; $("who").textContent = me ? me.name : "";
  $("adminlink").hidden = !(me && me.role === "admin");
  $("authbtn").textContent = me ? "Log out" : "Log in";
}

/* ---------- tracker ---------- */
function renderTracker() {
  const box = $("trackerbody");
  if (!me) {
    box.innerHTML = `<p class="note">Log in to save jobs and follow each application from Saved to Offer. <button class="btn small" id="trkLogin">Log in or create account</button></p>`;
    $("trkLogin").addEventListener("click", () => openAuth("login"));
    return;
  }
  const counts = Object.fromEntries(STATUSES.map((s) => [s, apps.filter((a) => a.status === s).length]));
  const list = apps.filter((a) => appFilter === "all" || a.status === appFilter);
  box.innerHTML = `
    <div class="chips" id="chips"><button class="chip ${appFilter === "all" ? "on" : ""}" data-s="all"><b>${apps.length}</b>All</button>
      ${STATUSES.map((s) => `<button class="chip ${appFilter === s ? "on" : ""}" data-s="${s}"><b>${counts[s]}</b>${s}</button>`).join("")}</div>
    <details class="card" style="margin-bottom:1rem"><summary>Add an application manually</summary>
      <form id="manual" class="form" style="margin-top:.6rem">
        <label>Job title <input name="title" required></label>
        <label>Company <input name="company" required></label>
        <label>Link (optional) <input name="url" type="url" placeholder="https://"></label>
        <label>Status <select name="status">${STATUSES.map((s) => `<option${s === "Applied" ? " selected" : ""}>${s}</option>`).join("")}</select></label>
        <label>Applied on <input name="applied_on" type="date"></label>
        <p class="err" id="manualerr" role="alert"></p>
        <button class="btn" type="submit">Add application</button></form></details>
    <div class="grid">${list.map((a) => `
      <article class="card app" data-id="${a.id}">
        <h4>${esc(a.title)}</h4><p class="meta">${esc(a.company)}</p>
        <div class="badges">${badge(a.status)}</div>
        <div class="row">
          <label>Status<select data-f="status">${STATUSES.map((s) => `<option${s === a.status ? " selected" : ""}>${s}</option>`).join("")}</select></label>
          <label>Applied on<input type="date" data-f="applied_on" value="${esc(a.applied_on || "")}"></label>
        </div>
        <label>Notes<textarea rows="2" data-f="notes">${esc(a.notes || "")}</textarea></label>
        <div class="actions"><button class="btn small" data-save>Save</button><button class="btn small danger" data-del>Remove</button>
          ${safeUrl(a.url) ? `<a class="btn small ghost" href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">Open link</a>` : ""}</div>
        <details><summary>History</summary><ul>${a.events.map((e) => `<li>${esc(e.status)} on ${esc(new Date(e.at).toLocaleDateString("en-IN"))}</li>`).join("")}</ul></details>
      </article>`).join("") || `<p class="note">Nothing here yet. Use Track this job on any listing.</p>`}</div>`;
}

async function loadApps() {
  apps = me ? await api("/api/applications") : [];
  renderTracker(); renderJobs();
}

/* ---------- events ---------- */
function tabs(id, attr, set) {
  $(id).addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $(id).querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    set(b.dataset[attr]);
  });
}
document.addEventListener("click", async (e) => {
  const close = e.target.closest("[data-close]");
  if (close) close.closest("dialog").close();
  if (e.target.tagName === "DIALOG") e.target.close();
  const co = e.target.closest("[data-co]");
  if (co) openCompany(co.dataset.co);
  const tr = e.target.closest("[data-track]");
  if (tr) {
    if (!me) return openAuth("login");
    try { await api("/api/applications", "POST", { job_id: Number(tr.dataset.track), status: "Saved" }); await loadApps(); toast("Saved to My applications"); }
    catch (err) { toast(err.message); }
  }
  const chip = e.target.closest(".chip");
  if (chip) { appFilter = chip.dataset.s; renderTracker(); }
  const card = e.target.closest(".app");
  if (card && e.target.closest("[data-save]")) {
    const body = {}; card.querySelectorAll("[data-f]").forEach((el) => (body[el.dataset.f] = el.value));
    try { await api(`/api/applications/${card.dataset.id}`, "PUT", body); await loadApps(); toast("Saved"); } catch (err) { toast(err.message); }
  }
  if (card && e.target.closest("[data-del]") && confirm("Remove this application from your tracker?")) {
    try { await api(`/api/applications/${card.dataset.id}`, "DELETE"); await loadApps(); } catch (err) { toast(err.message); }
  }
});
document.addEventListener("submit", async (e) => {
  if (e.target.id === "manual") {
    e.preventDefault();
    try { await api("/api/applications", "POST", Object.fromEntries(new FormData(e.target))); await loadApps(); toast("Application added"); }
    catch (err) { $("manualerr").textContent = err.message; }
  }
});

$("authbtn").addEventListener("click", async () => {
  if (me) { await api("/api/logout", "POST"); me = null; apps = []; renderAcct(); renderTracker(); renderJobs(); toast("Logged out"); }
  else openAuth("login");
});
$("authtabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setAuthMode(b.dataset.m); });
$("authform").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(e.target));
  try {
    const r = await api(authMode === "login" ? "/api/login" : "/api/register", "POST", body);
    me = r.user; e.target.reset(); $("authdlg").close(); renderAcct(); await loadApps(); toast(`Welcome, ${me.name}`);
  } catch (err) { $("autherr").textContent = err.message; }
});
$("searchform").addEventListener("submit", (e) => { e.preventDefault(); renderJobs(); document.getElementById("jobs").scrollIntoView(); });
$("q").addEventListener("input", renderJobs);
["f-sector", "f-category", "f-state", "f-type", "f-mode", "f-sort", "f-open"].forEach((id) => $(id).addEventListener("change", renderJobs));
tabs("ctabs", "t", (t) => { ctype = t; renderCompanies(); });
tabs("ktabs", "o", (o) => { coutlook = o; renderCareers(); });

/* ---------- start ---------- */
(async () => {
  try {
    const [jobs, companies, careers, exams, who] = await Promise.all(
      ["jobs", "companies", "careers", "exams"].map((k) => api(`/api/${k}`)).concat(api("/api/me")));
    Object.assign(D, { jobs, companies, careers, exams });
    me = who.user;
    fillSelect("f-category", jobs.map((j) => j.category)); fillSelect("f-state", jobs.map((j) => j.state));
    fillSelect("f-type", jobs.map((j) => j.job_type)); fillSelect("f-mode", jobs.map((j) => j.mode));
    const open = jobs.filter((j) => !isClosed(j)).length, govt = jobs.filter((j) => ["Government", "PSU"].includes(company(j.company).type)).length;
    $("stats").innerHTML = [[open, "open jobs"], [govt, "government and PSU jobs"], [companies.length, "employers"], [exams.length, "recruitment exams"]]
      .map(([v, l]) => `<div class="stat"><b>${v}</b>${l}</div>`).join("");
    renderAcct(); renderCompanies(); renderCareers(); renderExams(); await loadApps();
  } catch (err) { $("jobcount").textContent = "Could not load data. Reload the page."; }
})();
