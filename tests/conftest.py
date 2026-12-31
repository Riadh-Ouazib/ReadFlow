import os
from pathlib import Path

os.environ["READFLOW_LLM"] = "mock"   # jamais d'appel API payant pendant les tests
os.environ["READFLOW_ECO"] = "0"     # les tests ne dépendent pas du .env

import pytest  # noqa: E402

import server.request_model as request_model  # noqa: E402
import server.session as session  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """Lecture instantanée (pas d'échauffement) et prédicteur de demandes non entraîné :
    les tests ne dépendent pas de models/request_model.json."""
    monkeypatch.setattr(session, "WARMUP_S", 0.0)
    monkeypatch.setattr(request_model, "MODEL_PATH", Path("/nonexistent/request_model.json"))
