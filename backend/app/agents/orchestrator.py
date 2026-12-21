"""Multi-agent research pipeline.

    Planner -> Researcher (fetch) -> Extractor -> Verifier -> Analyst (apply + history) -> Notifier

Every step is traced to AgentStep rows so a run can be inspected from the dashboard/API.
With an LLM configured, a Discovery agent (agentic tool-use loop with web search) can also
look for plans and changes that aren't on the tracked pages; its claims pass the same verifier.
"""
from __future__ import annotations

import logging
import re
import time
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    AgentRun,
    AgentStep,
    AIModel,
    Benchmark,
    ChangeEvent,
    Claim,
    Plan,
    PlanVersion,
    Provider,
    Snapshot,
    Source,
    utcnow,
)
from ..services import rag
from ..services.catalog import plan_dict, plan_document, plan_snapshot, slugify
from ..services.notifications import evaluate_profiles
from .extractor import heuristic_extract, llm_extract, match_plan
from .llm import LLM, get_llm
from .tools import Fetcher, FetchResult, HttpFetcher
from .verifier import verify

log = logging.getLogger(__name__)
SKIP_NAMES = re.compile(r"\b(team|teams|business|enterprise|education|edu|api|seat|org)\b", re.I)


class Run:
    def __init__(self, session: Session, run: AgentRun):
        self.s, self.run = session, run
        self.stats = {"sources": 0, "fetched": 0, "unchanged_pages": 0, "failed": 0, "claims": 0, "applied": 0,
                      "pending_review": 0, "rejected": 0, "confirmed": 0, "changes": 0, "notifications": 0,
                      "benchmarks": 0}

    @contextmanager
    def step(self, agent: str, action: str, **detail):
        t0 = time.perf_counter()
        st = AgentStep(run_id=self.run.id, agent=agent, action=action, detail=dict(detail))
        try:
            yield st
        except Exception as e:
            st.ok = False
            st.detail = {**st.detail, "error": f"{type(e).__name__}: {e}"[:500]}
            raise
        finally:
            st.duration_ms = int((time.perf_counter() - t0) * 1000)
            self.s.add(st)
            self.s.flush()


def provider_words(p: Provider) -> set[str]:
    words = {w.lower().strip("()") for w in (p.name + " " + p.maker).split()}
    return words - {"pro", "plus", "max", "ultra", "premium", "free", "basic", "standard", "super"}


# ---------------------------------------------------------------- analyst
def apply_change(s: Session, plan: Plan, field: str, new, claim: Claim | None, run_id: int | None,
                 source_title: str = "") -> ChangeEvent:
    old = getattr(plan, field)
    setattr(plan, field, new)
    plan.verified_at = utcnow()
    if claim is not None:
        plan.confidence = max(0.5, claim.confidence)
    s.add(PlanVersion(plan_id=plan.id, snapshot=plan_snapshot(plan), changed_fields=[field], reason="research",
                      run_id=run_id))
    label = {"price": "monthly price", "annual_price": "yearly-billed price"}.get(field, field)
    fmt = (lambda v: "none" if v is None else f"${float(v):g}/mo") if field in ("price", "annual_price") else str
    ev = ChangeEvent(kind="price_change" if field in ("price", "annual_price") else "plan_update", plan_id=plan.id,
                     provider_id=plan.provider_id, field=field, old_value={"v": old}, new_value={"v": new},
                     claim_id=claim.id if claim else None,
                     summary=f"{plan.name} {label}: {fmt(old)} -> {fmt(new)}" + (f" ({source_title})" if source_title else ""))
    s.add(ev)
    s.flush()
    rag.index_document(s, f"plan:{plan.id}", plan_document(plan),
                       title=f"{plan.name}: catalog entry", source_url=plan.source_url, provider_id=plan.provider_id)
    return ev


