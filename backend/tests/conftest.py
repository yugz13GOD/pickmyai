import os

os.environ["LLM_ENABLED"] = "false"
os.environ["ADMIN_TOKEN"] = "test-admin"
os.environ["DATABASE_URL"] = "sqlite://"

import pytest  # noqa: E402

from app import db  # noqa: E402
from app.agents import llm as llm_mod  # noqa: E402
from app.config import reload_settings  # noqa: E402
from app.services import rag  # noqa: E402
from app.services.catalog import seed  # noqa: E402

reload_settings()


@pytest.fixture()
def session():
    db.configure("sqlite://")
    db.Base.metadata.drop_all(db.engine)
    db.init_db()
    rag._CACHE.clear()
    llm_mod.set_llm(llm_mod.OfflineLLM())
    s = db.SessionLocal()
    seed(s)
    rag.index_catalog(s)
    s.commit()
    yield s
    s.close()


@pytest.fixture()
def client(session):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        yield c
