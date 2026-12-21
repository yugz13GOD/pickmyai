"""REST API, versioned under /api/v1."""
from __future__ import annotations

import hashlib
import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import __version__
from ..agents.advisor import chat, extract_answers
from ..agents.llm import get_llm
from ..agents.orchestrator import apply_change, create_plan_from_claim, run_research
from ..config import settings
from ..db import get_session, session_scope
from ..models import (
    AgentRun,
    AIModel,
    Benchmark,
    Claim,
    Notification,
    Plan,
    Provider,
    SavedProfile,
    Snapshot,
    Source,
    User,
    utcnow,
)
from ..services.catalog import CAPABILITIES, active_plans, best_models_by_provider, plan_dict, plan_history, recent_changes
from ..services.notifications import evaluate_profiles
from ..services.profile import Answers, to_weights
from ..services.recommender import optimise, recommend, score_plan

router = APIRouter(prefix="/api/v1")


# ------------------------------------------------------------------ auth helpers
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(authorization: str = Header(""), s: Session = Depends(get_session)) -> User:
    token = authorization.removeprefix("Bearer ").strip()
    user = s.scalar(select(User).where(User.token_hash == _hash(token))) if token else None
    if user is None:
        raise HTTPException(401, "Missing or invalid bearer token")
    return user


def require_admin(x_admin_token: str = Header("")) -> None:
    if not secrets.compare_digest(x_admin_token, settings.admin_token):
        raise HTTPException(403, "Admin token required (X-Admin-Token header)")


# ------------------------------------------------------------------ meta
@router.get("/health")
def health(s: Session = Depends(get_session)):
    return {"status": "ok", "version": __version__, "llm_mode": get_llm().mode,
            "plans": s.scalar(select(func.count(Plan.id))), "time": utcnow().isoformat() + "Z"}


@router.get("/meta")
def meta():
    return {"capabilities": CAPABILITIES,
            "professions": ["student", "developer", "data_analyst", "researcher", "creator", "office", "writer", "personal"],
            "needs": list(Answers().needs.model_dump().keys()),
            "integrations": ["google", "microsoft", "x", "github", "vscode", "jetbrains", "terminal", "slack", "cursor", "browser"],
            "frequencies": ["light", "regular", "heavy", "extreme"]}


# ------------------------------------------------------------------ catalog
@router.get("/providers")
def providers(s: Session = Depends(get_session)):
    return [{"id": p.id, "name": p.name, "maker": p.maker, "url": p.url, "aliases": p.aliases,
             "plans": len([x for x in p.plans if x.active])} for p in s.scalars(select(Provider).order_by(Provider.id))]


@router.get("/plans")
def plans(provider: str | None = None, max_price: float | None = None, capability: str | None = None,
          min_rating: int = 0, s: Session = Depends(get_session)):
    out = [plan_dict(p) for p in active_plans(s)]
    if provider:
        out = [p for p in out if p["provider_id"] == provider]
    if max_price is not None:
        out = [p for p in out if p["price"] <= max_price]
    if capability:
        out = [p for p in out if p["caps"].get(capability, 0) >= min_rating]
        out.sort(key=lambda p: -p["caps"].get(capability, 0))
    return out


@router.get("/plans/{plan_id}")
def plan_detail(plan_id: str, s: Session = Depends(get_session)):
    p = s.get(Plan, plan_id)
    if p is None:
        raise HTTPException(404, "Plan not found")
    claims = s.scalars(select(Claim).where(Claim.plan_id == plan_id).order_by(Claim.created_at.desc()).limit(20))
    return {**plan_dict(p), "history": plan_history(s, plan_id),
            "claims": [_claim(c, s) for c in claims],
            "provider_models": best_models_by_provider(s).get(p.provider_id, {})}


@router.get("/compare")
def compare(ids: str = Query(..., description="Comma-separated plan ids (2-4)"), s: Session = Depends(get_session)):
    wanted = [i.strip() for i in ids.split(",") if i.strip()][:4]
    found = {p.id: p for p in s.scalars(select(Plan).where(Plan.id.in_(wanted)))}
    missing = [i for i in wanted if i not in found]
    if missing:
        raise HTTPException(404, f"Unknown plan ids: {', '.join(missing)}")
    models = best_models_by_provider(s)
    rows = [plan_dict(found[i]) for i in wanted]
    winners = {c["id"]: max(rows, key=lambda r: r["caps"].get(c["id"], 0))["id"] for c in CAPABILITIES}
    return {"plans": rows, "capabilities": CAPABILITIES, "best_per_capability": winners,
            "provider_models": {r["provider_id"]: models.get(r["provider_id"], {}) for r in rows},
            "history": {i: plan_history(s, i) for i in wanted}}


