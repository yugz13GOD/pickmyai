from pathlib import Path

from sqlalchemy import select

from app.agents.extractor import heuristic_extract
from app.agents.orchestrator import provider_words, run_research
from app.agents.tools import StaticFetcher, html_to_text
from app.agents.verifier import verify
from app.models import ChangeEvent, Claim, Notification, Plan, PlanVersion, Provider, SavedProfile, Source, User
from app.services.catalog import plan_dict

FIX = Path(__file__).parent / "fixtures"
CLAUDE_URL = "https://claude.com/pricing"


def claude_fetcher():
    return StaticFetcher({CLAUDE_URL: (FIX / "claude_pricing.html").read_text()})


def test_html_to_text_drops_scripts():
    t = html_to_text((FIX / "claude_pricing.html").read_text())
    assert "$999" not in t and "$25 / month" in t


def test_heuristic_extracts_prices(session):
    prov = session.get(Provider, "anthropic")
    known = [plan_dict(p) for p in session.scalars(select(Plan).where(Plan.provider_id == "anthropic"))]
    text = html_to_text((FIX / "claude_pricing.html").read_text())
    got = {e.plan_name: e.monthly_price for e in heuristic_extract(text, known, provider_words(prov))}
    assert got["Claude Pro"] == 25 and got["Claude Max"] == 100 and got["Claude Ultra"] == 200


def test_verifier_rejects_ungrounded_quote(session):
    v = verify(session, field="price", value=15, quote="Pro costs $15", snapshot_text="Pro $25 / month",
               trust=0.95, method="llm", current=20, plan_id="claude-pro", source_id=1)
    assert v.status == "rejected" and not v.checks["grounded"]


def test_verifier_flags_implausible_jump(session):
    v = verify(session, field="price", value=200, quote="Pro $200", snapshot_text="Pro $200 / month",
               trust=0.95, method="llm", current=20, plan_id="claude-pro", source_id=1)
    assert v.status == "pending_review" and v.checks["plausible_change"] is False


def test_end_to_end_price_change_history_and_notification(session):
    # a user whose best match is Claude Pro at $20 today
    user = User(email="a@b.co", token_hash="x" * 64)
    session.add(user)
    session.flush()
    from app.services.notifications import evaluate_profiles
    answers = {"budget": 20, "profession": "writer", "max_subscriptions": 1,
               "needs": {"writing": 3, "documents": 3, "reasoning": 3, "coding": 2}}
    session.add(SavedProfile(user_id=user.id, name="writing", answers=answers))
    session.commit()
    evaluate_profiles(session)
    prof = session.scalar(select(SavedProfile))
    assert prof.last_top_key == "plan:claude-pro"

    src = session.scalar(select(Source).where(Source.url == CLAUDE_URL))
    run = run_research(session, source_ids=[src.id], fetcher=claude_fetcher())
    assert run.status == "succeeded", run.error
    assert run.stats["applied"] == 1 and run.stats["confirmed"] >= 2

    pro = session.get(Plan, "claude-pro")
    assert pro.price == 25
    ev = session.scalar(select(ChangeEvent).where(ChangeEvent.plan_id == "claude-pro"))
    assert "$20/mo -> $25/mo" in ev.summary
    assert session.scalar(select(PlanVersion).where(PlanVersion.plan_id == "claude-pro", PlanVersion.reason == "research"))
    claim = session.scalar(select(Claim).where(Claim.plan_id == "claude-pro", Claim.status == "applied"))
    assert claim.checks["grounded"] and claim.confidence >= 0.75 and "$25" in claim.quote

    # Claude Pro is now over budget -> the user gets told about a new best match
    notes = list(session.scalars(select(Notification)))
    assert len(notes) == 1 and "claude-pro" in notes[0].payload["previous"]
    assert "Claude Pro monthly price" in notes[0].body

    # second run: identical page -> nothing re-extracted
    run2 = run_research(session, source_ids=[src.id], fetcher=claude_fetcher())
    assert run2.stats["unchanged_pages"] == 1 and run2.stats["claims"] == 0


def test_failed_fetch_is_recorded_not_raised(session):
    src = session.scalar(select(Source).where(Source.url == CLAUDE_URL))
    run = run_research(session, source_ids=[src.id], fetcher=StaticFetcher({}))
    assert run.status == "succeeded" and run.stats["failed"] == 1
    assert session.get(Source, src.id).last_status == "HTTP 404"


