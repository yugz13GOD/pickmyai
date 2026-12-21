"""Personalised recommendation engine and cost optimiser (pure functions over plan dicts).

Score for plan p and user u:
    fit(p,u)   = sum_c w_c * cap_pc / sum_c 10 * w_c                    (weighted coverage, 0..1)
                 x 0.72 for every must-have capability the plan covers poorly (<5/10)
                 x (1 - 0.07 * shortfall) when the plan's usage allowance is below the user's frequency
    rank(p,u)  = 100 * fit + 2.5 * ecosystem/integration match - 1.2 * ln(1 + price)
                 - 4 if the plan is heavy overkill + 3 * (confidence - 0.5)
The match % shown to users is 100 * fit; rank only orders near-equals (cheaper, better-verified first).
Combos (cost optimisation) take the per-capability max across 2-3 plans from different providers.
"""
from __future__ import annotations

import itertools
import math
from typing import Any

from .catalog import CAP_IDS, CAPABILITIES
from .profile import Answers, to_weights

INTENSITY = {"light": 2, "regular": 5, "heavy": 7, "extreme": 9}
CAP_LABEL = {c["id"]: c["label"] for c in CAPABILITIES}


def effective_price(plan: dict, a: Answers) -> tuple[float, str]:
    price, how = float(plan["price"]), "monthly"
    if a.billing == "annual" and plan.get("annual_price") is not None and plan["annual_price"] < price:
        price, how = float(plan["annual_price"]), "annual"
    sp, scope = plan.get("student_price"), plan.get("student_scope") or ""
    if sp is not None and a.is_student and sp < price:
        us = a.country == "US"
        eligible = (scope in ("", "any") or (scope == "us" and us) or (scope == "non-us" and not us))
        if scope in ("us", "non-us") and not a.is_college_student:
            eligible = False
        if eligible:
            price, how = float(sp), "student"
    return price, how


def fit_of(caps: dict, headroom: int, weights: dict, frequency: str) -> tuple[float, list[str]]:
    num = sum(weights[c] * caps.get(c, 0) for c in CAP_IDS)
    den = sum(weights[c] * 10 for c in CAP_IDS)
    fit = num / den if den else 0.0
    gaps = []
    for c in CAP_IDS:
        if weights[c] == 3 and caps.get(c, 0) < 5:
            fit *= 0.72
            gaps.append(c)
        elif weights[c] >= 2 and caps.get(c, 0) < 5:
            gaps.append(c)
    need = INTENSITY[frequency]
    if headroom < need:
        fit *= 1 - 0.07 * (need - headroom)
    return max(0.0, min(1.0, fit)), gaps


def _integration_bonus(plan: dict, a: Answers) -> tuple[float, list[str]]:
    matched = sorted(set(a.integrations) & (set(plan.get("integrations") or []) | {plan.get("ecosystem") or ""}))
    return (2.5 if matched else 0.0), matched


def score_plan(plan: dict, a: Answers, weights: dict) -> dict:
    price, how = effective_price(plan, a)
    fit, gaps = fit_of(plan["caps"], plan["headroom"], weights, a.frequency)
    bonus, matched = _integration_bonus(plan, a)
    need = INTENSITY[a.frequency]
    overkill = plan["headroom"] >= need + 4 and price >= 60
    conf = float(plan.get("confidence", 0.8))
    rank = fit * 100 + bonus - 1.2 * math.log1p(price) - (4 if overkill else 0) + 3 * (conf - 0.5)
    pros = [f"Strong at {CAP_LABEL[c].lower()} ({plan['caps'][c]}/10)" for c in
            sorted([c for c in CAP_IDS if weights[c] > 0 and plan["caps"].get(c, 0) >= 8],
                   key=lambda c: -weights[c] * plan["caps"][c])[:3]]
    cons = [f"Weak at {CAP_LABEL[c].lower()} ({plan['caps'].get(c, 0)}/10), which you rated important" for c in gaps]
    notes = []
    if plan["headroom"] < need:
        notes.append("Usage limits may feel tight for how often you'll use it.")
    if overkill:
        notes.append("Allows far more usage than you said you need.")
    if how == "student":
        notes.append(plan.get("student_note") or "Student pricing applied.")
    if how == "annual":
        notes.append(f"Billed yearly: about ${price:.2f}/mo instead of ${plan['price']:g}.")
    if plan.get("ads"):
        cons.append("Shows ads.")
    if matched:
        pros.append("Works with tools you use: " + ", ".join(matched))
    if conf < 0.5:
        notes.append("Pricing data is getting old or unverified; check the source before buying.")
    return {"plan": plan, "price": round(price, 2), "price_basis": how, "match": round(fit * 100),
            "fit": fit, "rank": round(rank, 3), "pros": pros, "cons": cons, "notes": notes, "gaps": gaps}