class CompareForMe(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=4)
    answers: Answers


@router.post("/compare/personal")
def compare_personal(body: CompareForMe, s: Session = Depends(get_session)):
    w = to_weights(body.answers)
    rows = []
    for pid in body.ids:
        p = s.get(Plan, pid)
        if p is None:
            raise HTTPException(404, f"Unknown plan id: {pid}")
        rows.append(score_plan(plan_dict(p), body.answers, w))
    return {"weights": w, "rows": sorted(rows, key=lambda r: -r["rank"])}


@router.get("/models")
def models(kind: str | None = Query(None, pattern="^(model|agent)$"), s: Session = Depends(get_session)):
    q = select(AIModel)
    if kind:
        q = q.where(AIModel.kind == kind)
    out = []
    for m in s.scalars(q):
        out.append({"id": m.id, "name": m.name, "kind": m.kind, "provider_id": m.provider_id,
                    "organization": m.organization, "description": m.description,
                    "benchmarks": [{"benchmark": b.benchmark, "dimension": b.dimension, "scope": b.scope,
                                    "value": b.value, "unit": b.unit, "rank": b.rank, "measured_on": b.measured_on,
                                    "source_url": b.source_url, "confidence": b.confidence}
                                   for b in sorted(m.benchmarks, key=lambda b: b.measured_on, reverse=True)]})
    out.sort(key=lambda m: (m["kind"], -max([b["value"] for b in m["benchmarks"]] or [0])))
    return out


@router.get("/benchmarks")
def benchmarks(benchmark: str | None = None, s: Session = Depends(get_session)):
    q = select(Benchmark).order_by(Benchmark.benchmark, Benchmark.rank)
    if benchmark:
        q = q.where(Benchmark.benchmark == benchmark)
    return [{"model": b.model.name, "model_id": b.model_id, "provider_id": b.model.provider_id,
             "benchmark": b.benchmark, "dimension": b.dimension, "scope": b.scope, "value": b.value, "rank": b.rank,
             "measured_on": b.measured_on, "source_url": b.source_url} for b in s.scalars(q)]


# ------------------------------------------------------------------ recommendations
class ParseBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/profile/parse")
def parse_profile(body: ParseBody):
    answers, mode = extract_answers(body.text)
    return {"answers": answers.model_dump(), "weights": to_weights(answers), "mode": mode}


@router.post("/recommend")
def do_recommend(answers: Answers, s: Session = Depends(get_session)):
    return recommend([plan_dict(p) for p in active_plans(s)], answers, best_models_by_provider(s))


class OptimiseBody(BaseModel):
    answers: Answers
    max_subscriptions: int = Field(3, ge=2, le=3)


@router.post("/optimize")
def do_optimise(body: OptimiseBody, s: Session = Depends(get_session)):
    a = body.answers
    w = to_weights(a)
    scored = [score_plan(plan_dict(p), a, w) for p in active_plans(s) if not (a.avoid_ads and p.ads)]
    scored.sort(key=lambda x: -x["rank"])
    best_single = next((x for x in scored if x["price"] <= a.budget + 1e-9), None)
    combos = optimise(scored, w, a, a.budget, body.max_subscriptions)
    free = [x for x in scored if x["price"] == 0][:3]
    return {"budget": a.budget, "best_single": best_single, "combos": combos, "best_free": free,
            "note": "Combos take the strongest plan for each need; prices are summed effective monthly prices."}


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    answers: Answers | None = None
    history: list[dict] = Field(default_factory=list, max_length=20)


@router.post("/chat")
def do_chat(body: ChatBody, s: Session = Depends(get_session)):
    return chat(s, body.message, body.answers, body.history)


# ------------------------------------------------------------------ monitoring & provenance
@router.get("/changes")
def changes(limit: int = Query(100, le=500), s: Session = Depends(get_session)):
    return recent_changes(s, limit)


