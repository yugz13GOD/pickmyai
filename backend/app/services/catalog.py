"""Catalog: seeding, serialization and query helpers."""
from __future__ import annotations

import json
import math
import re
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AIModel, Benchmark, ChangeEvent, Plan, PlanVersion, Provider, Source, utcnow

SEED_DIR = Path(__file__).resolve().parent.parent / "seed"
CAPABILITIES = json.loads((SEED_DIR / "catalog.json").read_text())["capabilities"]
CAP_IDS = [c["id"] for c in CAPABILITIES]
PLAN_FIELDS = ["name", "price", "annual_price", "student_price", "student_note", "student_scope", "headroom",
               "caps", "integrations", "ecosystem", "ads", "extras", "best_for", "note", "usage_limits", "active"]


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:90]


def plan_dict(p: Plan, *, effective_confidence: bool = True) -> dict:
    return {
        "id": p.id, "provider_id": p.provider_id, "provider": p.provider.name if p.provider else p.provider_id,
        "name": p.name, "price": p.price, "annual_price": p.annual_price,
        "student_price": p.student_price, "student_note": p.student_note, "student_scope": p.student_scope,
        "headroom": p.headroom, "caps": p.caps, "integrations": p.integrations, "ecosystem": p.ecosystem,
        "ads": p.ads, "extras": p.extras, "best_for": p.best_for, "note": p.note, "usage_limits": p.usage_limits,
        "active": p.active, "source_url": p.source_url,
        "verified_at": p.verified_at.isoformat() + "Z" if p.verified_at else None,
        "confidence": round(effective(p) if effective_confidence else p.confidence, 3),
    }


def effective(p: Plan, now: datetime | None = None) -> float:
    """Confidence decays with age: half-life of ~60 days since last verification."""
    if not p.verified_at:
        return p.confidence * 0.5
    age = max(0.0, ((now or utcnow()) - p.verified_at).total_seconds() / 86400)
    return p.confidence * math.pow(0.5, age / 60.0)


def plan_snapshot(p: Plan) -> dict:
    return {f: getattr(p, f) for f in PLAN_FIELDS}


def seed(session: Session, *, force: bool = False) -> dict:
    """Load the curated baseline catalog. Idempotent: existing rows are kept unless force=True."""
    data = json.loads((SEED_DIR / "catalog.json").read_text())
    verified = datetime.fromisoformat(data["verified"])
    counts = {"providers": 0, "plans": 0, "sources": 0, "models": 0, "benchmarks": 0}
    for pid, pv in data["providers"].items():
        prov = session.get(Provider, pid)
        if prov is None:
            prov = Provider(id=pid)
            session.add(prov)
            counts["providers"] += 1
        elif not force:
            continue
        prov.name, prov.maker, prov.url, prov.color = pv["name"], pv["maker"], pv["url"], pv.get("color", "#666")
        prov.aliases = pv.get("aliases", [])
    session.flush()
    for raw in data["plans"]:
        plan = session.get(Plan, raw["id"])
        if plan is not None and not force:
            continue
        new = plan is None
        plan = plan or Plan(id=raw["id"])
        plan.provider_id = raw["provider"]
        plan.name, plan.price = raw["name"], float(raw["price"])
        plan.annual_price = raw.get("annual")
        plan.student_price = raw.get("student")
        plan.student_note = raw.get("studentNote", "")
        plan.student_scope = raw.get("studentScope", "") or ("any" if raw.get("student") is not None else "")
        plan.headroom = int(raw["head"])
        plan.caps = raw["caps"]
        plan.integrations = raw.get("integrations", [])
        plan.ecosystem = raw.get("eco")
        plan.ads = bool(raw.get("ads"))
        plan.extras, plan.best_for, plan.note = raw.get("extras", ""), raw.get("best", ""), raw.get("note", "")
        plan.verified_at, plan.confidence = verified, 0.85
        plan.source_url = data["providers"][raw["provider"]]["url"]
        plan.active = True
        if new:
            session.add(plan)
            counts["plans"] += 1
        session.flush()
        session.add(PlanVersion(plan_id=plan.id, snapshot=plan_snapshot(plan), changed_fields=[], reason="seed",
                                created_at=verified))
    for s in json.loads((SEED_DIR / "sources.json").read_text()):
        if session.scalar(select(Source).where(Source.url == s["url"])) is None:
            interval = 168 if s["kind"] in ("docs", "third_party") else 24
            session.add(Source(url=s["url"], title=s["title"], kind=s["kind"], provider_id=s.get("provider"),
                               trust=s.get("trust", 0.95 if s["kind"] == "official_pricing" else 0.85),
                               check_interval_hours=interval))
            counts["sources"] += 1
    bench = json.loads((SEED_DIR / "benchmarks.json").read_text())
    org_to_provider = {"OpenAI": "openai", "Google": "google", "Anthropic": "anthropic", "Microsoft": "microsoft"}
    for lb in bench["leaderboards"]:
        for rank, (name, score, org) in enumerate(lb["rows"], start=1):
            mid = slugify(re.sub(r"\s*\(.*?\)", "", name))
            m = session.get(AIModel, mid)
            if m is None:
                m = AIModel(id=mid, name=re.sub(r"\s*\(.*?\)", "", name), organization=org,
                            provider_id=org_to_provider.get(org), kind="model")
                session.add(m)
                counts["models"] += 1
                session.flush()
            exists = session.scalar(select(Benchmark).where(
                Benchmark.model_id == mid, Benchmark.benchmark == lb["benchmark"], Benchmark.measured_on == lb["measured_on"]))
            if exists is None:
                # keep the best variant of a model (e.g. "(Max)" vs "(High)") per leaderboard
                session.add(Benchmark(model_id=mid, benchmark=lb["benchmark"], dimension=lb["dimension"], scope="model",
                                      value=score, unit=lb["unit"], rank=rank, measured_on=lb["measured_on"],
                                      source_url=lb["source_url"], confidence=0.9))
                counts["benchmarks"] += 1
                session.flush()
    for a in bench["agents"]:
        aid = "agent-" + slugify(a["name"])
        if session.get(AIModel, aid) is None:
            session.add(AIModel(id=aid, name=a["name"], provider_id=a["provider"], kind="agent",
                                description=a["description"]))
            counts["models"] += 1
    session.commit()
    return counts


