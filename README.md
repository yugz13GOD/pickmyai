# PickMyAI

**Find the AI subscription that fits how you work, what you study and what you can spend.**

PickMyAI compares 37 consumer plans from 9 providers: ChatGPT, Claude, Google AI (Gemini), Microsoft 365 Copilot, Perplexity, the X Subscription (Grok and Grok Build, formerly Cursor), GitHub Copilot, Mistral and Midjourney. Answer a few questions one at a time, or just describe yourself in a chat, and you get a best match with the reasons, the trade-offs and cheaper near-equals.

It is built with college students in mind: search about 10,000 universities in 200 countries and see the AI access your school already gives you, plus the student offers you qualify for.

## Features

- **One question at a time.** Each answer moves on to the next question, and a "ready" circle fills as you go. Or switch to chat and type something like *"CS undergrad in the US, I code daily in VS Code, about $20 a month"*.
- **Explainable matching.** A weighted score over 11 capability areas, not a black box: every pick says why it ranked where it did. See [how matching works](docs/ARCHITECTURE.md).
- **Campus and student deals.** Campus-wide deals such as ChatGPT Edu and Claude for Education at specific universities, each with a source link, plus offers open to any verified student by country (Google AI, GitHub Copilot, Codex credits and more). Offers with an end date stop counting after it.
- **Compare.** A pop-up at the end of your results compares your matches and the agents they include (Claude Code, Codex, Grok Build and others), and a separate page compares any 2 or 3 plans.
- **Research agents (backend).** A Planner → Researcher → Extractor → Verifier → Analyst → Notifier pipeline re-checks pricing pages on a schedule. Every change needs a verbatim quote from the fetched page, and uncertain ones go to a review queue.
- **Works without an API key.** Everything runs on built-in rules. An Anthropic API key turns on LLM extraction, the chat advisor and a web-search Discovery agent.

## Quick start

Needs Python 3.11+ (and Node 18+ only for the site tests).

```bash
git clone https://github.com/<your-username>/pickmyai.git
cd pickmyai
make install    # creates .venv and installs the backend
make run        # builds the site and serves it at http://localhost:8000
```

Or with Docker (Postgres + API + research worker):

```bash
cp .env.example .env
docker compose up --build
```

The site is a single self-contained file, so you can also open `frontend/index.html` straight in a browser.

| URL | What's there |
|---|---|
| `/` | the site: home, get started, results, compare |
| `/classic` | the earlier UI: research monitor, review queue, saved profiles and alerts |
| `/docs` | interactive API docs |

## Configuration

All settings are optional environment variables; see [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | unset | turns on the AI features; without it the agents use deterministic rules |
| `LLM_MODEL` | `claude-opus-5-5` | model the agents use |
| `ADMIN_TOKEN` | `dev-admin-token` | needed for "Run research now" and the review queue. **Change it for any deployment.** |
| `DATABASE_URL` | `sqlite:///./pickmyai.db` | SQLite locally, Postgres in Docker |
| `SCHEDULER_TICK_SECONDS` | `300` | how often the worker looks for sources that are due |
| `AUTO_APPLY_CONFIDENCE` / `REVIEW_CONFIDENCE` | `0.75` / `0.5` | verifier thresholds |
| `NOTIFY_WEBHOOK_URL` | unset | where alerts are posted |

## Development

```bash
make test       # pytest (backend) + node --test (site)
make lint       # ruff, and a check that frontend/index.html matches its sources
make site       # rebuild the page after editing anything in frontend/
make research   # run the research agents once
make worker     # run the scheduler
```

The page is built from small source files; don't edit `frontend/index.html` by hand. `make site` writes it and the copy the app serves, `backend/app/static/index.html`. Commit both.

CI (GitHub Actions) runs lint and tests on Python 3.11–3.13, the site checks, a Postgres smoke test and a Docker build.

## Project structure

```
backend/
  app/
    agents/      research pipeline: researcher, extractor, verifier, orchestrator, advisor, LLM layer
    services/    catalog, profile parsing, recommender, BM25 retrieval, notifications
    api/         REST routes (/api/v1)
    seed/        plan catalog, tracked sources, model benchmarks
    static/      built site (index.html) and the classic UI
  tests/         pytest suite with real captured pricing pages
frontend/
  template.html  markup, styles and app logic
  engine_core.js scoring and ranking        parse.js   chat keyword parser
  campus.js      campus and student deals   unis.txt   university list (name|country|domain)
  fiber.js       home-page fiber animation  iris.js    "ready" circle
  plans.json     plan data used by the site
  build.py       assembles index.html       site.test.js  site tests
docs/ARCHITECTURE.md   architecture, database, agents, scoring formula, API, roadmap
```

## Data and accuracy

- Plan prices were checked in December 2026 against each provider's own pricing pages, except Midjourney and part of Mistral, which came from recent pricing guides.
- Capability ratings (0–10 per area) are editorial judgments from each plan's published features, not vendor data.
- Campus deals come from university, provider and news pages, and some from third-party roundups. Each one links its source; deals that don't cover every student are marked.
- Model scores are from the Arena leaderboards (December 2026) and are shown as model performance, never mixed into a plan's score.

**Prices, student offers and campus deals change often.** Everything here is a snapshot from December 2026: confirm on the provider's or your school's own page before you pay. PickMyAI is an independent project and is not affiliated with any of the providers it lists.

## License

[MIT](LICENSE) © 2026 Yugant
