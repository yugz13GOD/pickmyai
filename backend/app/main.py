"""FastAPI application entry point."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api.routes import router
from .config import settings
from .db import init_db, session_scope
from .services import rag
from .services.catalog import seed

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).resolve().parent / "static"


def bootstrap() -> None:
    init_db()
    if settings.seed_on_startup:
        with session_scope() as s:
            counts = seed(s)
            if counts["plans"]:
                rag.index_catalog(s)
            logging.getLogger("pickmyai").info("seed: %s", counts)


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap()
    stop = threading.Event()
    if settings.scheduler_enabled:
        from .worker import loop
        threading.Thread(target=loop, args=(stop,), daemon=True, name="scheduler").start()
    yield
    stop.set()


app = FastAPI(title="PickMyAI API", version=__version__, lifespan=lifespan,
              description="Agentic research + personalised recommendations for AI subscriptions.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
# The site is one ~600 KB page (most of it the university list); gzip sends about 175 KB.
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/classic", include_in_schema=False)
def classic():
    """The earlier UI: research monitor, review queue and alerts."""
    return FileResponse(STATIC / "classic.html")