@router.get("/sources")
def sources(s: Session = Depends(get_session)):
    return [{"id": x.id, "url": x.url, "title": x.title, "kind": x.kind, "provider_id": x.provider_id,
             "trust": x.trust, "enabled": x.enabled, "check_interval_hours": x.check_interval_hours,
             "last_checked_at": x.last_checked_at.isoformat() + "Z" if x.last_checked_at else None,
             "last_status": x.last_status,
             "snapshots": s.scalar(select(func.count(Snapshot.id)).where(Snapshot.source_id == x.id))}
            for x in s.scalars(select(Source).order_by(Source.id))]


class SourceBody(BaseModel):
    url: str = Field(pattern=r"^https://")
    title: str
    kind: str = Field("official_pricing", pattern="^(official_pricing|docs|release_notes|benchmark|third_party)$")
    provider_id: str | None = None
    trust: float = Field(0.8, ge=0, le=1)
    check_interval_hours: int = Field(24, ge=1, le=24 * 30)


@router.post("/sources", dependencies=[Depends(require_admin)], status_code=201)
def add_source(body: SourceBody, s: Session = Depends(get_session)):
    if s.scalar(select(Source).where(Source.url == body.url)):
        raise HTTPException(409, "Source already tracked")
    src = Source(**body.model_dump())
    s.add(src)
    s.commit()
    return {"id": src.id}


def _claim(c: Claim, s: Session) -> dict:
    src = s.get(Source, c.source_id) if c.source_id else None
    return {"id": c.id, "plan_id": c.plan_id, "plan_name": c.plan_name, "provider_id": c.provider_id,
            "field": c.field, "value": c.value.get("v"), "quote": c.quote, "method": c.method,
            "confidence": c.confidence, "checks": c.checks, "status": c.status, "run_id": c.run_id,
            "source": {"url": src.url, "title": src.title} if src else None,
            "verified_at": c.verified_at.isoformat() + "Z" if c.verified_at else None}


@router.get("/claims")
def claims(status: str | None = None, limit: int = Query(100, le=500), s: Session = Depends(get_session)):
    q = select(Claim).order_by(Claim.created_at.desc()).limit(limit)
    if status:
        q = q.where(Claim.status == status)
    return [_claim(c, s) for c in s.scalars(q)]


@router.post("/claims/{claim_id}/approve", dependencies=[Depends(require_admin)])
def approve(claim_id: int, s: Session = Depends(get_session)):
    c = s.get(Claim, claim_id)
    if c is None or c.status != "pending_review":
        raise HTTPException(404, "No pending claim with that id")
    if c.field == "new_plan":
        plan = create_plan_from_claim(s, c)
    else:
        plan = s.get(Plan, c.plan_id)
        apply_change(s, plan, c.field, c.value["v"], c, c.run_id, "approved by reviewer")
        c.status = "applied"
    s.commit()
    evaluate_profiles(s)
    return {"status": "applied", "plan_id": plan.id}


@router.post("/claims/{claim_id}/reject", dependencies=[Depends(require_admin)])
def reject(claim_id: int, s: Session = Depends(get_session)):
    c = s.get(Claim, claim_id)
    if c is None or c.status != "pending_review":
        raise HTTPException(404, "No pending claim with that id")
    c.status = "rejected"
    s.commit()
    return {"status": "rejected"}


class RunBody(BaseModel):
    source_ids: list[int] | None = None
    provider_ids: list[str] | None = None
    only_due: bool = False
    discover: bool = False


def _bg_run(body: RunBody) -> None:
    with session_scope() as s:
        run_research(s, source_ids=body.source_ids, provider_ids=body.provider_ids, only_due=body.only_due,
                     discover=body.discover, trigger="api")


@router.post("/agent/runs", dependencies=[Depends(require_admin)], status_code=202)
def start_run(body: RunBody, background: BackgroundTasks, wait: bool = False, s: Session = Depends(get_session)):
    if wait:
        run = run_research(s, source_ids=body.source_ids, provider_ids=body.provider_ids, only_due=body.only_due,
                           discover=body.discover, trigger="api")
        return _run(run, steps=True)
    background.add_task(_bg_run, body)
    return {"status": "queued"}


def _run(r: AgentRun, steps: bool = False) -> dict:
    d = {"id": r.id, "trigger": r.trigger, "status": r.status, "llm_mode": r.llm_mode, "stats": r.stats,
         "error": r.error, "started_at": r.started_at.isoformat() + "Z",
         "finished_at": r.finished_at.isoformat() + "Z" if r.finished_at else None}
    if steps:
        d["steps"] = [{"agent": st.agent, "action": st.action, "ok": st.ok, "ms": st.duration_ms, "detail": st.detail}
                      for st in r.steps]
    return d


