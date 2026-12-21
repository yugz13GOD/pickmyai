"""Conversational advisor: requirement extraction + recommendation + RAG-grounded explanation."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..services.catalog import active_plans, best_models_by_provider, plan_dict
from ..services.profile import Answers, parse_text, to_weights
from ..services.rag import BM25Retriever
from ..services.recommender import recommend, score_plan
from .llm import LLM, get_llm

ANSWERS_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["budget", "profession", "experience", "frequency", "needs", "integrations", "max_subscriptions"],
    "properties": {
        "budget": {"type": "number"},
        "profession": {"type": "string", "enum": ["student", "developer", "data_analyst", "researcher", "creator",
                                                  "office", "writer", "personal"]},
        "experience": {"type": "string", "enum": ["beginner", "intermediate", "expert"]},
        "frequency": {"type": "string", "enum": ["light", "regular", "heavy", "extreme"]},
        "max_subscriptions": {"type": "integer", "enum": [1, 2, 3]},
        "integrations": {"type": "array", "items": {"type": "string", "enum": [
            "google", "microsoft", "x", "github", "vscode", "jetbrains", "terminal", "slack", "cursor", "browser"]}},
        "needs": {"type": "object", "additionalProperties": False,
                  "required": ["writing", "coding", "agents", "research", "academic", "images", "video", "documents",
                               "data_analysis", "reasoning", "web_research", "voice", "office"],
                  "properties": {k: {"type": "integer", "enum": [0, 1, 2, 3]} for k in
                                 ["writing", "coding", "agents", "research", "academic", "images", "video", "documents",
                                  "data_analysis", "reasoning", "web_research", "voice", "office"]}},
    },
}


def extract_answers(text: str, llm: LLM | None = None) -> tuple[Answers, str]:
    llm = llm or get_llm()
    base = parse_text(text)
    data = llm.json("Turn the user's description of their AI needs into a requirements profile. Rate each need "
                    "0 (not needed) to 3 (must have). If no budget is stated use 25. Default max_subscriptions to 2 "
                    "unless they want a single subscription.", text, ANSWERS_SCHEMA, max_tokens=2000) \
        if llm.mode != "offline" else None
    if not data:
        return base, "heuristic"
    try:
        merged = Answers(**{**base.model_dump(), **data, "text": text,
                            "education_level": base.education_level, "billing": base.billing, "avoid_ads": base.avoid_ads})
        return merged, "llm"
    except Exception:
        return base, "heuristic"


def _mentioned_plans(message: str, plans: list[dict]) -> list[dict]:
    m = message.lower()
    hits = [p for p in plans if p["name"].lower() in m]
    # also match "claude pro" style shorthand by provider alias + tier word
    return sorted(hits, key=lambda p: -len(p["name"]))[:3]


SYSTEM = ("You are PickMyAI's subscription advisor. Answer using only the CONTEXT and RECOMMENDATION given. "
          "Cite context passages as [1], [2]. Distinguish plan features from model benchmark scores; never present "
          "a model's benchmark as the plan's score. If the context doesn't cover something, say so. Keep answers "
          "under 180 words, plain language, and mention prices with their verification date when relevant.")


def chat(session: Session, message: str, answers: Answers | None = None, history: list[dict] | None = None,
         llm: LLM | None = None) -> dict:
    llm = llm or get_llm()
    profile_mode = "given"
    if answers is None:
        answers, profile_mode = extract_answers(message, llm)
    plans = [plan_dict(p) for p in active_plans(session)]
    rec = recommend(plans, answers, best_models_by_provider(session))
    mentioned = _mentioned_plans(message, plans)
    query = message + " " + " ".join(p["name"] for p in mentioned or ([rec["top"]["plan"]] if rec["top"] else []))
    hits = BM25Retriever(session).search(query, k=6)
    citations = [{"n": i + 1, "title": h.title, "url": h.source_url, "text": h.text[:500], "score": h.score}
                 for i, h in enumerate(hits)]
    rec_text = rec["summary"]
    if rec["top"]:
        t = rec["top"]
        rec_text += f"\nTop pick pros: {'; '.join(t['pros']) or 'n/a'}. Cons: {'; '.join(t['cons']) or 'none noted'}."
    context = "\n".join(f"[{c['n']}] {c['title']} ({c['url']}): {c['text']}" for c in citations)
    answer, mode = None, "offline"
    if llm.mode != "offline":
        msgs = [m for m in (history or [])[-8:] if m.get("role") in ("user", "assistant") and m.get("content")]
        msgs.append({"role": "user", "content": f"CONTEXT:\n{context}\n\nRECOMMENDATION:\n{rec_text}\n\nQUESTION: {message}"})
        answer = llm.text(SYSTEM, msgs, max_tokens=2000)
        mode = "llm" if answer else "offline"
    if not answer:
        answer = _template_answer(message, rec, mentioned, answers, citations)
    return {"answer": answer, "mode": mode, "profile_mode": profile_mode, "answers": answers.model_dump(),
            "citations": citations, "recommendation": rec}


def _template_answer(message: str, rec: dict, mentioned: list[dict], a: Answers, citations: list[dict]) -> str:
    weights = to_weights(a)
    if len(mentioned) >= 2 or re.search(r"\b(vs|versus|compare|better than)\b", message.lower()) and mentioned:
        rows = [score_plan(p, a, weights) for p in mentioned]
        rows.sort(key=lambda s: -s["rank"])
        lines = [f"For your needs, {rows[0]['plan']['name']} fits better ({rows[0]['match']}% match, ${rows[0]['price']:g}/mo)."]
        for s in rows:
            lines.append(f"- {s['plan']['name']}: {s['match']}% match at ${s['price']:g}/mo. "
                         f"Pros: {'; '.join(s['pros'][:2]) or 'none notable'}. Cons: {'; '.join(s['cons'][:2]) or 'none notable'}.")
        return "\n".join(lines) + _cite(citations)
    if not rec["top"]:
        return rec["summary"]
    t = rec["top"]
    out = [rec["summary"]]
    if t["pros"]:
        out.append("Why: " + "; ".join(t["pros"]) + ".")
    if t["cons"]:
        out.append("Trade-offs: " + "; ".join(t["cons"]) + ".")
    if rec["picks"][1:]:
        out.append("Alternatives: " + "; ".join(f"{p['plan']['name']} ({p.get('vs_top', '')})" for p in rec["picks"][1:]) + ".")
    return "\n".join(out) + _cite(citations)


def _cite(citations: list[dict]) -> str:
    return ("\nSources: " + ", ".join(f"[{c['n']}] {c['title']}" for c in citations[:3])) if citations else ""
