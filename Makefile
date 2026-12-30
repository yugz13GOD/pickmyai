.PHONY: install test test-py test-js lint check site run worker research docker clean
VENV ?= .venv
PY = $(VENV)/bin/python
PYTHON ?= python3

install:  ## create .venv and install the backend with dev tools
	$(PYTHON) -m venv $(VENV) && $(PY) -m pip install -q --upgrade pip && $(PY) -m pip install -r backend/requirements-dev.txt

site:  ## rebuild frontend/index.html and the copy the app serves
	$(PYTHON) frontend/build.py

run: site  ## http://localhost:8000
	cd backend && ../$(PY) -m uvicorn app.main:app --reload --port 8000

worker:
	cd backend && ../$(PY) -m app.worker

research:
	cd backend && ../$(PY) -m app.cli research

test: test-py test-js

test-py:
	cd backend && ../$(PY) -m pytest -q

test-js:  ## needs Node 18+
	node --test frontend/site.test.js

lint:
	cd backend && ../$(VENV)/bin/ruff check app tests
	$(PYTHON) frontend/build.py --check

check: lint test

docker:
	docker compose up --build

clean:  ## remove local databases and caches
	rm -rf backend/pickmyai.db backend/pickmyai.db-* .ruff_cache backend/.ruff_cache backend/.pytest_cache
	find . -name __pycache__ -not -path "./$(VENV)/*" -prune -exec rm -rf {} +
