/* PickMyAI plain functional client. All logic lives in the API; this file only calls it. */
const API = "/api/v1";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (v) => (v === 0 ? "Free" : `$${Number(v).toFixed(v % 1 ? 2 : 0)}/mo`);
const NEED_LABELS = { writing: "Writing & chat", coding: "Coding & software dev", agents: "AI agents & automation", research: "Research", academic: "Academic / studying", images: "Image generation", video: "Video generation", documents: "Documents & long files", data_analysis: "Data analysis", reasoning: "Hard reasoning", web_research: "Web browsing & deep research", voice: "Voice", office: "Office / Google apps" };
let META = null, PLANS = [], history = [];

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  const tok = localStorage.getItem("pm_token");
  if (tok && path.startsWith("/me")) headers.Authorization = `Bearer ${tok}`;
  const admin = $("#adminTok")?.value || localStorage.getItem("pm_admin");
  if (admin) headers["X-Admin-Token"] = admin;
  const r = await fetch(API + path, { ...opts, headers });
  if (r.status === 204) return null;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : r.statusText);
  return data;
}

function tabs() {
  const names = { find: "Find my plan", ask: "Ask", compare: "Compare", plans: "All plans", models: "Models & agents", monitor: "Monitor", alerts: "Alerts" };
  $("#nav").innerHTML = Object.entries(names).map(([id, n]) => `<button data-t="${id}">${n}</button>`).join("");
  const show = (id) => {
    document.querySelectorAll("section").forEach((s) => s.classList.toggle("on", s.id === id));
    document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === id));
    location.hash = id;
    ({ plans: loadPlans, models: loadModels, monitor: loadMonitor, alerts: loadAlerts })[id]?.();
  };
  $("#nav").onclick = (e) => e.target.dataset.t && show(e.target.dataset.t);
  show(location.hash.slice(1) || "find");
}

function buildForm() {
  const f = $("#qform");
  f.profession.innerHTML = META.professions.map((p) => `<option value="${p}">${p.replace("_", " ")}</option>`).join("");
  $("#needs").innerHTML = META.needs.map((n) => `<div class="need"><span>${NEED_LABELS[n] || n}</span><select name="need_${n}">${[0, 1, 2, 3].map((v) => `<option value="${v}">${["0 - no", "1 - nice", "2 - important", "3 - must"][v]}</option>`).join("")}</select></div>`).join("");
  $("#integrations").innerHTML = META.integrations.map((i) => `<label style="flex:0 0 auto;font-weight:400"><input type="checkbox" name="int_${i}" style="width:auto"> ${i}</label>`).join("");
  const saved = localStorage.getItem("pm_answers");
  if (saved) fillForm(JSON.parse(saved));
}

function readForm() {
  const f = $("#qform");
  const needs = {}; META.needs.forEach((n) => (needs[n] = Number(f[`need_${n}`].value)));
  const a = {
    budget: Number(f.budget.value || 0), profession: f.profession.value, experience: f.experience.value,
    education_level: f.education_level.value, country: f.country.value || "US", frequency: f.frequency.value, needs,
    integrations: META.integrations.filter((i) => f[`int_${i}`].checked), billing: f.billing.value,
    max_subscriptions: Number(f.max_subscriptions.value), avoid_ads: f.avoid_ads.value === "true",
  };
  localStorage.setItem("pm_answers", JSON.stringify(a));
  return a;
}

function fillForm(a) {
  const f = $("#qform");
  for (const k of ["budget", "profession", "experience", "education_level", "country", "frequency", "billing", "max_subscriptions"]) if (a[k] !== undefined) f[k].value = a[k];
  f.avoid_ads.value = String(a.avoid_ads !== false);
  META.needs.forEach((n) => (f[`need_${n}`].value = a.needs?.[n] ?? 0));
  META.integrations.forEach((i) => (f[`int_${i}`].checked = (a.integrations || []).includes(i)));
}

