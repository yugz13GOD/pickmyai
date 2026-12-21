"""Discovery agent: an autonomous tool-using loop that hunts for plan changes per provider.

The model decides what to search and which pages to read. It can only *propose* facts via
`record_claim`, and each claim must cite a snapshot that `fetch_page` stored, so the verifier
can check the quote against text we fetched ourselves.
"""
from __future__ import annotations

from sqlalchemy import select

from ..models import Plan, Provider, Snapshot, Source
from ..services import rag
from ..services.catalog import plan_dict
from .llm import LLM
from .tools import Fetcher

TOOLS = [
    {"name": "get_catalog", "description": "Current tracked plans for this provider, with prices and last verification date.",
     "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "fetch_page", "description": "Fetch a web page (official pricing pages, help-center articles, release notes). "
                                          "Returns snapshot_id and the page text. Cite snapshot_id in record_claim.",
     "input_schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"],
                      "additionalProperties": False}},
    {"name": "record_claim", "description": "Propose a fact found on a fetched page. Use the catalog plan name when it "
                                            "is the same plan; use field new_plan for a consumer plan we don't track.",
     "input_schema": {"type": "object", "additionalProperties": False,
                      "required": ["plan_name", "field", "value", "quote", "snapshot_id"],
                      "properties": {
                          "plan_name": {"type": "string"},
                          "field": {"type": "string", "enum": ["price", "annual_price", "new_plan"]},
                          "value": {"type": "number", "description": "USD per month"},
                          "quote": {"type": "string", "description": "Exact text copied from the page"},
                          "snapshot_id": {"type": "integer"}}}},
]

SYSTEM = ("You are PickMyAI's research agent. Check whether the tracked consumer subscription plans of one AI provider "
          "are still accurate and whether new individual plans exist. Prefer official sources: the provider's pricing "
          "page, help center and release notes. Use web search to find pages, fetch_page to read them, and record_claim "
          "only for facts stated on a page you fetched, with a verbatim quote. Skip team, business, enterprise and API "
          "pricing. When done, reply with a two-sentence summary.")


def discover_provider(r, provider_id: str, llm: LLM, fetcher: Fetcher) -> dict:  # noqa: ANN001
    from .orchestrator import record_claim
    s = r.s
    prov = s.get(Provider, provider_id)
    if prov is None:
        return {"ok": False, "reason": "unknown provider"}

    def get_catalog(_: dict) -> dict:
        return {"provider": prov.name, "plans": [
            {k: v for k, v in plan_dict(p).items() if k in ("id", "name", "price", "annual_price", "verified_at")}
            for p in s.scalars(select(Plan).where(Plan.provider_id == provider_id))]}

    def fetch_page(args: dict) -> dict:
        url = args["url"]
        with r.step("researcher", "agent_fetch_page", url=url) as st:
            res = fetcher(url)
            st.ok = res.ok
            st.detail = {**st.detail, "status": res.status, "error": res.error}
        if not res.ok:
            return {"error": res.error or f"HTTP {res.status}"}
        src = s.scalar(select(Source).where(Source.url == url))
        if src is None:
            official = prov.url.split("/")[2].split(".")[-2] in url
            src = Source(url=url, title=f"{prov.name}: {url[:120]}", kind="docs" if official else "third_party",
                         provider_id=provider_id, trust=0.85 if official else 0.55, check_interval_hours=168,
                         enabled=False)
            s.add(src)
            s.flush()
        snap = Snapshot(source_id=src.id, content_hash=res.content_hash, text=res.text, http_status=res.status)
        s.add(snap)
        s.flush()
        rag.index_document(s, f"source:{src.id}", res.text, title=src.title, source_url=url, provider_id=provider_id)
        return {"snapshot_id": snap.id, "text": res.text[:15000]}

    def record(args: dict) -> dict:
        snap = s.get(Snapshot, int(args["snapshot_id"]))
        if snap is None:
            return {"error": "unknown snapshot_id; fetch the page first"}
        src = s.get(Source, snap.source_id)
        plan = s.scalar(select(Plan).where(Plan.provider_id == provider_id, Plan.name == args["plan_name"]))
        field = args["field"] if plan is not None or args["field"] == "new_plan" else "new_plan"
        c = record_claim(r, source=src, snap=snap, provider_id=provider_id, plan=plan, plan_name=args["plan_name"],
                         field=field, value=float(args["value"]), quote=args["quote"], method="agent",
                         annual_total=float(args["value"]) * 12 if field == "annual_price" else None)
        return {"claim_id": c.id, "status": c.status, "confidence": c.confidence}

    with r.step("researcher", "discovery_loop", provider=provider_id) as st:
        out = llm.tool_loop(SYSTEM, f"Provider: {prov.name} ({prov.maker}). Official pricing page: {prov.url}",
                            TOOLS, {"get_catalog": get_catalog, "fetch_page": fetch_page, "record_claim": record},
                            max_turns=14, server_tools=[{"type": "web_search_20260318", "name": "web_search", "max_uses": 4}])
        st.ok = bool(out.get("ok"))
        st.detail = {**st.detail, "reason": out.get("reason"), "final": (out.get("final") or "")[:800],
                     "tool_calls": len(out.get("transcript", []))}
    return out
