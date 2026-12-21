"""Smart notifications: re-run saved profiles after catalog changes and alert on a better match."""
from __future__ import annotations

import logging

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import ChangeEvent, Notification, SavedProfile, User, utcnow
from .catalog import active_plans, plan_dict
from .profile import Answers
from .recommender import recommend

log = logging.getLogger(__name__)


def _top_key(result: dict) -> tuple[str | None, float | None, str]:
    combo, top = result.get("best_combo"), result.get("top")
    if combo:
        return "combo:" + "+".join(sorted(combo["plans"])), float(combo["match"]), " + ".join(combo["names"])
    if top:
        return "plan:" + top["plan"]["id"], float(top["match"]), top["plan"]["name"]
    return None, None, ""


def deliver(user: User, n: Notification) -> list[str]:
    via = ["in_app"]
    url = user.webhook_url or settings.notify_webhook_url
    if url:
        try:
            httpx.post(url, json={"title": n.title, "body": n.body, "payload": n.payload, "user": user.email},
                       timeout=10).raise_for_status()
            via.append("webhook")
        except httpx.HTTPError as e:
            log.warning("webhook delivery failed for user %s: %s", user.id, e)
    return via


def evaluate_profiles(session: Session, *, only_user: int | None = None) -> list[int]:
    plans = [plan_dict(p) for p in active_plans(session)]
    created: list[int] = []
    q = select(SavedProfile).where(SavedProfile.notify.is_(True))
    if only_user is not None:
        q = q.where(SavedProfile.user_id == only_user)
    for prof in session.scalars(q):
        result = recommend(plans, Answers(**prof.answers))
        key, score, label = _top_key(result)
        prev_key, prev_score, prev_at = prof.last_top_key, prof.last_top_score, prof.last_evaluated_at
        prof.last_evaluated_at = utcnow()
        if prev_key is None:
            prof.last_top_key, prof.last_top_score = key, score
            continue
        if key == prev_key or key is None:
            prof.last_top_score = score
            continue
        changes = []
        if prev_at is not None:
            changes = [c.summary for c in session.scalars(
                select(ChangeEvent).where(ChangeEvent.created_at >= prev_at).order_by(ChangeEvent.created_at))]
        gain = (score or 0) - (prev_score or 0)
        user = session.get(User, prof.user_id)
        top = result["best_combo"] or result["top"]
        price = top["price"]
        n = Notification(
            user_id=prof.user_id, profile_id=prof.id,
            title=f"New best match for \"{prof.name}\": {label}",
            body=(f"{label} now fits your needs best ({score:.0f}% match, ${price:g}/mo)"
                  + (f", {gain:+.0f} points vs your previous best." if prev_score is not None else ".")
                  + (" What changed: " + "; ".join(changes[:5]) if changes else "")),
            payload={"previous": prev_key, "current": key, "score": score, "previous_score": prev_score,
                     "changes": changes[:20], "summary": result["summary"]})
        session.add(n)
        session.flush()
        n.delivered_via = deliver(user, n) if user else ["in_app"]
        prof.last_top_key, prof.last_top_score = key, score
        created.append(n.id)
    session.commit()
    return created