def create_plan_from_claim(s: Session, claim: Claim) -> Plan:
    """Approved new-plan claim -> catalog plan; capabilities estimated from the closest sibling plan."""
    price = float(claim.value.get("v") or 0)
    siblings = list(s.scalars(select(Plan).where(Plan.provider_id == claim.provider_id)))
    base = min(siblings, key=lambda p: abs(p.price - price)) if siblings else None
    pid = slugify(claim.plan_name)
    if s.get(Plan, pid):
        pid = f"{pid}-{claim.id}"
    plan = Plan(id=pid, provider_id=claim.provider_id, name=claim.plan_name, price=price,
                caps=dict(base.caps) if base else {}, headroom=base.headroom if base else 5,
                integrations=list(base.integrations) if base else [], ecosystem=base.ecosystem if base else None,
                note="New plan found by the research agent; capability ratings estimated from a similar plan.",
                extras=claim.value.get("features", "") if isinstance(claim.value.get("features"), str) else
                "; ".join(claim.value.get("features") or [])[:500],
                verified_at=utcnow(), confidence=min(0.6, claim.confidence),
                source_url=s.get(Source, claim.source_id).url if claim.source_id else "")
    s.add(plan)
    s.flush()
    s.add(PlanVersion(plan_id=plan.id, snapshot=plan_snapshot(plan), changed_fields=["*"], reason="new_plan",
                      run_id=claim.run_id))
    s.add(ChangeEvent(kind="new_plan", plan_id=plan.id, provider_id=plan.provider_id, field="*",
                      new_value={"v": price}, claim_id=claim.id, summary=f"New plan tracked: {plan.name} at ${price:g}/mo"))
    claim.status, claim.plan_id = "applied", plan.id
    s.flush()
    return plan


# ---------------------------------------------------------------- claim handling
def record_claim(r: Run, *, source: Source | None, snap: Snapshot | None, provider_id: str, plan: Plan | None,
                 plan_name: str, field: str, value, quote: str, method: str, extra: dict | None = None,
                 annual_total: float | None = None) -> Claim:
    s = r.s
    current = getattr(plan, field) if plan is not None and field in ("price", "annual_price") else None
    with r.step("verifier", "verify_claim", plan=plan_name, field=field, value=value, method=method) as st:
        v = verify(s, field=field, value=value, quote=quote, snapshot_text=snap.text if snap else "",
                   trust=source.trust if source else 0.5, method=method, current=current,
                   plan_id=plan.id if plan else None, source_id=source.id if source else None,
                   annual_total=annual_total)
        st.detail = {**st.detail, "status": v.status, "confidence": v.confidence, "checks": v.checks}
    claim = Claim(run_id=r.run.id, source_id=source.id if source else None, snapshot_id=snap.id if snap else None,
                  provider_id=provider_id, plan_id=plan.id if plan else None, plan_name=plan_name[:160], field=field,
                  value={"v": value, **(extra or {})}, quote=quote[:2000], method=method, confidence=v.confidence,
                  checks=v.checks, status=v.status, verified_at=utcnow())
    s.add(claim)
    s.flush()
    r.stats["claims"] += 1
    if v.status == "applied" and plan is not None:
        with r.step("analyst", "apply_change", plan=plan.id, field=field, old=current, new=value):
            apply_change(s, plan, field, value, claim, r.run.id, source.title if source else "")
        r.stats["applied"] += 1
        r.stats["changes"] += 1
    elif v.status == "unchanged":
        r.stats["confirmed"] += 1
        if plan is not None and v.confidence >= settings.auto_apply_confidence:
            plan.verified_at, plan.confidence = utcnow(), max(plan.confidence, v.confidence)
    elif v.status == "pending_review":
        r.stats["pending_review"] += 1
    else:
        r.stats["rejected"] += 1
    return claim


