# PickMyAI

Helps people, including college students, find the AI subscription that fits their needs and budget.
See README.md for running it and docs/ARCHITECTURE.md for the backend, agents and scoring.

## Product requirements

1. **Home:** logo and "Get started" first.
2. **Get started:** the user either selects options or types in a chat.
   - Show one question at a time, never a long form. Answering moves on to the next question with a transition.
   - The "ready" circle fills up as questions are answered.
3. **Results:** show the best match.
4. **Compare:** a button at the very end of the results opens a pop-up to compare plans and track agents. There is also a separate Compare page.
5. **Start over** button.
6. **College students:** cover as many universities as possible, and show any AI discounts or free access offered by the user's own college.

## Look and feel

- A light grey device panel on a darker grey background, amber glow underneath, monospace logo in brackets, large uppercase headings with some italics, and golden fibers with glowing tips. Keep it dynamic.
- **Fibers (`fiber.js`):** the current look is final. Don't restyle the fibers unless asked, and commit first so a change can be undone.

## Frontend (`frontend/`)

- `index.html` is the built, self-contained page. Don't edit it by hand. The sources are `template.html` (markup, CSS, app logic), `engine_core.js` (scoring), `plans.json` (plan data), `parse.js` (keyword parser for the chat), `campus.js` (college deals and search), `fiber.js` (home animation), `iris.js` (ready circle) and `unis.txt` (one `name|country|domain` per line).
- `make site` runs `build.py`, which writes `frontend/index.html` and the copy the app serves, `backend/app/static/index.html`. `make run` does this first. Commit both copies; `make lint` and CI fail if they are out of date.
- `/` is the new site. `/classic` is the earlier UI (`backend/app/static/classic.html` and `app.js`), kept for the research monitor, review queue and alerts.
- The new site is self-contained: it doesn't call the backend, so catalog changes made by the research agents don't reach `plans.json`. Its chat uses Claude only when opened as a claude.ai artifact. Elsewhere it uses the keyword parser.

## Checks

- `make lint` (ruff, and that the built page is current) and `make test` (pytest and `frontend/site.test.js`) must pass.

## Rules for the recommendations

- Matching is a weighted scoring formula, not semantic search, so each result can be explained and repeated. Embeddings for the chat advisor are only an idea so far.
- Everything must work without an API key. `ANTHROPIC_API_KEY` turns on the AI features. Never commit `.env` or keys.
- Don't invent prices, discounts or college deals. Each college deal needs a source link; mark it `partial` if not all students get it.
