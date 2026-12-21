from app.services.catalog import active_plans, plan_dict
from app.services.profile import Answers, Needs, parse_text, to_weights
from app.services.recommender import effective_price, recommend


def plans(session):
    return [plan_dict(p) for p in active_plans(session)]


def test_developer_gets_coding_plan(session):
    a = Answers(budget=25, profession="developer", needs=Needs(coding=3, agents=2), frequency="heavy",
                max_subscriptions=1)
    r = recommend(plans(session), a)
    assert r["top"]["plan"]["caps"]["coding"] >= 8
    assert r["top"]["price"] <= 25
    assert all(p["price"] <= 25 for p in r["picks"])


def test_zero_budget_only_free(session):
    r = recommend(plans(session), Answers(budget=0, needs=Needs(writing=2)))
    assert r["top"]["price"] == 0
    assert all(c["price"] == 0 for c in r["combos"])


def test_us_college_student_gets_free_google_ai_pro(session):
    a = Answers(budget=0, profession="student", education_level="undergrad", country="US",
                needs=Needs(academic=3, writing=2, web_research=2))
    pro = next(p for p in plans(session) if p["id"] == "google-ai-pro")
    assert effective_price(pro, a) == (0.0, "student")
    plus = next(p for p in plans(session) if p["id"] == "google-ai-plus")
    assert effective_price(plus, a)[1] != "student"          # non-US offer only
    hs = Answers(profession="student", education_level="high_school", country="US")
    assert effective_price(pro, hs)[1] != "student"           # college-only deal


def test_uk_student_gets_ai_plus_offer(session):
    a = Answers(profession="student", education_level="undergrad", country="GB")
    plus = next(p for p in plans(session) if p["id"] == "google-ai-plus")
    assert effective_price(plus, a) == (0.0, "student")


def test_creator_combo_beats_single(session):
    a = Answers(budget=40, profession="creator", needs=Needs(images=3, video=3, writing=3, coding=3),
                max_subscriptions=2)
    r = recommend(plans(session), a)
    assert r["combos"], "expected cost-optimised combos"
    c = r["combos"][0]
    assert c["price"] <= 40 and len(c["plans"]) == 2
    assert c["match"] >= r["top"]["match"]


def test_three_way_optimiser_respects_budget(session):
    a = Answers(budget=30, needs=Needs(coding=3, images=3, web_research=3), max_subscriptions=3)
    r = recommend(plans(session), a)
    for c in r["combos"]:
        assert c["price"] <= 30
        providers = {next(p for p in plans(session) if p["id"] == pid)["provider_id"] for pid in c["plans"]}
        assert len(providers) == len(c["plans"])


def test_ads_filtered(session):
    r = recommend(plans(session), Answers(budget=10, avoid_ads=True))
    assert not any(x["plan"]["ads"] for x in r["picks"])


def test_explanations_present(session):
    r = recommend(plans(session), Answers(budget=20, profession="developer"))
    assert r["top"]["pros"]
    for alt in r["picks"][1:]:
        assert "match than" in alt["vs_top"]


def test_profession_priors_and_parse():
    a = parse_text("I'm a software engineer, I code all day in VS Code and use GitHub, budget $40")
    assert a.profession == "developer" and a.budget == 40 and a.frequency == "heavy"
    assert {"vscode", "github"} <= set(a.integrations)
    assert to_weights(a)["coding"] == 3
    s = parse_text("college student, need help with homework and papers, free only")
    assert s.profession == "student" and s.budget == 0 and s.is_student


def test_every_profession_budget_returns_result(session):
    ps = plans(session)
    for prof in ["student", "developer", "data_analyst", "researcher", "creator", "office", "writer", "personal"]:
        for budget in (0, 10, 20, 50, 200):
            r = recommend(ps, Answers(profession=prof, budget=budget))
            assert r["top"] is not None, (prof, budget)