def process_pricing_page(r: Run, source: Source, snap: Snapshot, llm: LLM) -> None:
    s = r.s
    prov = s.get(Provider, source.provider_id)
    plans = list(s.scalars(select(Plan).where(Plan.provider_id == prov.id)))
    known = [plan_dict(p) for p in plans]
    words = provider_words(prov)
    with r.step("extractor", "extract_plans", source=source.url, mode=llm.mode) as st:
        items = llm_extract(llm, snap.text, prov.name, [p["name"] for p in known]) if llm.mode != "offline" else None
        method = "llm"
        if items is None:
            items, method = heuristic_extract(snap.text, known, words), "heuristic"
        st.detail = {**st.detail, "method": method, "found": len(items),
                     "plans": [(i.plan_name, i.monthly_price, i.annual_monthly_price) for i in items][:40]}
    by_id = {p.id: p for p in plans}
    for it in items:
        m = match_plan(it.plan_name, known, words)
        plan = by_id.get(m["id"]) if m else None
        if plan is None:
            if it.monthly_price is not None and not SKIP_NAMES.search(it.plan_name) and it.monthly_price > 0:
                record_claim(r, source=source, snap=snap, provider_id=prov.id, plan=None, plan_name=it.plan_name,
                             field="new_plan", value=it.monthly_price, quote=it.quote, method=it.method,
                             extra={"features": it.features[:12], "annual": it.annual_monthly_price})
            continue
        if it.monthly_price is not None:
            record_claim(r, source=source, snap=snap, provider_id=prov.id, plan=plan, plan_name=plan.name,
                         field="price", value=round(float(it.monthly_price), 2), quote=it.quote, method=it.method)
        if it.annual_monthly_price is not None and (plan.annual_price is not None or it.method == "llm"):
            record_claim(r, source=source, snap=snap, provider_id=prov.id, plan=plan, plan_name=plan.name,
                         field="annual_price", value=round(float(it.annual_monthly_price), 2), quote=it.quote,
                         method=it.method, annual_total=it.annual_total or round(float(it.annual_monthly_price) * 12, 2))
        if it.usage_limits and it.method == "llm" and it.usage_limits != plan.usage_limits:
            plan.usage_limits = it.usage_limits[:1000]


BENCH_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["measured_on", "rows"],
    "properties": {
        "measured_on": {"type": "string", "description": "YYYY-MM-DD date shown on the page, or empty"},
        "rows": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["rank", "model", "organization", "score"],
            "properties": {"rank": {"type": "integer"}, "model": {"type": "string"},
                           "organization": {"type": "string"}, "score": {"type": "number"}}}},
    },
}


def process_benchmark_page(r: Run, source: Source, snap: Snapshot, llm: LLM) -> None:
    if llm.mode == "offline":
        return
    s = r.s
    dim = "coding" if any(k in source.url for k in ("code", "webdev", "swe")) else "reasoning"
    with r.step("extractor", "extract_benchmark", source=source.url) as st:
        data = llm.json("Extract the leaderboard table exactly as shown. Do not add models that are not on the page.",
                        snap.text[:60000], BENCH_SCHEMA)
        st.detail = {**st.detail, "rows": len(data["rows"]) if data else 0}
    if not data:
        return
    day = data.get("measured_on") or utcnow().date().isoformat()
    orgmap = {"openai": "openai", "google": "google", "anthropic": "anthropic", "microsoft": "microsoft",
              "xai": "xai", "mistral": "mistral"}
    bench = slugify(source.title)
    norm_text = re.sub(r"\s+", " ", snap.text.lower())
    for row in data["rows"][:50]:
        base = re.sub(r"\s*\(.*?\)", "", row["model"]).strip()
        if base.lower() not in norm_text:   # grounding check, same rule as for prices
            continue
        mid = slugify(base)
        if s.get(AIModel, mid) is None:
            s.add(AIModel(id=mid, name=base, organization=row["organization"],
                          provider_id=orgmap.get(row["organization"].lower().replace(" ", "")), kind="model"))
            s.add(ChangeEvent(kind="model_release", field="model", new_value={"v": base},
                              summary=f"New model on {source.title}: {base} ({row['organization']})"))
            r.stats["changes"] += 1
            s.flush()
        if s.scalar(select(Benchmark).where(Benchmark.model_id == mid, Benchmark.benchmark == bench,
                                            Benchmark.measured_on == day)) is None:
            s.add(Benchmark(model_id=mid, benchmark=bench, dimension=dim, scope="model", value=row["score"],
                            rank=row["rank"], measured_on=day, source_url=source.url, confidence=0.8 * source.trust))
            r.stats["benchmarks"] += 1
            s.flush()


