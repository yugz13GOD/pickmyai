// Checks for the chat parser and dated offers. Run: node --test frontend/site.test.js (or: make test)
const test = require("node:test"), assert = require("node:assert"), fs = require("node:fs"), path = require("node:path");
const read = f => fs.readFileSync(path.join(__dirname, f), "utf8");
const {parse, recommend, studentOffers} = new Function("const D = " + read("plans.json") + ";" + read("engine_core.js") + read("parse.js")
  + read("campus.js").replace("__UNIS__", '""') + ";return {parse, recommend, studentOffers};")();
const needs = s => Object.keys(parse(s).needs).sort();

test("country is only set when the message names one", () => {
  for (const [s, c] of [["I'm a student in India", "IN"], ["I can spend $20", ""], ["tell us more", ""], ["I'm in the US", "US"], ["I live in the UK", "GB"],
    ["Indiana University", ""], ["I'm in Milwaukee", ""], ["I moved to the United States", "US"]]) assert.equal(parse(s).country, c, s);
});
test("negated needs and roles are not counted", () => {
  for (const [s, want] of [["I don't code", []], ["I don’t code", []], ["I don't need images, video or voice", []], ["I don't really need coding, I write essays", ["writing"]],
    ["I don't code but I make videos", ["video"]], ["no coding, mostly research", ["web_research"]], ["not only coding but writing too", ["coding", "writing"]],
    ["I don't have much money for coding", ["coding"]], ["I don't know how to code", ["coding"]], ["I never stop coding", ["coding"]]]) assert.deepEqual(needs(s), want, s);
  assert.deepEqual(parse("I don't code").notNeeds, ["coding"]);
  assert.equal(parse("I'm not a developer").profession, "personal");
  assert.equal(parse("I don't mind ads").avoidAds, false);
  assert.equal(parse("no more than $20 for coding").budget, 20);
});
test("Google student offers stop after their last day", () => {
  const a = {budget: 20, profession: "student", country: "US", frequency: "regular", needs: {academic: 3, writing: 2}, campus: [], integrations: [], billing: "monthly", maxSubs: 2, avoidAds: true, isStudent: true, isCollege: true};
  const how = (id, country, today) => recommend({...a, country, today}).scored.find(s => s.p.id === id).how;
  const card = (country, today) => studentOffers({country, today}).some(o => o.tool.startsWith("Google AI"));
  for (const [id, cc] of [["google-ai-pro", "US"], ["google-ai-plus", "IN"]]) {
    assert.equal(how(id, cc, "2026-12-31"), "student"); assert.equal(how(id, cc, "2027-01-01"), "monthly");
    assert.ok(card(cc, "2026-12-31")); assert.ok(!card(cc, "2027-01-01"));
  }
  assert.equal(how("mistral-pro", "US", "2027-01-01"), "student");
});
test("Google AI Plus is not free where Google excludes students", () => {
  const base = {budget: 20, profession: "student", frequency: "regular", needs: {writing: 2}, campus: [], integrations: [], billing: "monthly", maxSubs: 2, avoidAds: true, isStudent: true, isCollege: true, today: "2026-12-21"};
  for (const [country, schoolCountry, free] of [["CA", "", false], ["CA", "CA", false], ["XX", "HK", false], ["XX", "TN", false], ["IN", "IN", true], ["GB", "", true], ["XX", "FR", true]]) {
    const a = {...base, country, schoolCountry}, s = recommend(a).scored.find(x => x.p.id === "google-ai-plus");
    assert.equal(s.price, free ? 0 : 7.99, country + schoolCountry);
    assert.equal(studentOffers(a).some(o => o.tool.startsWith("Google AI")), free, country + schoolCountry);
  }
});