def active_plans(session: Session) -> list[Plan]:
    return list(session.scalars(select(Plan).where(Plan.active.is_(True)).order_by(Plan.provider_id, Plan.price)))


def plan_history(session: Session, plan_id: str) -> list[dict]:
    rows = session.scalars(select(PlanVersion).where(PlanVersion.plan_id == plan_id).order_by(PlanVersion.created_at))
    return [{"at": v.created_at.isoformat() + "Z", "reason": v.reason, "changed": v.changed_fields,
             "price": v.snapshot.get("price"), "annual_price": v.snapshot.get("annual_price")} for v in rows]


def recent_changes(session: Session, limit: int = 100) -> list[dict]:
    rows = session.scalars(select(ChangeEvent).order_by(ChangeEvent.created_at.desc()).limit(limit))
    return [{"id": c.id, "kind": c.kind, "plan_id": c.plan_id, "provider_id": c.provider_id, "field": c.field,
             "old": c.old_value, "new": c.new_value, "summary": c.summary, "claim_id": c.claim_id,
             "at": c.created_at.isoformat() + "Z"} for c in rows]


def best_models_by_provider(session: Session) -> dict[str, dict]:
    """Best benchmarked MODEL per provider and dimension (shown separately from plan scores)."""
    out: dict[str, dict] = {}
    for b in session.scalars(select(Benchmark).where(Benchmark.scope == "model")):
        pid = b.model.provider_id
        if not pid:
            continue
        cur = out.setdefault(pid, {}).get(b.dimension)
        if cur is None or b.value > cur["value"]:
            out[pid][b.dimension] = {"model": b.model.name, "benchmark": b.benchmark, "value": b.value,
                                     "rank": b.rank, "measured_on": b.measured_on, "source_url": b.source_url}
    return out


def plan_document(p: Plan) -> str:
    caps = ", ".join(f"{c['short']} {p.caps.get(c['id'], 0)}/10" for c in CAPABILITIES)
    parts = [f"{p.name} ({p.provider.name if p.provider else p.provider_id}) costs ${p.price:g} per month"]
    if p.annual_price:
        parts.append(f"or about ${p.annual_price:g}/month billed yearly")
    if p.student_price is not None:
        parts.append(f"Student offer: {p.student_note}")
    parts.append(f"Capability ratings: {caps}. Usage allowance {p.headroom}/10.")
    for label, val in (("Includes", p.extras), ("Best for", p.best_for), ("Note", p.note), ("Limits", p.usage_limits)):
        if val:
            parts.append(f"{label}: {val}.")
    if p.ads:
        parts.append("This plan may show ads.")
    return " ".join(parts)
