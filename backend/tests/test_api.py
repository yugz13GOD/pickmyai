from pathlib import Path

from sqlalchemy import select

from app.agents.tools import StaticFetcher
from app.models import Source

ADMIN = {"X-Admin-Token": "test-admin"}
FIX = Path(__file__).parent / "fixtures"


def test_health_and_catalog(client):
    h = client.get("/api/v1/health").json()
    assert h["status"] == "ok" and h["plans"] >= 37 and h["llm_mode"] == "offline"
    plans = client.get("/api/v1/plans", params={"max_price": 10}).json()
    assert plans and all(p["price"] <= 10 for p in plans)
    assert client.get("/api/v1/plans/claude-pro").json()["history"]
    assert client.get("/api/v1/plans/nope").status_code == 404
    assert any("cursor" in p["aliases"] for p in client.get("/api/v1/providers").json())


def test_recommend_and_optimize(client):
    a = {"budget": 30, "profession": "developer", "needs": {"coding": 3, "images": 2}, "max_subscriptions": 2}
    r = client.post("/api/v1/recommend", json=a).json()
    assert r["top"]["price"] <= 30 and r["summary"]
    o = client.post("/api/v1/optimize", json={"answers": a, "max_subscriptions": 3}).json()
    assert o["best_single"] and all(c["price"] <= 30 for c in o["combos"])
    bad = client.post("/api/v1/recommend", json={"budget": -5})
    assert bad.status_code == 422


def test_compare(client):
    r = client.get("/api/v1/compare", params={"ids": "claude-pro,chatgpt-plus"}).json()
    assert len(r["plans"]) == 2 and "coding" in r["best_per_capability"]
    p = client.post("/api/v1/compare/personal", json={"ids": ["claude-pro", "chatgpt-plus"],
                                                       "answers": {"needs": {"images": 3}}}).json()
    assert p["rows"][0]["plan"]["id"] == "chatgpt-plus"   # Claude has no image generation


def test_chat_offline_has_citations(client):
    r = client.post("/api/v1/chat", json={"message": "I code daily, $20 budget. Claude Pro vs ChatGPT Plus?"}).json()
    assert r["mode"] == "offline" and r["citations"]
    assert "Claude Pro" in r["answer"] and "ChatGPT Plus" in r["answer"]


def test_models_are_separate_from_plans(client):
    models = client.get("/api/v1/models", params={"kind": "model"}).json()
    assert any(b["benchmark"] == "arena-webdev" for m in models for b in m["benchmarks"])
    agents = client.get("/api/v1/models", params={"kind": "agent"}).json()
    assert agents and all(a["kind"] == "agent" for a in agents)


def test_admin_required(client):
    assert client.post("/api/v1/agent/runs", json={}).status_code == 403
    assert client.post("/api/v1/claims/1/approve").status_code == 403


def test_full_alert_flow_via_api(client, session, monkeypatch):
    tok = client.post("/api/v1/users", json={"email": "dev@example.com"}).json()["token"]
    auth = {"Authorization": f"Bearer {tok}"}
    assert client.get("/api/v1/me/profiles").status_code == 401
    a = {"budget": 20, "profession": "writer", "max_subscriptions": 1,
         "needs": {"writing": 3, "documents": 3, "reasoning": 3, "coding": 2}}
    prof = client.post("/api/v1/me/profiles", json={"answers": a}, headers=auth).json()
    assert prof["current_best"] == "plan:claude-pro"

    import app.agents.orchestrator as orch
    page = (FIX / "claude_pricing.html").read_text()
    monkeypatch.setattr(orch, "HttpFetcher", lambda: StaticFetcher({"https://claude.com/pricing": page}))
    src = session.scalar(select(Source).where(Source.url == "https://claude.com/pricing"))
    run = client.post("/api/v1/agent/runs?wait=true", json={"source_ids": [src.id]}, headers=ADMIN).json()
    assert run["status"] == "succeeded" and run["stats"]["applied"] == 1
    assert any(s["agent"] == "verifier" for s in run["steps"])
    notes = client.get("/api/v1/me/notifications", headers=auth).json()
    assert len(notes) == 1 and not notes[0]["read"]
    assert client.post(f"/api/v1/me/notifications/{notes[0]['id']}/read", headers=auth).json()["ok"]
    changes = client.get("/api/v1/changes").json()
    assert changes[0]["plan_id"] == "claude-pro"
    d = client.get("/api/v1/dashboard").json()
    assert d["last_run"]["id"] == run["id"]


def test_ui_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "PickMyAI" in r.text
    assert 'id="fiber"' in r.text  # the current site, not the classic UI
    assert client.get("/classic").status_code == 200
    assert client.get("/static/app.js").status_code == 200
