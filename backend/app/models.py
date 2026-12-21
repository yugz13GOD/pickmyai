"""ORM schema.

The schema keeps four kinds of facts apart on purpose:
  * consumer subscription features  -> Plan (+ PlanVersion history)
  * AI model performance            -> AIModel(kind="model") + Benchmark(scope="model")
  * API capabilities / pricing      -> Benchmark(scope="api")
  * autonomous agent performance    -> AIModel(kind="agent") + Benchmark(scope="agent")
Every fact that the research agents change is backed by a Claim that points at the
Snapshot (exact page text) it was extracted from, with a confidence and timestamps.
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Provider(Base):
    __tablename__ = "providers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    maker: Mapped[str] = mapped_column(String(128))
    url: Mapped[str] = mapped_column(String(512))
    color: Mapped[str] = mapped_column(String(16), default="#666666")
    aliases: Mapped[list] = mapped_column(JSON, default=list)   # e.g. Cursor -> xai
    plans: Mapped[list[Plan]] = relationship(back_populates="provider")


class Plan(Base):
    __tablename__ = "plans"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("providers.id"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    price: Mapped[float] = mapped_column(Float)                       # USD / month, monthly billing
    annual_price: Mapped[float | None] = mapped_column(Float, nullable=True)   # effective USD / month billed yearly
    student_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    student_note: Mapped[str] = mapped_column(Text, default="")
    student_scope: Mapped[str] = mapped_column(String(16), default="")   # "", "us", "non-us", "any"
    headroom: Mapped[int] = mapped_column(Integer, default=5)            # usage allowance 1..10
    caps: Mapped[dict] = mapped_column(JSON, default=dict)               # capability -> 0..10
    integrations: Mapped[list] = mapped_column(JSON, default=list)
    ecosystem: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ads: Mapped[bool] = mapped_column(Boolean, default=False)
    extras: Mapped[str] = mapped_column(Text, default="")
    best_for: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    usage_limits: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.8)
    source_url: Mapped[str] = mapped_column(String(512), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    provider: Mapped[Provider] = relationship(back_populates="plans")


class PlanVersion(Base):
    """Immutable history row written every time a plan changes."""
    __tablename__ = "plan_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id"), index=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    changed_fields: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str] = mapped_column(String(64), default="seed")
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class AIModel(Base):
    __tablename__ = "ai_models"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    provider_id: Mapped[str | None] = mapped_column(ForeignKey("providers.id"), nullable=True)
    organization: Mapped[str] = mapped_column(String(128), default="")
    kind: Mapped[str] = mapped_column(String(16), default="model")    # model | agent
    description: Mapped[str] = mapped_column(Text, default="")
    available_in: Mapped[list] = mapped_column(JSON, default=list)    # plan ids (only when verified)
    benchmarks: Mapped[list[Benchmark]] = relationship(back_populates="model", cascade="all, delete-orphan")


class Benchmark(Base):
    __tablename__ = "benchmarks"
    __table_args__ = (UniqueConstraint("model_id", "benchmark", "measured_on", name="uq_bench"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    model_id: Mapped[str] = mapped_column(ForeignKey("ai_models.id"), index=True)
    benchmark: Mapped[str] = mapped_column(String(96))     # e.g. "arena-text", "arena-webdev"
    dimension: Mapped[str] = mapped_column(String(32))     # reasoning, coding, tool_use, task_completion, reliability, speed
    scope: Mapped[str] = mapped_column(String(16), default="model")   # model | api | consumer | agent
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(32), default="elo")
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    measured_on: Mapped[str] = mapped_column(String(10))   # YYYY-MM-DD
    source_url: Mapped[str] = mapped_column(String(512))
    confidence: Mapped[float] = mapped_column(Float, default=0.85)
    model: Mapped[AIModel] = relationship(back_populates="benchmarks")


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(String(512), unique=True)
    title: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(32), default="official_pricing")  # official_pricing|docs|release_notes|benchmark|third_party
    provider_id: Mapped[str | None] = mapped_column(ForeignKey("providers.id"), nullable=True)
    trust: Mapped[float] = mapped_column(Float, default=0.9)
    check_interval_hours: Mapped[int] = mapped_column(Integer, default=24)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_status: Mapped[str] = mapped_column(Text, default="never")


class Snapshot(Base):
    __tablename__ = "snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    http_status: Mapped[int] = mapped_column(Integer, default=200)
    content_hash: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)


class Chunk(Base):
    """Retrieval unit for RAG (page snapshots and catalog documents)."""
    __tablename__ = "chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_key: Mapped[str] = mapped_column(String(160), index=True)   # "snapshot:12" / "plan:claude-pro"
    source_url: Mapped[str] = mapped_column(String(512), default="")
    title: Mapped[str] = mapped_column(String(256), default="")
    provider_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ord: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Claim(Base):
    """One extracted fact, with its evidence and verification outcome."""
    __tablename__ = "claims"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True, index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id"), nullable=True)
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("snapshots.id"), nullable=True)
    provider_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    plan_id: Mapped[str | None] = mapped_column(String(64), nullable=True)   # None => candidate new plan
    plan_name: Mapped[str] = mapped_column(String(160))
    field: Mapped[str] = mapped_column(String(32))          # price | annual_price | new_plan | feature
    value: Mapped[dict] = mapped_column(JSON)               # {"v": ...}
    quote: Mapped[str] = mapped_column(Text, default="")
    method: Mapped[str] = mapped_column(String(16), default="heuristic")   # llm | heuristic | agent
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    checks: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="new", index=True)  # applied|unchanged|pending_review|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ChangeEvent(Base):
    __tablename__ = "change_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))     # price_change | new_plan | plan_update | model_release
    plan_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    provider_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    field: Mapped[str] = mapped_column(String(32), default="")
    old_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    claim_id: Mapped[int | None] = mapped_column(ForeignKey("claims.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(32), default="manual")   # manual | schedule | api
    status: Mapped[str] = mapped_column(String(16), default="running")   # running | succeeded | failed
    llm_mode: Mapped[str] = mapped_column(String(16), default="offline")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[list[AgentStep]] = relationship(cascade="all, delete-orphan", order_by="AgentStep.id")


class AgentStep(Base):
    """Trace of every agent action (observability for the multi-agent pipeline)."""
    __tablename__ = "agent_steps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    agent: Mapped[str] = mapped_column(String(32))    # planner | researcher | extractor | verifier | analyst | notifier
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(256), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    webhook_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SavedProfile(Base):
    __tablename__ = "saved_profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(128), default="My needs")
    answers: Mapped[dict] = mapped_column(JSON)
    notify: Mapped[bool] = mapped_column(Boolean, default=True)
    last_top_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_top_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("saved_profiles.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(256))
    body: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    delivered_via: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