class FakeLLM:
    mode = "claude"

    def __init__(self, plans):
        self.plans = plans

    def json(self, system, prompt, schema, max_tokens=8000):
        if "plans" in schema["properties"]:
            return {"plans": self.plans}
        return None

    def text(self, system, messages, max_tokens=4000):
        return "Claude Pro fits best [1]."

    def tool_loop(self, *a, **k):
        return {"ok": False, "reason": "not used", "transcript": []}


def test_llm_extraction_new_plan_and_hallucination_guard(session):
    llm = FakeLLM([
        {"plan_name": "Claude Pro", "monthly_price_usd": 25, "annual_monthly_price_usd": None,
         "quote": "Pro $25 / month billed monthly", "features": [], "usage_limits": ""},
        {"plan_name": "Claude Lite", "monthly_price_usd": 10, "annual_monthly_price_usd": None,
         "quote": "Lite $10 / month", "features": ["More usage than Free"], "usage_limits": ""},
        # hallucinated: quote not on the page
        {"plan_name": "Claude Max", "monthly_price_usd": 90, "annual_monthly_price_usd": None,
         "quote": "Max now only $90", "features": [], "usage_limits": ""},
        {"plan_name": "Claude Team", "monthly_price_usd": 30, "annual_monthly_price_usd": None,
         "quote": "Team $30 per seat", "features": [], "usage_limits": ""},
    ])
    src = session.scalar(select(Source).where(Source.url == CLAUDE_URL))
    run = run_research(session, source_ids=[src.id], fetcher=claude_fetcher(), llm=llm)
    assert run.status == "succeeded", run.error
    assert session.get(Plan, "claude-pro").price == 25
    assert session.get(Plan, "claude-max").price == 100          # hallucinated $90 rejected
    rej = session.scalar(select(Claim).where(Claim.plan_name == "Claude Max"))
    assert rej.status == "rejected"
    lite = session.scalar(select(Claim).where(Claim.field == "new_plan"))
    assert lite.plan_name == "Claude Lite" and lite.status == "pending_review"
    assert session.scalar(select(Claim).where(Claim.plan_name == "Claude Team")) is None   # team plans skipped


def _extract_real(session, provider, fixture):
    prov = session.get(Provider, provider)
    known = [plan_dict(p) for p in session.scalars(select(Plan).where(Plan.provider_id == provider))]
    text = (FIX / fixture).read_text()
    return {e.plan_name: (e.monthly_price, e.annual_monthly_price) for e in heuristic_extract(text, known, provider_words(prov))}


def test_real_claude_page_annual_vs_monthly(session):
    # Captured 2026-12-18: "$17 Per month with annual subscription discount ($200 billed up front). $20 if billed monthly."
    got = _extract_real(session, "anthropic", "real_claude_pricing.txt")
    assert got["Claude Pro"] == (20.0, 16.67)
    assert got["Claude Max"][0] == 100 and got["Claude Ultra"][0] == 200


def test_real_m365_page_ignores_intro_offers(session):
    got = _extract_real(session, "microsoft", "real_m365_pricing.txt")
    assert got["Microsoft 365 Personal"][0] == 9.99
    assert got["Microsoft 365 Premium"][0] == 19.99
    assert got["Microsoft 365 Pro"][0] == 99.99


def test_real_help_article_does_not_misattribute(session):
    got = _extract_real(session, "anthropic", "real_claude_ultra_help.txt")
    assert "Claude Pro" not in got and got["Claude Ultra"][0] == 200


def test_real_pages_produce_no_false_changes(session):
    pages = {"https://claude.com/pricing": (FIX / "real_claude_pricing.txt").read_text(),
             "https://www.microsoft.com/en-us/microsoft-365-copilot/pricing/individuals": (FIX / "real_m365_pricing.txt").read_text()}
    srcs = [x.id for x in session.scalars(select(Source).where(Source.url.in_(pages)))]
    run = run_research(session, source_ids=srcs, fetcher=StaticFetcher(pages))
    assert run.stats["applied"] == 0, [c.plan_name for c in session.scalars(select(Claim).where(Claim.status == "applied"))]
    assert run.stats["confirmed"] >= 5


def test_real_claude_annual_price_confirmed(session):
    pages = {"https://claude.com/pricing": (FIX / "real_claude_pricing.txt").read_text()}
    src = session.scalar(select(Source).where(Source.url == "https://claude.com/pricing"))
    run_research(session, source_ids=[src.id], fetcher=StaticFetcher(pages))
    c = session.scalar(select(Claim).where(Claim.plan_id == "claude-pro", Claim.field == "annual_price"))
    assert c.status == "unchanged" and c.checks["number_in_quote"]
