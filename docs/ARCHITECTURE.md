# PickMyAI: architecture and design

PickMyAI recommends AI subscriptions (ChatGPT, Claude, Gemini, Copilot, Perplexity, Grok/X with Grok Build (formerly Cursor), GitHub Copilot, Mistral, Midjourney) from a user's needs and budget. Research agents keep the catalog current, and every fact they change is checked against the page it came from.

## 1. System architecture

```
                 ┌──────────── Web UI (static, /) ────────────┐
                 │ questionnaire · chat · compare · dashboard │
                 └───────────────────────┬────────────────────┘
                                         │ REST /api/v1
┌────────────────────────────────────────┴──────────────────────────────────────┐
│ FastAPI app                                                                   │
│  routes ── services: profile · recommender/optimiser · catalog · rag · notify │
│        └─ agents: advisor (chat)                                              │
└───────────────┬────────────────────────────────────────────┬──────────────────┘
                │ SQLAlchemy                                 │ same code
        ┌───────┴───────┐                           ┌────────┴─────────┐
        │ Postgres /    │◄──────────────────────────│ Worker (scheduler)│
        │ SQLite        │                           │ multi-agent       │
        └───────────────┘                           │ research pipeline │
                                                    └────────┬─────────┘
                                                             │ HTTP (robots.txt-aware)
                                     official pricing pages · help centers · leaderboards
                                                             │
                                            Claude API (structured outputs, tool use,
                                            web search) when credentials are set
```

* **API process** serves the REST API, the site at `/` and the earlier UI (research monitor, review queue, alerts) at `/classic`. It never blocks on research unless an admin asks for `?wait=true`.
* **Worker process** (`python -m app.worker`) wakes every `SCHEDULER_TICK_SECONDS`, picks the sources whose check interval has elapsed, and runs the pipeline. On one machine you can set `SCHEDULER_ENABLED=true` instead.
* **LLM is optional.** Without credentials every agent runs its deterministic path (heuristic extraction, keyword profile parsing, templated advisor answers), so the app, tests and CI run offline. With `ANTHROPIC_API_KEY` set, the agents switch to Claude (`claude-opus-5-5` by default).

## 2. Technology stack

| Layer | Choice | Why |
|---|---|---|
| API | FastAPI + Pydantic v2 | typed request validation, OpenAPI docs at `/docs` |
| ORM / DB | SQLAlchemy 2.0; SQLite (dev) / Postgres (prod) | one schema for both, JSON columns for capability vectors |
| Agents | Anthropic Python SDK: structured outputs, manual tool-use loop, server-side web search | model picks tools, our code owns verification and writes |
| Retrieval | BM25 over chunked page snapshots and catalog documents | dependency-free, deterministic, testable; can be swapped for pgvector |
| Scheduling | in-house interval scheduler (worker process) + optional GitHub Actions cron | per-source intervals stored in the DB |
| Frontend | one self-contained page (vanilla JS, 2D canvas), built by `frontend/build.py` | runs the recommender in the browser, so it works offline and as a static file; the earlier API-driven UI is at `/classic` |
| Tests / CI | pytest, ruff, GitHub Actions (3.11 to 3.13, Postgres smoke test, Docker build) | |
| Deploy | Docker image, docker-compose (Postgres + API + worker) | runs on any container host (Fly.io, Render, ECS, Cloud Run) |

## 3. Database design

Four kinds of facts are kept apart on purpose:

| Kind | Tables | Example |
|---|---|---|
| Consumer subscription features | `plans`, `plan_versions` | Claude Pro: $20/mo, coding 9/10 |
| AI model performance | `ai_models(kind=model)`, `benchmarks(scope=model)` | Claude Opus 5.5: Arena WebDev 1819 |
| API capabilities | `benchmarks(scope=api)` | reserved for API pricing/latency facts |
| Autonomous agent performance | `ai_models(kind=agent)`, `benchmarks(scope=agent)` | Claude Code, Codex, Grok Build |

Provenance tables:

* `sources`: tracked URL, kind (official_pricing, docs, release_notes, benchmark, third_party), trust (0 to 1), check interval, last status.
* `snapshots`: the exact text fetched, with a content hash. Unchanged pages are detected by hash and skipped.
* `claims`: one extracted fact with its verbatim quote, extraction method (llm, heuristic or agent), the verifier's checks and confidence, and status (applied, unchanged, pending_review, rejected).
* `change_events`: human-readable diffs ("Claude Pro monthly price: $20/mo -> $25/mo").
* `plan_versions`: a full plan snapshot on every change, which drives price history.
* `agent_runs` and `agent_steps`: a trace of every agent action with timing.
* `chunks`: retrieval units for RAG.
* `users`, `saved_profiles`, `notifications`: alerts.

## 4. Agent architecture

```
Planner ──► Researcher ──► Extractor ──► Verifier ──► Analyst ──► Notifier
 (due        (fetch page,   (LLM JSON      (grounding,   (apply,      (re-rank saved
  sources)    hash, index    schema or      plausibility, history,     profiles, alert
              for RAG)       heuristic)     trust, corrob.) change log) on a new best match)

Discovery agent (LLM only): tool-use loop with web_search + fetch_page + get_catalog + record_claim.
It can only *propose* claims; they go through the same Verifier.
```

**Anti-hallucination rules (Verifier):**

