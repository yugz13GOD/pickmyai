const CAPS = D.capabilities, CAP_IDS = CAPS.map(c => c.id), LABEL = Object.fromEntries(CAPS.map(c => [c.id, c.label]));
const PROV = D.providers;
const PLANS = D.plans.map(p => ({...p, providerName: PROV[p.provider].name}));
const NEEDS = {writing:"Writing & chat",coding:"Coding & software dev",agents:"AI agents & automation",research:"Research",academic:"Academic / studying",images:"Image generation",video:"Video generation",documents:"Documents & long files",data_analysis:"Data analysis",reasoning:"Hard reasoning",web_research:"Web browsing & deep research",voice:"Voice",office:"Office / Google apps"};
const PROFS = ["student","developer","data_analyst","researcher","creator","office","writer","personal"];
const INTEG = ["google","microsoft","x","github","vscode","jetbrains","terminal","slack","cursor","browser"];
const PRIORS = {student:{academic:3,writing:2,research:2},developer:{coding:3,agents:2,reasoning:2,writing:1},data_analyst:{data_analysis:3,documents:2,reasoning:2,coding:1},researcher:{web_research:3,academic:3,reasoning:2,documents:2},creator:{images:3,video:2,writing:2},office:{office:3,writing:2,documents:2},writer:{writing:3,web_research:1,documents:1},personal:{writing:2,voice:1,web_research:1}};
const INTENSITY = {light:2,regular:5,heavy:7,extreme:9};
function weights(a) {
  let n = {...a.needs};
  if (!Object.values(n).some(Boolean)) n = {...n, ...PRIORS[a.profession]};
  const g = k => n[k] || 0, w = {};
  w.chat = g("writing"); w.coding = g("coding"); w.agents = g("agents");
  w.research = Math.max(g("web_research"), g("research"), g("academic") >= 3 ? 2 : Math.max(0, g("academic") - 1));
  w.reasoning = Math.max(g("reasoning"), g("data_analysis"), g("coding") >= 3 ? 1 : 0);
  w.images = g("images"); w.video = g("video"); w.voice = g("voice");
  w.files = Math.max(g("documents"), Math.max(0, g("data_analysis") - 1)); w.office = g("office");
  w.study = Math.max(g("academic"), a.profession === "student" && !g("academic") && g("research") ? 2 : 0);
  if (a.experience === "expert" && w.coding >= 2) w.agents = Math.max(w.agents, 2);
  if (!Object.values(w).some(Boolean)) w.chat = 2;
  return w;
}
// Dated offers count through their last day, on the user's own calendar.
const today = () => { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map(n => String(n).padStart(2, "0")).join("-"); };
const offerOpen = (until, day) => !until || (day || today()) <= until;
// Some student offers skip certain countries. The school's own country is more exact than the country list in the form.
const offerExcluded = (p, a) => (p.studentExclude || []).includes(a.schoolCountry || a.country);
function effPrice(p, a) {
  if (a.campus && a.campus.includes(p.id)) return [0, "university"];
  let price = p.price, how = "monthly";
  if (a.billing === "annual" && p.annual != null && p.annual < price) { price = p.annual; how = "annual"; }
  if (p.student != null && a.isStudent && p.student < price && offerOpen(p.studentUntil, a.today) && !offerExcluded(p, a)) {
    const sc = p.studentScope || "", us = a.country === "US";
    let ok = sc === "" || sc === "any" || (sc === "us" && us) || (sc === "non-us" && !us);
    if ((sc === "us" || sc === "non-us") && !a.isCollege) ok = false;
    if (ok) { price = p.student; how = "student"; }
  }
  return [price, how];
}
function fitOf(caps, head, w, freq) {
  let num = 0, den = 0; for (const c of CAP_IDS) { num += w[c] * (caps[c] || 0); den += w[c] * 10; }
  let fit = den ? num / den : 0; const gaps = [];
  for (const c of CAP_IDS) { if (w[c] === 3 && (caps[c]||0) < 5) { fit *= .72; gaps.push(c); } else if (w[c] >= 2 && (caps[c]||0) < 5) gaps.push(c); }
  const need = INTENSITY[freq]; if (head < need) fit *= 1 - .07 * (need - head);
  return [Math.max(0, Math.min(1, fit)), gaps];
}
function score(p, a, w) {
  const [price, how] = effPrice(p, a), [fit, gaps] = fitOf(p.caps, p.head, w, a.frequency);
  const matched = a.integrations.filter(i => (p.integrations || []).includes(i) || p.eco === i);
  const need = INTENSITY[a.frequency], overkill = p.head >= need + 4 && price >= 60;
  const rank = fit * 100 + (matched.length ? 2.5 : 0) - 1.2 * Math.log1p(price) - (overkill ? 4 : 0) + 3 * (.85 - .5);
  const pros = CAP_IDS.filter(c => w[c] > 0 && p.caps[c] >= 8).sort((x, y) => w[y]*p.caps[y] - w[x]*p.caps[x]).slice(0, 3).map(c => `Strong at ${LABEL[c].toLowerCase()} (${p.caps[c]}/10)`);
  if (matched.length) pros.push("Works with tools you use: " + matched.map(i => (typeof TOOLNAME !== "undefined" && TOOLNAME[i]) || i).join(", "));
  const cons = gaps.map(c => `Weak at ${LABEL[c].toLowerCase()} (${p.caps[c]||0}/10), which you rated important`);
  if (p.ads) cons.push("Shows ads.");
  const notes = [];
  if (p.head < need) notes.push("Usage limits may feel tight for how often you'll use it.");
  if (overkill) notes.push("Allows far more usage than you need.");
  if (how === "student") notes.push(p.studentNote || "Student pricing applied.");
  if (how === "annual") notes.push(`Billed yearly: about $${price.toFixed(2)}/mo instead of $${p.price}.`);
  return {p, price, how, fit, match: Math.round(fit * 100), rank, pros, cons, notes};
}
function combos(scored, w, a) {
  const within = scored.filter(s => s.price <= a.budget + 1e-9);
  const pool = within.slice(0, 22); within.filter(s => s.price === 0 && !pool.includes(s)).forEach(s => pool.push(s));
  const out = [], seen = new Set();
  const add = g => {
    if (new Set(g.map(x => x.p.provider)).size < g.length) return;
    const price = g.reduce((t, x) => t + x.price, 0); if (price > a.budget + 1e-9) return;
    const caps = Object.fromEntries(CAP_IDS.map(c => [c, Math.max(...g.map(x => x.p.caps[c] || 0))]));
    const [fit] = fitOf(caps, Math.max(...g.map(x => x.p.head)), w, a.frequency);
    const covers = CAP_IDS.filter(c => w[c] > 0).map(c => [c, g.reduce((b, x) => (x.p.caps[c]||0) > (b.p.caps[c]||0) ? x : b).p.name]);
    out.push({g, price, match: Math.round(fit * 100), rank: fit * 100 - 1.2 * Math.log1p(price) + .5 * g.filter(x => !x.price).length, covers});
  };
  for (let i = 0; i < pool.length; i++) for (let j = i + 1; j < pool.length; j++) {
    add([pool[i], pool[j]]);
    if (a.maxSubs >= 3) for (let k = j + 1; k < pool.length; k++) add([pool[i], pool[j], pool[k]]);
  }
  return out.sort((x, y) => y.rank - x.rank).filter(c => { const k = c.g.map(x => x.p.id).sort().join(); return !seen.has(k) && seen.add(k); }).slice(0, 5);
}
function recommend(a) {
  const w = weights(a);
  const scored = PLANS.filter(p => !(a.avoidAds && p.ads)).map(p => score(p, a, w)).sort((x, y) => y.rank - x.rank);
  const within = scored.filter(s => s.price <= a.budget + 1e-9), top = within[0], picks = within.slice(0, 3);
  const stretch = top && scored.find(s => s.price > a.budget && s.price <= Math.max(a.budget * 2, a.budget + 20) && s.match >= top.match + 8);
  let value = top && within.filter(s => s.match >= top.match - 4).sort((x, y) => x.price - y.price)[0];
  if (value && value.p.id === top.p.id) value = null;
  const cs = a.maxSubs > 1 ? combos(scored, w, a) : [];
  const best = cs[0] && top && cs[0].match >= top.match + 6 ? cs[0] : null;
  return {w, scored, top, picks, stretch, value, combos: cs, best};
}
function bestModels(provider) {
  const out = {};
  for (const lb of D.bench.leaderboards) for (const [i, [name, score, org]] of lb.rows.entries()) {
    const pid = {OpenAI:"openai",Google:"google",Anthropic:"anthropic",Microsoft:"microsoft"}[org];
    if (pid === provider && !out[lb.dimension]) out[lb.dimension] = {name, score, rank: i + 1, bench: lb.benchmark, url: lb.source_url, on: lb.measured_on};
  }
  return out;
}