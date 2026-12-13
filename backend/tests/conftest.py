"""Use an isolated database and offline services for all automated tests."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("AMAP_API_KEY", "LLM_API_KEY", "DASHSCOPE_API_KEY"):
    os.environ[key] = ""
os.environ["REDIS_ENABLED"] = "false"
os.environ["ENABLE_AMAP_ENRICHMENT"] = "false"


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.services import storage_service

    engine = create_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setattr(storage_service, "engine", engine)
    monkeypatch.setattr(storage_service, "SessionLocal", sessionmaker(bind=engine))
    yield
    engine.dispose()
