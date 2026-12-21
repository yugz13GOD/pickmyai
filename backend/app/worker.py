"""Background scheduler: runs the research pipeline for sources that are due.

Run as its own process (`python -m app.worker`) in production, or inside the API with
SCHEDULER_ENABLED=true for single-box deployments. Each source has its own check interval;
the planner only picks sources whose interval has elapsed.
"""
from __future__ import annotations

import logging
import signal
import threading

from .config import settings
from .db import init_db, session_scope

log = logging.getLogger("pickmyai.worker")


def tick() -> dict:
    from .agents.orchestrator import run_research
    with session_scope() as s:
        run = run_research(s, only_due=True, trigger="schedule")
        return {"run": run.id, "status": run.status, **run.stats}


def loop(stop: threading.Event) -> None:
    log.info("scheduler started, tick=%ss", settings.scheduler_tick_seconds)
    while not stop.is_set():
        try:
            log.info("tick: %s", tick())
        except Exception:  # never let the scheduler die
            log.exception("scheduled run failed")
        stop.wait(settings.scheduler_tick_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from .main import bootstrap
    init_db()
    bootstrap()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    loop(stop)


if __name__ == "__main__":
    main()
