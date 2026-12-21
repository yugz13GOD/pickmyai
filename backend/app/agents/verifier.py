"""Verification agent: scores each claim's confidence before anything touches the catalog.

Anti-hallucination rule: a claim can only be applied if its quote is found verbatim (after
whitespace/case normalisation) in a page snapshot we fetched ourselves, and the quote contains
the claimed number. Model output that isn't grounded is rejected, never applied.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Claim, utcnow

METHOD_WEIGHT = {"llm": 1.0, "agent": 1.0, "heuristic": 0.86}


def _norm(s: str) -> str:
    s = s.replace("\u2019", "'").replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def _num_in(value: float, text: str) -> bool:
    candidates = {f"{value:g}", f"{value:.2f}", f"{value:.0f}" if float(value).is_integer() else f"{value:.2f}"}
    if not float(value).is_integer():
        candidates.add(f"{value:.2f}".replace(".", ","))
    return any(re.search(r"(?<![\d.])" + re.escape(c) + r"(?![\d])", text) for c in candidates)


@dataclass
class Verdict:
    status: str
    confidence: float
    checks: dict


def verify(session: Session, *, field: str, value, quote: str, snapshot_text: str, trust: float, method: str,
           current, plan_id: str | None, source_id: int | None, annual_total: float | None = None) -> Verdict:
    checks: dict = {}
    nq, nt = _norm(quote), _norm(snapshot_text)
    checks["grounded"] = bool(nq) and nq in nt
    if field in ("price", "annual_price"):
        v = float(value)
        checks["number_in_quote"] = (_num_in(v, nq) or (annual_total is not None and _num_in(annual_total, nq))
                                     or (field == "annual_price" and _num_in(float(round(v)), nq)))
        checks["in_range"] = 0 <= v <= 2500
        if current not in (None, 0) and v > 0:
            ratio = v / float(current)
            checks["plausible_change"] = 1 / 3 <= ratio <= 3
        else:
            checks["plausible_change"] = True
    else:
        checks["number_in_quote"] = True
        checks["in_range"] = True
        checks["plausible_change"] = True
    # corroboration: same value seen from a different source in the last 30 days
    since = utcnow() - timedelta(days=30)
    q = select(Claim).where(Claim.plan_id == plan_id, Claim.field == field, Claim.created_at >= since,
                            Claim.status.in_(["applied", "pending_review", "unchanged"]))
    others = [c for c in session.scalars(q) if c.source_id != source_id and c.value.get("v") == value]
    checks["corroborating_sources"] = len({c.source_id for c in others})

    base = 0.45 + 0.35 * checks["grounded"] + 0.1 * checks["number_in_quote"] + 0.1 * checks["plausible_change"]
    conf = trust * base * METHOD_WEIGHT.get(method, 0.8) + 0.08 * min(checks["corroborating_sources"], 2)
    if not checks["grounded"] or not checks["in_range"]:
        conf = min(conf, 0.35)
    if not checks["number_in_quote"]:
        conf = min(conf, 0.45)
    if not checks["plausible_change"]:
        conf = min(conf, 0.6)
    conf = round(max(0.0, min(1.0, conf)), 3)

    if field == "new_plan":
        status = "pending_review" if conf >= settings.review_confidence else "rejected"
    elif current is not None and value is not None and abs(float(current) - float(value)) < 0.005:
        status = "unchanged" if conf >= settings.review_confidence else "rejected"
    elif conf >= settings.auto_apply_confidence:
        status = "applied"
    elif conf >= settings.review_confidence:
        status = "pending_review"
    else:
        status = "rejected"
    return Verdict(status, conf, checks)