def _combo(members: list[dict], weights: dict, a: Answers) -> dict:
    caps = {c: max(m["plan"]["caps"].get(c, 0) for m in members) for c in CAP_IDS}
    head = max(m["plan"]["headroom"] for m in members)
    fit, gaps = fit_of(caps, head, weights, a.frequency)
    price = round(sum(m["price"] for m in members), 2)
    covers = {}
    for c in CAP_IDS:
        if weights[c] > 0:
            best = max(members, key=lambda m: m["plan"]["caps"].get(c, 0))
            covers[c] = best["plan"]["id"]
    return {"plans": [m["plan"]["id"] for m in members], "names": [m["plan"]["name"] for m in members],
            "price": price, "match": round(fit * 100), "fit": fit,
            "rank": fit * 100 - 1.2 * math.log1p(price) + sum(1 for m in members if m["price"] == 0) * 0.5,
            "covers": covers, "gaps": gaps}


def optimise(scored: list[dict], weights: dict, a: Answers, budget: float, max_n: int) -> list[dict]:
    """Best combinations of up to max_n plans (different providers) within budget, free tiers included."""
    within = [s for s in scored if s["price"] <= budget + 1e-9]
    pool = sorted(within, key=lambda s: -s["rank"])[:22]
    pool += [s for s in within if s["price"] == 0 and s not in pool]
    results = []
    for n in range(2, max_n + 1):
        for group in itertools.combinations(pool, n):
            if len({g["plan"]["provider_id"] for g in group}) < n:
                continue
            if sum(g["price"] for g in group) > budget + 1e-9:
                continue
            results.append(_combo(list(group), weights, a))
    results.sort(key=lambda r: -r["rank"])
    seen, out = set(), []
    for r in results:
        key = frozenset(r["plans"])
        if key not in seen:
            seen.add(key)
            out.append(r)
        if len(out) == 5:
            break
    return out


def recommend(plans: list[dict], a: Answers, best_models: dict | None = None) -> dict[str, Any]:
    weights = to_weights(a)
    candidates = [p for p in plans if p.get("active", True) and not (a.avoid_ads and p.get("ads"))]
    scored = sorted((score_plan(p, a, weights) for p in candidates), key=lambda s: -s["rank"])
    within = [s for s in scored if s["price"] <= a.budget + 1e-9]
    top = within[0] if within else None
    picks = within[:3]
    stretch = None
    if top:
        stretch = next((s for s in scored if a.budget < s["price"] <= max(a.budget * 2, a.budget + 20)
                        and s["match"] >= top["match"] + 8), None)
    value = None
    if top:
        value = min((s for s in within if s["match"] >= top["match"] - 4), key=lambda s: s["price"], default=None)
        if value and value["plan"]["id"] == top["plan"]["id"]:
            value = None
    combos = optimise(scored, weights, a, a.budget, a.max_subscriptions) if a.max_subscriptions > 1 else []
    best_combo = combos[0] if combos and top and combos[0]["match"] >= top["match"] + 6 else None
    # Explanations vs alternatives
    if top:
        for alt in picks[1:]:
            d_match, d_price = top["match"] - alt["match"], alt["price"] - top["price"]
            alt["vs_top"] = (f"{abs(d_match)} point{'' if abs(d_match) == 1 else 's'} {'lower' if d_match >= 0 else 'higher'} match than {top['plan']['name']}"
                             f", ${abs(d_price):.2f} {'more' if d_price > 0 else 'less' if d_price < 0 else 'same price'}"
                             .replace(", $0.00 same price", ", same price"))
    summary = _summary(top, picks, best_combo, value, a, weights)
    models = {}
    if best_models:
        for s in picks:
            models[s["plan"]["provider_id"]] = best_models.get(s["plan"]["provider_id"], {})
    return {"weights": weights, "answers": a.model_dump(), "top": top, "picks": picks, "stretch": stretch,
            "value_pick": value, "best_combo": best_combo, "combos": combos, "summary": summary,
            "ranking": [{"id": s["plan"]["id"], "name": s["plan"]["name"], "match": s["match"], "price": s["price"],
                         "rank": s["rank"], "within_budget": s["price"] <= a.budget + 1e-9} for s in scored],
            "provider_models": models,
            "disclaimer": "Match % rates consumer plan features against your needs. Model benchmark scores are shown "
                          "separately and are not plan scores."}


def _summary(top, picks, combo, value, a: Answers, weights) -> str:
    if not top:
        return f"No plan fits a ${a.budget:g}/month budget with your settings. Try raising the budget or allowing ads."
    need = ", ".join(CAP_LABEL[c].lower() for c in sorted(weights, key=lambda c: -weights[c]) if weights[c] >= 2)[:160]
    s = (f"Best fit: {top['plan']['name']} at ${top['price']:g}/mo ({top['match']}% match) for {need or 'general use'}.")
    if combo:
        s += f" For ${combo['price']:g}/mo, {' + '.join(combo['names'])} together reach {combo['match']}%."
    if value:
        s += f" Cheapest near-equal option: {value['plan']['name']} at ${value['price']:g}/mo."
    return s
