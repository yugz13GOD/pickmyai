/* ---------- universities + campus AI deals ---------- */
const UNI = __UNIS__.split("\n").map(l => { const [n, c, d] = l.split("|"); return {n, c, d, k: n.toLowerCase()}; });
const CC_MAP = {US:"US", GB:"GB", CA:"CA", IN:"IN", DE:"DE", AU:"AU"};
const CHECKED = "Dec 2026";
// Campus-wide deals reported by the school or the provider. "plan" maps the deal to the closest consumer plan for ranking.
const CAMPUS = [
  {re:/^(California State University|California Polytechnic State University|California Maritime Academy|San Diego State University|San Jose State University|San Francisco State University|Sonoma State University|Humboldt State University)/i, cc:"US", school:"California State University system",
    deals:[{tool:"ChatGPT Edu", who:"All students, faculty and staff on the 23 CSU campuses", plan:"chatgpt-plus", src:"https://www.axios.com/2025/02/04/california-state-university-chatgpt-openai"}]},
  {re:/^Arizona State University$/i, cc:"US", deals:[{tool:"ChatGPT Edu", who:"Students, faculty and staff through ASU's OpenAI partnership", plan:"chatgpt-plus", src:"https://teachustechnology.com/chatgpt-edu-free-campus-wide-access-for-universities/"}]},
  {re:/^University of Oxford$/i, cc:"GB", deals:[{tool:"ChatGPT Edu", who:"All students, since Sept 2025", plan:"chatgpt-plus", src:"https://www.ox.ac.uk/students/news/2025-09-24-chatgpt-edu-available-all-students"}]},
  {re:/^The University of Texas at Austin$/i, cc:"US", deals:[{tool:"ChatGPT Edu", who:"Eligible students, faculty and staff", plan:"chatgpt-plus", src:"https://teachustechnology.com/chatgpt-edu-free-campus-wide-access-for-universities/"}]},
  {re:/^Columbia University$/i, cc:"US", deals:[{tool:"ChatGPT Edu", who:"Eligible university accounts", plan:"chatgpt-plus", src:"https://teachustechnology.com/chatgpt-edu-free-campus-wide-access-for-universities/"},
    {tool:"Claude for Education", who:"Faculty and staff only", staff:true, src:"https://www.getaiperks.com/en/ai/claude-universities-list"}]},
  {re:/^University of Pennsylvania$/i, cc:"US", deals:[{tool:"ChatGPT Edu (Wharton)", who:"Wharton students", plan:"chatgpt-plus", partial:true, src:"https://teachustechnology.com/chatgpt-edu-free-campus-wide-access-for-universities/"},
    {tool:"Claude for Education (Wharton)", who:"Wharton MBA, MSQF, PhD and undergrad students", plan:"claude-pro", partial:true, src:"https://www.getaiperks.com/en/ai/claude-universities-list"}]},
  {re:/^Stanford University$/i, cc:"US", deals:[{tool:"Claude for Education", who:"All students, faculty, postdocs and staff since June 30, 2026", plan:"claude-pro", src:"https://www.getaiperks.com/en/ai/claude-universities-list"}]},
  {re:/^University of Chicago$/i, cc:"US", deals:[{tool:"Claude for Education", who:"All eligible students, on request", plan:"claude-pro", src:"https://www.getaiperks.com/en/ai/claude-universities-list"}]},
  {re:/^Yale University$/i, cc:"US", deals:[{tool:"Claude for Education", who:"Faculty and staff; students only if a school or department sponsors them", plan:"claude-pro", partial:true, src:"https://www.getaiperks.com/en/ai/claude-universities-list"}]},
  {re:/^Northeastern University$/i, cc:"US", deals:[{tool:"Claude for Education", who:"Students, faculty and staff across all campuses", plan:"claude-pro", src:"https://www.anthropic.com/news/introducing-claude-for-education"}]},
  {re:/^University of Pittsburgh$/i, cc:"US", deals:[{tool:"Claude for Education", who:"Institution-wide, students since early 2026", plan:"claude-pro", src:"https://bacsich.org/wp-content/uploads/2026/05/global_academic_claude_universities_report_260514-1.pdf"}]},
  {re:/^Syracuse University$/i, cc:"US", deals:[{tool:"Claude for Education", who:"Students, faculty and staff (Claude Code and Cowork on request)", plan:"claude-pro", src:"https://news.syr.edu/2025/09/22/syracuse-university-among-first-universities-to-provide-campuswide-ai-access-to-anthropics-claude-for-education/"}]},
  {re:/^Champlain College$/i, cc:"US", deals:[{tool:"Claude Pro", who:"On-campus and online students, through June 2027", plan:"claude-pro", src:"https://bacsich.org/wp-content/uploads/2026/05/global_academic_claude_universities_report_260514-1.pdf"}]},
  {re:/^Lehigh University$/i, cc:"US", deals:[{tool:"Claude Pro and other AI tools", who:"Faculty and graduate students", plan:"claude-pro", partial:true, src:"https://bacsich.org/wp-content/uploads/2026/05/global_academic_claude_universities_report_260514-1.pdf"}]},
  {re:/^London School of Economics/i, cc:"GB", deals:[{tool:"Claude for Education", who:"All students (pilot; check it is still running)", plan:"claude-pro", partial:true, src:"https://bacsich.org/wp-content/uploads/2026/05/global_academic_claude_universities_report_260514-1.pdf"}]},
  {re:/^Northumbria University$/i, cc:"GB", deals:[{tool:"Claude for Education", who:"Staff and students", plan:"claude-pro", src:"https://bacsich.org/wp-content/uploads/2026/05/global_academic_claude_universities_report_260514-1.pdf"}]},
  {re:/^Australian National University$/i, cc:"AU", deals:[{tool:"Claude for Education", who:"Students in some School of Computing courses", plan:"claude-pro", partial:true, src:"https://bacsich.org/wp-content/uploads/2026/05/global_academic_claude_universities_report_260514-1.pdf"}]},
  {re:/Breda University/i, cc:"NL", deals:[{tool:"Claude for Education", who:"Campus deployment; ask IT whether students are included", plan:"claude-pro", partial:true, src:"https://bacsich.org/wp-content/uploads/2026/05/global_academic_claude_universities_report_260514-1.pdf"}]},
];
function campusFor(name, cc) { const c = CAMPUS.find(x => x.re.test(name || "") && (!cc || x.cc === cc)); return c ? c.deals.filter(d => !d.staff || true) : []; }
// Free plans the student gets through their own school (full student access only).
function campusFree(a) { return campusFor(a.uni, a.uniCC).filter(d => d.plan && !d.staff && !d.partial).map(d => d.plan); }
// Offers open to any verified college student, by country.
function studentOffers(a) {
  const us = a.country === "US", ca = a.country === "CA", o = [];
  const google = PLANS.find(p => p.id === (us ? "google-ai-pro" : "google-ai-plus"));
  if (offerOpen(google.studentUntil, a.today) && !offerExcluded(google, a)) o.push({tool: us ? "Google AI Pro, 12 months free" : "Google AI Plus, 12 months free", who: "College students 18+, verify with school email. Claim by Dec 31, 2026; renews at full price." + (a.country === "XX" && !a.schoolCountry ? " Not offered in Albania, Bolivia, Hong Kong, Macau or Tunisia." : ""), src: "https://blog.google/innovation-and-ai/products/gemini-app/student-offer-google-ai/"});
  if (us || ca) o.push({tool: "$100 in OpenAI Codex credits", who: "University students in the US or Canada, verified through SheerID. Credits last 12 months.", src: "https://www.mooksieai.com/blog/free-ai-subscriptions-for-students"});
  o.push({tool: "GitHub Copilot Student", who: "Verified students through the GitHub Student Developer Pack.", src: "https://education.github.com/pack"});
  o.push({tool: "Claude Pro via a Claude Builder Club", who: "Members of a club at participating campuses; usually 3 months plus API credits.", src: "https://www.mooksieai.com/blog/free-ai-subscriptions-for-students"});
  o.push({tool: "Mistral Le Chat Pro at $5.99/mo", who: "Verified students.", src: "https://mistral.ai/pricing"});
  return o;
}
// Tools any school account may already include, depending on which suite the school uses.
const SCHOOL_SUITE = [
  {tool: "Gemini for Education", who: "Included with Google Workspace for Education. Sign in to gemini.google.com with your school Google account to check."},
  {tool: "Microsoft 365 Copilot Chat", who: "Included for school Microsoft 365 accounts. Sign in at m365.cloud.microsoft with your school email to check."},
];
function searchUnis(q, cc) {
  q = q.trim().toLowerCase(); if (q.length < 2) return [];
  const words = q.split(/\s+/), pre = [], mid = [];
  for (const u of UNI) {
    if (!words.every(w => u.k.includes(w) || (u.d && u.d.startsWith(w)))) continue;
    (u.k.startsWith(q) || u.k.includes(" " + q) || (u.d && u.d.startsWith(q)) ? pre : mid).push(u);
    if (pre.length >= 12) break;
  }
  const score = u => (CAMPUS.some(x => x.re.test(u.n) && x.cc === u.c) ? 0 : 1) + (cc && u.c === cc ? 0 : 0.5);
  return [...pre, ...mid].sort((x, y) => score(x) - score(y)).slice(0, 8);
}
function dealCards(deals, kind) {
  return deals.map(d => `<div class="deal${d.partial || d.staff ? " part" : ""}"><b>${esc(d.tool)}</b><span>${esc(d.who)}</span>${d.src ? `<a href="${esc(d.src)}" target="_blank" rel="noopener">source ↗</a>` : ""}</div>`).join("");
}