1. **Grounding.** The claim's quote must appear verbatim (after whitespace and case normalisation) in a snapshot we fetched ourselves, and the quote must contain the claimed number. Otherwise confidence is capped at 0.35 and the claim is rejected.
2. **Plausibility.** A price change of more than 3x is capped at 0.6 and goes to human review.
3. **Source trust.** Official pricing 0.95, docs 0.85, third-party 0.55 to 0.6. Heuristic extraction is weighted 0.86.
4. **Corroboration.** The same value from another source in the last 30 days adds up to +0.16.
5. **Thresholds.** At 0.75 or above the change is applied automatically. From 0.5 to 0.75 it goes to the review queue (`/claims?status=pending_review`, approve or reject in the Monitor tab). Below 0.5 it is rejected. New plans always need review.
6. **Decay.** The confidence shown to users halves every 60 days without re-verification, and stale plans are flagged.

The heuristic extractor was tuned on real pages captured on 2026-12-18 (`tests/fixtures/real_*.txt`). It separates monthly from annual prices ("$17 per month with annual discount ... $20 if billed monthly"), ignores intro offers ("$6.99 /first month"), skips API token prices and per-seat team prices, and won't attribute a price to a plan when another plan's name sits between them.

## 5. Recommendation algorithm

1. **Profile.** The questionnaire (or chat text parsed by Claude, or by keywords offline) gives 13 needs rated 0 to 3, which map onto 11 capability axes. Profession priors fill in needs the user left blank.
2. **Effective price.** Annual billing if the user chose it. Student pricing only when eligible: Google AI Pro's free year is for US college students, AI Plus's is for non-US students, and high-school students don't get college-only deals.
3. **Fit.** `fit = Σ w_c·cap_pc / Σ 10·w_c`, multiplied by 0.72 for each must-have capability the plan covers poorly (below 5/10), and by `(1 − 0.07·shortfall)` when the plan's usage allowance is below the user's usage frequency.
4. **Rank.** `100·fit + 2.5·(integration match) − 1.2·ln(1+price) − 4·(overkill) + 3·(confidence − 0.5)`. The match % shown is `100·fit`. Rank only orders near-equals, so cheaper and better-verified plans come first.
5. **Cost optimiser.** Searches every combination of 2 or 3 plans from different providers within budget (free tiers included). The combined capability is the per-axis maximum. A combo is promoted only if it beats the best single plan by 6 or more points.
6. **Explanations.** Pros (strong axes the user weights), cons (weak must-haves, ads), notes (tight limits, overkill, student or annual pricing, stale data), and a one-line comparison of each alternative with the top pick.
7. **Model scores stay separate.** The best benchmarked model from each recommended provider is shown next to the plan, labelled as model performance and never mixed into the plan score.

## 6. REST API (v1)

| Method | Path | Purpose |
|---|---|---|
| GET | `/health`, `/meta`, `/dashboard` | status, form options, monitoring summary |
| GET | `/providers`, `/plans`, `/plans/{id}` | catalog with filters, history, claims |
| GET | `/compare?ids=a,b,c` · POST `/compare/personal` | side-by-side comparison, and the same comparison scored for a user |
| GET | `/models?kind=model\|agent`, `/benchmarks` | model and agent evaluation data |
| POST | `/profile/parse` | free text to structured requirements |
| POST | `/recommend`, `/optimize` | ranking, explanations, combos |
| POST | `/chat` | RAG advisor with citations |
| GET | `/changes`, `/sources`, `/claims`, `/agent/runs[/{id}]` | provenance and agent traces |
| POST | `/agent/runs`, `/sources`, `/claims/{id}/approve\|reject` | admin only (`X-Admin-Token`) |
| POST/GET/DELETE | `/users`, `/me/profiles`, `/me/notifications` | alerts (bearer token) |

Interactive docs are served at `/docs`.

## 7. Testing strategy

* **Unit:** recommender (personas, student eligibility by country and level, combos, budgets, ads, explanations, every profession × budget), profile parsing, verifier rules, HTML-to-text, the extractor on real captured pages.
* **Agent integration:** the full pipeline with a stub fetcher. A price change is applied with history and a change event, the saved profile's best match changes, a notification is created, and an identical re-fetch is skipped. A fake LLM tests new-plan detection, the hallucinated-quote guard and team-plan filtering.
* **LLM layer:** a stub SDK client checks the structured-output request shape, refusal handling, tool-loop execution and tool errors returned to the model.
* **API:** every endpoint group, auth (admin and bearer), validation errors, and the full alert flow over HTTP.
* **Site:** `frontend/site.test.js` (Node test runner) covers the chat parser, negations, named countries and dated, country-limited student offers. CI also checks that the built page matches its sources.
* **CI:** ruff, pytest on Python 3.11 to 3.13, the site checks, a Postgres smoke test, and a Docker build plus health check.

## 8. Roadmap

**Phase 1: MVP (done in this repo)**
Catalog of 37 plans across 9 providers, a questionnaire and chat, recommendation with explanations and combos, comparison, research pipeline with verification and review queue, change history, alerts, model and agent tables, Docker and CI.

**Phase 2: data depth**
* Track release-notes and changelog pages per provider (source kind `release_notes`), and run the Discovery agent weekly.
* Add the plan ↔ model mapping (`ai_models.available_in`) once verified per plan, and SWE-bench / agent benchmarks for the agent rows (`scope=agent`).
* Extract usage limits as structured fields (messages per 5 hours, credits).
* Alembic migrations, then Postgres in production with pgvector embeddings next to BM25 (hybrid retrieval).

**Phase 3: product**
* Have the site load the live catalog from the API, so research-agent changes reach it without a rebuild. Auth with magic links instead of bearer tokens.
* Email and push notifications behind the existing `deliver()` hook.
* Learn the weights from feedback ("this pick was right or wrong"), and evaluate the recommender on a labelled persona set.

**Phase 4: scale and ops**
* Queue-based workers (Redis + RQ or Celery) when there are more than about 100 sources; per-host rate limits already exist.
* OpenTelemetry tracing of agent runs, a cost dashboard for LLM spend, and an admin role model.
