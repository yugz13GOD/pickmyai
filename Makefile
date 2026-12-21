.PHONY: install dev test lint run worker research docker
VENV ?= .venv
PY = $(VENV)/bin/python

install:
	python3 -m venv $(VENV) && $(PY) -m pip install -r backend/requirements-dev.txt

run:
	cd backend && ../$(PY) -m uvicorn app.main:app --reload --port 8000

worker:
	cd backend && ../$(PY) -m app.worker

research:
	cd backend && ../$(PY) -m app.cli research

test:
	cd backend && ../$(PY) -m pytest -q

lint:
	cd backend && ../$(VENV)/bin/ruff check app tests

docker:
	docker compose up --build