function planCard(s, title) {
  const p = s.plan;
  return `<div class="card"><div class="muted">${esc(title)}</div><div class="big">${esc(p.name)} <span class="muted">${esc(p.provider)}</span></div>
    <div>${money(s.price)} ${s.price_basis !== "monthly" ? `<span class="pill">${s.price_basis} price</span>` : ""} &middot; <b>${s.match}% match</b> &middot; data confidence ${(p.confidence * 100).toFixed(0)}%, verified ${esc((p.verified_at || "").slice(0, 10))}</div>
    ${s.pros.length ? `<div class="ok">+ ${s.pros.map(esc).join("<br>+ ")}</div>` : ""}
    ${s.cons.length ? `<div class="bad">- ${s.cons.map(esc).join("<br>- ")}</div>` : ""}
    ${s.notes.length ? `<div class="muted">${s.notes.map(esc).join(" ")}</div>` : ""}
    ${s.vs_top ? `<div class="muted">vs top pick: ${esc(s.vs_top)}</div>` : ""}
    <div class="muted"><a href="${esc(p.source_url)}" target="_blank" rel="noopener">source</a> ${p.extras ? "&middot; " + esc(p.extras) : ""}</div></div>`;
}

function renderResults(r) {
  let h = `<div class="card"><b>${esc(r.summary)}</b><div class="muted">${esc(r.disclaimer)}</div></div>`;
  if (r.top) h += planCard(r.top, "Best fit");
  if (r.best_combo) h += `<div class="card"><div class="muted">Better together</div><div class="big">${r.best_combo.names.map(esc).join(" + ")}</div><div>${money(r.best_combo.price)} &middot; <b>${r.best_combo.match}% match</b></div><div class="muted">Each need is covered by: ${Object.entries(r.best_combo.covers).map(([c, p]) => `${c} &rarr; ${esc(p)}`).join(", ")}</div></div>`;
  r.picks.slice(1).forEach((s) => (h += planCard(s, "Alternative")));
  if (r.value_pick) h += planCard(r.value_pick, "Cheapest near-equal option");
  if (r.stretch) h += planCard(r.stretch, "Worth stretching the budget for");
  if (r.combos?.length) h += `<div class="card"><b>Cost-optimised combinations within budget</b><table><tr><th>Plans</th><th>Price</th><th>Match</th></tr>${r.combos.map((c) => `<tr><td>${c.names.map(esc).join(" + ")}</td><td>${money(c.price)}</td><td>${c.match}%</td></tr>`).join("")}</table></div>`;
  const pm = Object.entries(r.provider_models || {}).filter(([, v]) => Object.keys(v).length);
  if (pm.length) h += `<div class="card"><b>Best benchmarked model from each recommended provider</b> <span class="muted">(model performance, not plan scores)</span><table><tr><th>Provider</th><th>Dimension</th><th>Model</th><th>Score</th><th>Measured</th></tr>${pm.flatMap(([prov, dims]) => Object.entries(dims).map(([d, m]) => `<tr><td>${esc(prov)}</td><td>${esc(d)}</td><td>${esc(m.model)}</td><td>${m.value} (#${m.rank} ${esc(m.benchmark)})</td><td><a href="${esc(m.source_url)}" target="_blank">${esc(m.measured_on)}</a></td></tr>`)).join("")}</table></div>`;
  h += `<details class="card"><summary>Full ranking (${r.ranking.length} plans)</summary><table><tr><th>Plan</th><th>Price</th><th>Match</th><th>In budget</th></tr>${r.ranking.map((x) => `<tr><td>${esc(x.name)}</td><td>${money(x.price)}</td><td>${x.match}%</td><td>${x.within_budget ? "yes" : ""}</td></tr>`).join("")}</table></details>`;
  $("#results").innerHTML = h;
}

async function recommendNow(e) {
  e?.preventDefault();
  $("#results").innerHTML = `<p class="muted">Scoring ${PLANS.length || ""} plans...</p>`;
  try { renderResults(await api("/recommend", { method: "POST", body: JSON.stringify(readForm()) })); }
  catch (err) { $("#results").innerHTML = `<p class="bad">${esc(err.message)}</p>`; }
}

async function parseText() {
  const text = $("#freetext").value.trim(); if (!text) return;
  const r = await api("/profile/parse", { method: "POST", body: JSON.stringify({ text }) });
  fillForm(r.answers); $("#parseMode").textContent = `Filled using ${r.mode === "llm" ? "AI" : "keyword"} extraction. Check and adjust, then press Recommend.`;
}

async function ask() {
  const message = $("#chatin").value.trim(); if (!message) return;
  $("#chatin").value = "";
  const log = $("#chatlog");
  log.insertAdjacentHTML("beforeend", `<div class="card"><b>You:</b> ${esc(message)}</div>`);
  const answers = localStorage.getItem("pm_answers") ? JSON.parse(localStorage.getItem("pm_answers")) : null;
  try {
    const r = await api("/chat", { method: "POST", body: JSON.stringify({ message, answers, history }) });
    history.push({ role: "user", content: message }, { role: "assistant", content: r.answer });
    log.insertAdjacentHTML("beforeend", `<div class="card"><b>Advisor</b> <span class="muted">(${r.mode === "llm" ? "AI answer" : "engine answer, no LLM configured"})</span><pre>${esc(r.answer)}</pre>${r.citations.length ? `<details><summary class="muted">${r.citations.length} sources</summary>${r.citations.map((c) => `<div class="muted">[${c.n}] <a href="${esc(c.url)}" target="_blank">${esc(c.title)}</a>: ${esc(c.text.slice(0, 220))}...</div>`).join("")}</details>` : ""}</div>`);
  } catch (err) { log.insertAdjacentHTML("beforeend", `<p class="bad">${esc(err.message)}</p>`); }
}

async function loadPlanSelectors() {
  PLANS = await api("/plans");
  const opts = PLANS.map((p) => `<option value="${p.id}">${esc(p.name)} (${money(p.price)})</option>`).join("");
  $("#cmpA").innerHTML = opts; $("#cmpB").innerHTML = opts; $("#cmpC").innerHTML = `<option value="">(optional third)</option>` + opts;
  $("#cmpB").selectedIndex = Math.min(6, PLANS.length - 1);
  const provs = [...new Set(PLANS.map((p) => p.provider_id))];
  $("#fProv").innerHTML = `<option value="">All providers</option>` + provs.map((p) => `<option>${p}</option>`).join("");
  $("#runProv").innerHTML = `<option value="">All sources</option>` + provs.map((p) => `<option>${p}</option>`).join("");
  $("#fCap").innerHTML = `<option value="">Sort by price</option>` + META.capabilities.map((c) => `<option value="${c.id}">Best for ${esc(c.short)}</option>`).join("");
}

async function compareNow() {
  const ids = [$("#cmpA").value, $("#cmpB").value, $("#cmpC").value].filter(Boolean);
  const [r, mine] = await Promise.all([
    api(`/compare?ids=${ids.join(",")}`),
    api("/compare/personal", { method: "POST", body: JSON.stringify({ ids, answers: readForm() }) }),
  ]);
  const byId = Object.fromEntries(mine.rows.map((x) => [x.plan.id, x]));
  const row = (label, f) => `<tr><th>${label}</th>${r.plans.map((p) => `<td>${f(p)}</td>`).join("")}</tr>`;
  $("#cmpOut").innerHTML = `<table><tr><th></th>${r.plans.map((p) => `<th>${esc(p.name)}</th>`).join("")}</tr>
    ${row("Your match", (p) => `<b>${byId[p.id].match}%</b>`)}
    ${row("Price", (p) => money(p.price) + (p.annual_price ? ` <span class="muted">(${money(p.annual_price)} yearly)</span>` : ""))}
    ${row("Student", (p) => esc(p.student_note || "-"))}
    ${row("Usage allowance", (p) => `${p.headroom}/10`)}
    ${r.capabilities.map((c) => row(esc(c.short), (p) => (r.best_per_capability[c.id] === p.id ? `<b>${p.caps[c.id]}</b>` : p.caps[c.id]))).join("")}
    ${row("Includes", (p) => esc(p.extras))}
    ${row("Limits / notes", (p) => esc([p.usage_limits, p.note].filter(Boolean).join(" ")))}
    ${row("Pros for you", (p) => byId[p.id].pros.map(esc).join("<br>"))}
    ${row("Cons for you", (p) => byId[p.id].cons.map(esc).join("<br>"))}
    ${row("Price history", (p) => r.history[p.id].map((h) => `${h.at.slice(0, 10)}: ${money(h.price)}`).join("<br>"))}
    ${row("Verified", (p) => `${esc((p.verified_at || "").slice(0, 10))}, confidence ${(p.confidence * 100).toFixed(0)}% <a href="${esc(p.source_url)}" target="_blank">source</a>`)}
  </table><p class="muted">Ratings are 0-10 editorial scores of each plan's features; bold = best of the compared plans.</p>`;
}

async function loadPlans() {
  const q = new URLSearchParams();
  if ($("#fProv").value) q.set("provider", $("#fProv").value);
  if ($("#fMax").value) q.set("max_price", $("#fMax").value);
  if ($("#fCap").value) q.set("capability", $("#fCap").value);
  const rows = await api(`/plans?${q}`);
  $("#plansOut").innerHTML = `<table><tr><th>Plan</th><th>Price</th><th>Best for</th><th>Confidence</th><th>Verified</th></tr>${rows.map((p) => `<tr><td><b>${esc(p.name)}</b><div class="muted">${esc(p.provider)}</div></td><td>${money(p.price)}${p.student_price != null ? `<div class="muted">student ${money(p.student_price)}</div>` : ""}</td><td>${esc(p.best_for)}<div class="muted">${esc(p.extras)}</div></td><td class="${p.confidence < 0.5 ? "warn" : ""}">${(p.confidence * 100).toFixed(0)}%</td><td><a href="${esc(p.source_url)}" target="_blank">${esc((p.verified_at || "").slice(0, 10))}</a></td></tr>`).join("")}</table>`;
}

async function loadModels() {
  const rows = await api("/models");
  $("#modelsOut").innerHTML = `<table><tr><th>Name</th><th>Kind</th><th>Organization</th><th>Benchmarks</th></tr>${rows.map((m) => `<tr><td><b>${esc(m.name)}</b><div class="muted">${esc(m.description)}</div></td><td>${m.kind}</td><td>${esc(m.organization || m.provider_id || "")}</td><td>${m.benchmarks.length ? m.benchmarks.map((b) => `<span class="pill">${esc(b.benchmark)}: ${b.value} (#${b.rank}, ${b.dimension}, ${esc(b.measured_on)})</span>`).join("") : '<span class="muted">No independent benchmark collected yet</span>'}</td></tr>`).join("")}</table>`;
}

async function loadMonitor() {
  const [d, pending, changes, runs, sources] = await Promise.all([api("/dashboard"), api("/claims?status=pending_review"), api("/changes?limit=50"), api("/agent/runs"), api("/sources")]);
  $("#dash").innerHTML = `<div class="grid">${[["Plans", d.plans], ["Providers", d.providers], ["Models", d.models], ["Agents", d.agents], ["Sources", d.sources], ["Pending review", d.pending_review], ["Stale plans", d.stale_plans.length], ["LLM mode", d.llm_mode]].map(([k, v]) => `<div class="card"><div class="muted">${k}</div><div class="big">${esc(v)}</div></div>`).join("")}</div>`;
  $("#pending").innerHTML = pending.length ? `<table><tr><th>Claim</th><th>Evidence</th><th>Confidence</th><th></th></tr>${pending.map((c) => `<tr><td>${esc(c.plan_name)} &middot; ${esc(c.field)} = ${esc(c.value)}</td><td class="muted">"${esc(c.quote.slice(0, 160))}"<br>${c.source ? `<a href="${esc(c.source.url)}" target="_blank">${esc(c.source.title)}</a>` : ""}</td><td>${(c.confidence * 100).toFixed(0)}%<div class="muted">${esc(JSON.stringify(c.checks))}</div></td><td><button class="small" onclick="review(${c.id},'approve')">Approve</button> <button class="small" onclick="review(${c.id},'reject')">Reject</button></td></tr>`).join("")}</table>` : `<p class="muted">Nothing waiting.</p>`;
  $("#changes").innerHTML = changes.length ? `<table>${changes.map((c) => `<tr><td>${esc(c.at.slice(0, 16).replace("T", " "))}</td><td>${esc(c.kind)}</td><td>${esc(c.summary)}</td></tr>`).join("")}</table>` : `<p class="muted">No changes detected yet. Run the research agent.</p>`;
  $("#runs").innerHTML = `<table><tr><th>Run</th><th>Status</th><th>Mode</th><th>Stats</th></tr>${runs.map((r) => `<tr><td><a href="#" onclick="showRun(${r.id});return false">#${r.id}</a> ${esc(r.trigger)}<div class="muted">${esc(r.started_at.slice(0, 19))}</div></td><td class="${r.status === "succeeded" ? "ok" : r.status === "failed" ? "bad" : ""}">${r.status}</td><td>${r.llm_mode}</td><td class="muted">${esc(Object.entries(r.stats).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(", "))}</td></tr>`).join("")}</table><div id="runDetail"></div>`;
  $("#sources").innerHTML = `<table><tr><th>Source</th><th>Kind</th><th>Trust</th><th>Last check</th><th>Status</th></tr>${sources.map((s) => `<tr><td><a href="${esc(s.url)}" target="_blank">${esc(s.title)}</a></td><td>${s.kind}</td><td>${s.trust}</td><td>${esc((s.last_checked_at || "never").slice(0, 16))}</td><td>${esc(s.last_status)}</td></tr>`).join("")}</table>`;
}

window.review = async (id, action) => { try { await api(`/claims/${id}/${action}`, { method: "POST" }); loadMonitor(); } catch (e) { alert(e.message); } };
window.showRun = async (id) => {
  const r = await api(`/agent/runs/${id}`);
  $("#runDetail").innerHTML = `<div class="card"><b>Run #${r.id} trace</b><table>${r.steps.map((s) => `<tr><td>${esc(s.agent)}</td><td>${esc(s.action)}</td><td class="${s.ok ? "ok" : "bad"}">${s.ok ? "ok" : "fail"}</td><td>${s.ms} ms</td><td class="muted">${esc(JSON.stringify(s.detail).slice(0, 300))}</td></tr>`).join("")}</table></div>`;
};

async function runResearch() {
  localStorage.setItem("pm_admin", $("#adminTok").value);
  $("#runBtn").disabled = true; $("#runBtn").textContent = "Running...";
  try {
    const body = { provider_ids: $("#runProv").value ? [$("#runProv").value] : null, discover: $("#runDiscover").checked };
    const r = await api("/agent/runs?wait=true", { method: "POST", body: JSON.stringify(body) });
    await loadMonitor(); showRun(r.id);
  } catch (e) { alert(e.message); }
  $("#runBtn").disabled = false; $("#runBtn").textContent = "Run research now";
}

async function loadAlerts() {
  if (!localStorage.getItem("pm_token")) { $("#profiles").innerHTML = $("#notes").innerHTML = `<p class="muted">Create an account or paste your token first.</p>`; return; }
  try {
    const [profiles, notes] = await Promise.all([api("/me/profiles"), api("/me/notifications")]);
    $("#profiles").innerHTML = profiles.length ? `<table>${profiles.map((p) => `<tr><td><b>${esc(p.name)}</b></td><td>Current best: ${esc(p.current_best)} (${p.current_score ?? "-"}%)</td><td><button class="small" onclick="delProfile(${p.id})">Delete</button></td></tr>`).join("")}</table>` : `<p class="muted">No saved profiles.</p>`;
    $("#notes").innerHTML = notes.length ? notes.map((n) => `<div class="card ${n.read ? "muted" : ""}"><b>${esc(n.title)}</b><div>${esc(n.body)}</div><div class="muted">${esc(n.created_at.slice(0, 16))} &middot; via ${esc(n.delivered_via.join(", "))} ${n.read ? "" : `<button class="small" onclick="readNote(${n.id})">Mark read</button>`}</div></div>`).join("") : `<p class="muted">No notifications yet. You'll get one when the research agent finds a change that gives you a better match.</p>`;
  } catch (e) { $("#profiles").innerHTML = `<p class="bad">${esc(e.message)}</p>`; }
}
window.delProfile = async (id) => { await api(`/me/profiles/${id}`, { method: "DELETE" }); loadAlerts(); };
window.readNote = async (id) => { await api(`/me/notifications/${id}/read`, { method: "POST" }); loadAlerts(); };

async function init() {
  META = await api("/meta");
  buildForm(); tabs();
  const h = await api("/health");
  $("#status").textContent = `${h.plans} plans · AI ${h.llm_mode === "offline" ? "off (engine-only mode)" : "on"}`;
  await loadPlanSelectors();
  $("#qform").onsubmit = recommendNow;
  $("#parseBtn").onclick = parseText;
  $("#chatBtn").onclick = ask; $("#chatin").onkeydown = (e) => e.key === "Enter" && ask();
  $("#cmpBtn").onclick = compareNow;
  ["#fProv", "#fMax", "#fCap"].forEach((s) => ($(s).onchange = loadPlans));
  $("#adminTok").value = localStorage.getItem("pm_admin") || "";
  $("#runBtn").onclick = runResearch;
  $("#signupBtn").onclick = async () => {
    try { const r = await api("/users", { method: "POST", body: JSON.stringify({ email: $("#email").value }) }); localStorage.setItem("pm_token", r.token); $("#token").value = r.token; loadAlerts(); }
    catch (e) { alert(e.message); }
  };
  $("#useTok").onclick = () => { localStorage.setItem("pm_token", $("#token").value.trim()); loadAlerts(); };
  $("#token").value = localStorage.getItem("pm_token") || "";
  $("#saveProfile").onclick = async () => {
    try { await api("/me/profiles", { method: "POST", body: JSON.stringify({ name: "My needs", answers: readForm() }) }); loadAlerts(); }
    catch (e) { alert(e.message); }
  };
}
init().catch((e) => ($("#status").textContent = "API error: " + e.message));