@router.get("/agent/runs")
def runs(limit: int = Query(20, le=100), s: Session = Depends(get_session)):
    return [_run(r) for r in s.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(limit))]


@router.get("/agent/runs/{run_id}")
def run_detail(run_id: int, s: Session = Depends(get_session)):
    r = s.get(AgentRun, run_id)
    if r is None:
        raise HTTPException(404, "Run not found")
    return _run(r, steps=True)


@router.get("/dashboard")
def dashboard(s: Session = Depends(get_session)):
    plans_ = active_plans(s)
    stale = [p.id for p in plans_ if plan_dict(p)["confidence"] < 0.5]
    last = s.scalar(select(AgentRun).order_by(AgentRun.id.desc()).limit(1))
    return {"plans": len(plans_), "providers": s.scalar(select(func.count(Provider.id))),
            "models": s.scalar(select(func.count(AIModel.id)).where(AIModel.kind == "model")),
            "agents": s.scalar(select(func.count(AIModel.id)).where(AIModel.kind == "agent")),
            "sources": s.scalar(select(func.count(Source.id))),
            "pending_review": s.scalar(select(func.count(Claim.id)).where(Claim.status == "pending_review")),
            "stale_plans": stale, "recent_changes": recent_changes(s, 10),
            "last_run": _run(last) if last else None, "llm_mode": get_llm().mode}


# ------------------------------------------------------------------ users, saved profiles, notifications
class SignupBody(BaseModel):
    email: EmailStr
    webhook_url: str | None = Field(None, pattern=r"^https://")


@router.post("/users", status_code=201)
def signup(body: SignupBody, s: Session = Depends(get_session)):
    if s.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "Email already registered")
    token = secrets.token_urlsafe(32)
    s.add(User(email=body.email.lower(), token_hash=_hash(token), webhook_url=body.webhook_url))
    s.commit()
    return {"token": token, "note": "Store this token; it is shown once. Send it as 'Authorization: Bearer <token>'."}


class ProfileBody(BaseModel):
    name: str = Field("My needs", max_length=128)
    answers: Answers
    notify: bool = True


def _profile(p: SavedProfile) -> dict:
    return {"id": p.id, "name": p.name, "answers": p.answers, "notify": p.notify, "current_best": p.last_top_key,
            "current_score": p.last_top_score,
            "last_evaluated_at": p.last_evaluated_at.isoformat() + "Z" if p.last_evaluated_at else None}


@router.get("/me/profiles")
def my_profiles(user: User = Depends(current_user), s: Session = Depends(get_session)):
    return [_profile(p) for p in s.scalars(select(SavedProfile).where(SavedProfile.user_id == user.id))]


@router.post("/me/profiles", status_code=201)
def save_profile(body: ProfileBody, user: User = Depends(current_user), s: Session = Depends(get_session)):
    p = SavedProfile(user_id=user.id, name=body.name, answers=body.answers.model_dump(), notify=body.notify)
    s.add(p)
    s.commit()
    evaluate_profiles(s, only_user=user.id)   # records the baseline best match
    s.refresh(p)
    return _profile(p)


@router.delete("/me/profiles/{pid}", status_code=204)
def delete_profile(pid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    p = s.get(SavedProfile, pid)
    if p is None or p.user_id != user.id:
        raise HTTPException(404, "Profile not found")
    for n in s.scalars(select(Notification).where(Notification.profile_id == pid)):
        n.profile_id = None
    s.delete(p)
    s.commit()


@router.get("/me/notifications")
def my_notifications(unread: bool = False, user: User = Depends(current_user), s: Session = Depends(get_session)):
    q = select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc())
    if unread:
        q = q.where(Notification.read.is_(False))
    return [{"id": n.id, "title": n.title, "body": n.body, "payload": n.payload, "read": n.read,
             "delivered_via": n.delivered_via, "created_at": n.created_at.isoformat() + "Z"} for n in s.scalars(q)]


@router.post("/me/notifications/{nid}/read")
def mark_read(nid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    n = s.get(Notification, nid)
    if n is None or n.user_id != user.id:
        raise HTTPException(404, "Notification not found")
    n.read = True
    s.commit()
    return {"ok": True}