# ---------------------------------------------------------------- planner + loop
def due_sources(s: Session, *, source_ids=None, provider_ids=None, only_due=False) -> list[Source]:
    q = select(Source).where(Source.enabled.is_(True))
    if source_ids:
        q = q.where(Source.id.in_(source_ids))
    if provider_ids:
        q = q.where(Source.provider_id.in_(provider_ids))
    out = []
    now = utcnow()
    for src in s.scalars(q):
        if only_due and src.last_checked_at and src.last_checked_at + timedelta(hours=src.check_interval_hours) > now:
            continue
        out.append(src)
    out.sort(key=lambda x: (x.last_checked_at is not None, x.last_checked_at or now, -x.trust))
    return out


def run_research(s: Session, *, source_ids=None, provider_ids=None, only_due: bool = False, trigger: str = "manual",
                 fetcher: Fetcher | None = None, llm: LLM | None = None, discover: bool = False,
                 notify: bool = True) -> AgentRun:
    llm = llm or get_llm()
    fetcher = fetcher or HttpFetcher()
    run = AgentRun(trigger=trigger, llm_mode=llm.mode)
    s.add(run)
    s.flush()
    r = Run(s, run)
    try:
        with r.step("planner", "select_sources", only_due=only_due) as st:
            sources = due_sources(s, source_ids=source_ids, provider_ids=provider_ids, only_due=only_due)
            st.detail = {**st.detail, "selected": [x.url for x in sources]}
        r.stats["sources"] = len(sources)
        for src in sources:
            res: FetchResult
            with r.step("researcher", "fetch_page", url=src.url) as st:
                res = fetcher(src.url)
                st.ok = res.ok
                st.detail = {**st.detail, "status": res.status, "chars": len(res.text), "error": res.error}
            src.last_checked_at = utcnow()
            if not res.ok:
                src.last_status = res.error or f"HTTP {res.status}"
                r.stats["failed"] += 1
                continue
            r.stats["fetched"] += 1
            if src.last_hash == res.content_hash:
                src.last_status = "unchanged"
                r.stats["unchanged_pages"] += 1
                # identical page to one already verified -> re-confirm plans verified from it
                for c in s.scalars(select(Claim).where(Claim.source_id == src.id, Claim.status.in_(["applied", "unchanged"]))):
                    p = s.get(Plan, c.plan_id) if c.plan_id else None
                    if p is not None:
                        p.verified_at = utcnow()
                continue
            snap = Snapshot(source_id=src.id, http_status=res.status, content_hash=res.content_hash, text=res.text)
            s.add(snap)
            s.flush()
            src.last_hash, src.last_status = res.content_hash, "ok"
            with r.step("researcher", "index_for_rag", url=src.url) as st:
                st.detail = {**st.detail, "chunks": rag.index_document(
                    s, f"source:{src.id}", res.text, title=src.title, source_url=src.url, provider_id=src.provider_id)}
            try:
                if src.kind == "benchmark":
                    process_benchmark_page(r, src, snap, llm)
                elif src.provider_id:
                    process_pricing_page(r, src, snap, llm)
            except Exception as e:  # one bad page must not stop the run
                log.exception("processing %s failed", src.url)
                src.last_status = f"processing error: {e}"[:60]
                r.stats["failed"] += 1
            s.commit()
        if discover and llm.mode != "offline":
            from .researcher import discover_provider
            pids = provider_ids or [p.id for p in s.scalars(select(Provider))]
            for pid in pids:
                discover_provider(r, pid, llm, fetcher)
                s.commit()
        if notify and r.stats["changes"]:
            with r.step("notifier", "evaluate_saved_profiles") as st:
                ids = evaluate_profiles(s)
                st.detail = {**st.detail, "notifications": len(ids)}
                r.stats["notifications"] = len(ids)
        run.status = "succeeded"
    except Exception as e:
        log.exception("research run failed")
        run.status, run.error = "failed", f"{type(e).__name__}: {e}"[:2000]
    finally:
        run.stats, run.finished_at = dict(r.stats), utcnow()
        s.commit()
    return run
