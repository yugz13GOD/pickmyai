# PickMyAI

Find the AI subscription that fits your needs and budget. PickMyAI compares 37 consumer plans from ChatGPT, Claude, Google AI (Gemini), Microsoft 365 Copilot, Perplexity, the X Subscription (Grok and Grok Build, formerly Cursor), GitHub Copilot, Mistral and Midjourney. Research agents keep prices current, and every change is checked against the page it came from before it reaches the catalog.

* **Personal recommendations:** answer a questionnaire or describe your needs in plain words. You get a best pick, alternatives with pros and cons, the cheapest near-equal option, and money-saving combinations of free and paid plans.
* **Research agents:** a Planner, Researcher, Extractor, Verifier, Analyst and Notifier pipeline runs on a schedule. With an Anthropic key, a Discovery agent also searches the web for changes.
* **Source verification:** each fact has a verbatim quote, a source URL, a timestamp and a confidence score. Facts that can't be found on the fetched page are rejected, and uncertain ones go to a review queue.
* **Monitoring and alerts:** price history and a change log. Saved profiles are re-ranked after every change, and you get notified when a different plan becomes your best match.
* **Models are kept separate from plans:** Arena leaderboard scores (captured 2026-12-18) are shown as model performance, and agents such as Claude Code, Codex and Grok Build are listed separately. They are never mixed into a plan's score.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the architecture, database design, agent design, scoring formula, API list, testing strategy and roadmap.

## Run it

```bash
make install          # creates .venv and installs dependencies (Python 3.11+)
make run              # http://localhost:8000  (API docs at /docs)
```

Optional, to turn on the AI features (chat answers, LLM extraction, Discovery agent):

```bash
export ANTHROPIC_API_KEY=...      # without it, everything still works using built-in rules
export ADMIN_TOKEN=choose-one     # needed for "Run research now" and the review queue (default: dev-admin-token)
```

Other commands:

```bash
make test             # 33 tests: engine, agents, verifier, real captured pages, API, LLM wiring
make research         # run the research agents once from the command line
make worker           # scheduler: checks each source when its interval is due
docker compose up --build   # Postgres + API + worker (copy .env.example to .env first)
```

## Use it

| Tab | What it does |
|---|---|
| Find my plan | questionnaire (budget, profession, experience, education, country, 13 needs, usage, tools, billing), or fill it from a description |
| Ask | chat advisor; answers cite tracked pages and catalog entries |
| Compare | 2 or 3 plans side by side, scored for you, with price history |
| All plans | filter by provider, price or capability |
| Models & agents | Arena text and WebDev leaderboards, plus the agent list |
| Monitor | run the research agents, see each step's trace, approve or reject uncertain claims, view changes and source status |
| Alerts | create an account (token), save your answers, read notifications |

## What's verified and what isn't

* Plan prices were checked on 2026-12-18 against each provider's own pages, except Midjourney and part of Mistral, which came from recent pricing guides.
* Capability ratings (0 to 10 per area) are editorial judgments based on each plan's published features, not vendor data.
* Model scores come from Arena (arena.ai) leaderboards on 2026-12-17 and 2026-12-18.
* Cursor is now sold as Grok Build inside the X Subscription, so its tiers are the X Subscription plans. The Cursor alias maps there.
