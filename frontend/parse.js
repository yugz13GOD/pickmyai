const KW = {writing:["write","writing","email","essay","blog","content","summar","translate","resume"],coding:["code","coding","program","developer","software","debug","python","javascript","github","vs code","vscode","cursor","computer science","engineer"],web_research:["research","sources","citation","news","deep research","browse"],academic:["paper","thesis","literature","academic","study","homework","exam","lecture","course"],reasoning:["math","reason","logic","proof","physics"],data_analysis:["data analysis","analytics","analyze","spreadsheet","csv","sql","statistics"],images:["image","picture","photo","art","logo","design","illustrat","thumbnail"],video:["video","youtube","film","animation","reel","tiktok"],voice:["voice","speak","talk","language learning"],documents:["pdf","document","contract","report","slides","presentation"],office:["gmail","google docs","sheets","workspace","word","excel","powerpoint","outlook","office"],agents:["agent","automate","automation","workflow","autonomous"]};
// "I don't code", "not a developer", "no images, video or voice": the words after the negation, up to the end of the thought.
const NEG_STOP = "(?!(?:but|and|just|only|i|i'm|so|mostly|mainly|instead|since|because)\\b)";
const NEGATED = new RegExp("\\b(?:don't|dont|do not|doesn't|won't|never|not|no longer|no)\\b(?!\\s+(?:really\\s+)?(?:only|just|sure|more|less|have|know|mind|stop|done|used|tried|limit|budget|money)\\b)"
  + "(?:\\s+" + NEG_STOP + "[\\w'-]+){1,4}(?:(?:\\s*,\\s*" + NEG_STOP + "[\\w-]+(?:\\s+[\\w-]+)?)*,?\\s+n?or\\s+[\\w-]+)?", "g");
function needsIn(t) {
  const needs = {};
  for (const [k, ws] of Object.entries(KW)) { const h = ws.filter(x => new RegExp("(?<![a-z])" + x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).test(t)).length; if (h) needs[k] = h >= 3 ? 3 : 2; }
  return needs;
}
function parse(text) {
  text = text.replace(/\u2019/g, "'");
  const t = " " + text.toLowerCase() + " ", said = t.replace(NEGATED, " , "), needs = needsIn(said);
  const notNeeds = Object.keys(needsIn((t.match(NEGATED) || []).join(" , "))).filter(k => !needs[k]);
  const a = {needs, notNeeds, budget: 25, frequency: "regular", profession: "personal", education: "", country: "", integrations: [], billing: /annual|yearly/.test(t) ? "annual" : "monthly", maxSubs: /only one|one subscription|single plan/.test(t) ? 1 : 2, avoidAds: !/ads are fine|don'?t mind ads/.test(t), experience: /senior|expert/.test(t) ? "expert" : /beginner|new to/.test(t) ? "beginner" : "intermediate"};
  const m = t.match(/\$\s?(\d{1,4})|(\d{1,4})\s?(?:dollars|usd|bucks)/); if (m) a.budget = +(m[1] || m[2]); else if (/\bfree\b|no money/.test(t)) a.budget = 0; else if (/cheap|tight budget/.test(t)) a.budget = 10;
  if (/all day|every ?day|daily|heavy|hours/.test(t)) a.frequency = "heavy"; if (/non-?stop|unlimited/.test(t)) a.frequency = "extreme"; if (/occasional|sometimes|casual/.test(t)) a.frequency = "light";
  for (const [p, re] of [["student",/student|college|university|homework/],["developer",/developer|software engineer|programmer/],["data_analyst",/data analyst|data scien/],["researcher",/researcher|phd|scientist/],["creator",/creator|youtuber|designer|artist/],["office",/manager|consultant|marketing|sales|business/],["writer",/writer|author|journalist|blogger/]]) if (re.test(said)) { a.profession = p; break; }
  if (a.profession === "student") a.education = /master|graduate/.test(t) ? "grad" : /phd/.test(t) ? "phd" : /high school/.test(t) ? "high_school" : "undergrad";
  for (const [c, re] of [["usa|united states|america","US"],["uk|united kingdom|britain","GB"],["india","IN"],["canada","CA"],["germany","DE"],["australia","AU"]]) if (new RegExp("\\b(?:" + c + ")\\b", "i").test(text)) a.country = re;
  if (!a.country && /\bUS\b|\bU\.S\.|\b(?:in|from) the us\b/.test(text)) a.country = "US";
  for (const [i, re] of [["google",/gmail|google docs|google drive|workspace/],["microsoft",/\bword\b|excel|outlook|microsoft|teams/],["x",/twitter|grok/],["github",/github/],["vscode",/vs ?code/],["jetbrains",/jetbrains|intellij|pycharm/],["cursor",/cursor/],["terminal",/terminal|\bcli\b/],["slack",/slack/]]) if (re.test(said)) a.integrations.push(i);
  return a;
}
