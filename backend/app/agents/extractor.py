"""Extraction agent: turns page text into structured plan claims.

LLM path: structured outputs (JSON schema) with a mandatory verbatim quote per claim.
Heuristic path: anchors on known plan names and the nearest price; used offline and as a cross-check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .llm import LLM

PRICE = re.compile(r"(?:US)?\$\s?(\d{1,4}(?:[.,]\d{2})?)")


@dataclass
class ExtractedPlan:
    plan_name: str
    monthly_price: float | None
    annual_monthly_price: float | None = None
    quote: str = ""
    features: list[str] = field(default_factory=list)
    usage_limits: str = ""
    method: str = "heuristic"
    annual_total: float | None = None


EXTRACT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["plans"],
    "properties": {
        "plans": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["plan_name", "monthly_price_usd", "annual_monthly_price_usd", "quote", "features", "usage_limits"],
                "properties": {
                    "plan_name": {"type": "string"},
                    "monthly_price_usd": {"type": ["number", "null"]},
                    "annual_monthly_price_usd": {"type": ["number", "null"]},
                    "quote": {"type": "string", "description": "Exact text copied from the page that states the price"},
                    "features": {"type": "array", "items": {"type": "string"}},
                    "usage_limits": {"type": "string"},
                },
            },
        }
    },
}

SYSTEM = (
    "You extract consumer AI subscription plans from a pricing page. Report only what the page states. "
    "For every plan give the monthly price in USD for monthly billing (null if not stated), the effective monthly "
    "price when billed yearly (null if not stated), and a short quote copied character-for-character from the page "
    "that contains the plan's name or price. Never infer or recall prices from memory. Ignore team, business and "
    "enterprise plans and API token prices."
)


def _label(plan_name: str, provider_words: set[str]) -> str:
    words = [w for w in plan_name.split() if w.lower().strip("()") not in provider_words]
    return " ".join(words) or plan_name


ANNUAL = re.compile(r"annual|billed (?:annually|yearly)|/\s*(?:yr|year)\b|per year|a year|yearly|up front", re.I)
MONTH = re.compile(r"per month|/\s*mo(?:nth)?\b|a month|monthly", re.I)
SKIP_AFTER = re.compile(
    r"^\s*(?:/\s*mtok|/\s*1k|per (?:seat|session|user)|/\s*seat|/\s*first|for (?:your|the) first|\s*/?\s*first (?:month|year))",
    re.I,
)
EXPLICIT_MONTHLY = re.compile(r"(?:US)?\$\s?(\d{1,4}(?:\.\d{2})?)\s*(?:/\s*mo(?:nth)?\s*)?if billed monthly", re.I)


def _classify(after: str) -> str:
    """Classify a price by the words that follow it."""
    a = after[:70]
    if SKIP_AFTER.search(a):
        return "skip"
    if "up front" in a.lower()[:25]:
        return "annual_total"
    head = re.split(r"[.(]", a, maxsplit=1)[0] if not a.lstrip().startswith("(") else a
    if ANNUAL.search(head):
        return "annual_monthly" if MONTH.search(head) else "annual_total"
    return "monthly"


def heuristic_extract(text: str, known: list[dict], provider_words: set[str]) -> list[ExtractedPlan]:
    labels = {p["id"]: _label(p["name"], provider_words) for p in known}
    label_pats = {pid: re.compile(r"(?<![\w+])" + re.escape(lb) + r"(?![\w+])", re.I) for pid, lb in labels.items()}
    out: list[ExtractedPlan] = []
    for plan in known:
        if plan["price"] == 0:
            continue
        pat = label_pats[plan["id"]]
        others = [p for pid, p in label_pats.items() if pid != plan["id"] and labels[pid].lower() != labels[plan["id"]].lower()]
        for m in pat.finditer(text):
            window = text[m.end(): m.end() + 260]
            monthly = annual_m = annual_total = None
            first_pos = None
            for pm in PRICE.finditer(window):
                between = window[: pm.start()]
                if len(between) > 180 or any(o.search(between) for o in others):
                    break
                value = float(pm.group(1).replace(",", "."))
                kind = _classify(window[pm.end():])
                if kind == "skip":
                    continue
                first_pos = first_pos if first_pos is not None else pm.start()
                if kind == "monthly" and monthly is None:
                    monthly = value
                elif kind == "annual_monthly" and annual_m is None:
                    annual_m = value
                elif kind == "annual_total" and annual_total is None:
                    annual_total = value
            em = EXPLICIT_MONTHLY.search(window[:260])
            if em and not any(o.search(window[: em.start()]) for o in others):
                monthly = float(em.group(1))
            if annual_total is not None:
                annual_m = round(annual_total / 12, 2)
            if monthly is None and annual_m is None:
                continue
            end = m.end() + (em.end() if em else (first_pos or 0) + 60)
            quote = re.sub(r"\s+", " ", text[max(0, m.start()): min(len(text), end)]).strip()
            out.append(ExtractedPlan(plan_name=plan["name"], monthly_price=monthly, annual_monthly_price=annual_m,
                                     quote=quote, method="heuristic", annual_total=annual_total))
            break
    return out


def llm_extract(llm: LLM, text: str, provider_name: str, known_names: list[str]) -> list[ExtractedPlan] | None:
    prompt = (f"Provider: {provider_name}\nPlans we already track: {', '.join(known_names)}\n"
              f"Use our plan names when the page describes the same plan. Page text:\n<page>\n{text[:60000]}\n</page>")
    data = llm.json(SYSTEM, prompt, EXTRACT_SCHEMA)
    if data is None:
        return None
    out = []
    for p in data.get("plans", []):
        name = (p.get("plan_name") or "").strip()
        if not name:
            continue
        out.append(ExtractedPlan(plan_name=name, monthly_price=p.get("monthly_price_usd"),
                                 annual_monthly_price=p.get("annual_monthly_price_usd"),
                                 quote=(p.get("quote") or "").strip(), features=p.get("features") or [],
                                 usage_limits=p.get("usage_limits") or "", method="llm"))
    return out


def match_plan(name: str, known: list[dict], provider_words: set[str]) -> dict | None:
    """Map an extracted plan name to a catalog plan of the same provider."""
    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9+]+", " ", s.lower()).strip()
    n = norm(name)
    nl = norm(_label(name, provider_words))
    for p in known:
        if norm(p["name"]) == n or norm(_label(p["name"], provider_words)) == nl:
            return p
    return None
