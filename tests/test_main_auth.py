from __future__ import annotations

from base64 import b64encode
from dataclasses import replace

import app.main as main_module
from app.evals import build_deterministic_agent_service


def _auth_header(username: str, password: str) -> dict[str, str]:
    token = b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def test_root_requires_auth_when_basic_auth_is_configured(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "settings",
        replace(
            main_module.settings,
            basic_auth_username="agent",
            basic_auth_password="secret",
            openai_api_key=None,
        ),
    )
    monkeypatch.setattr(main_module, "service", build_deterministic_agent_service())
    client = main_module.app.test_client()

    response = client.get("/")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith("Basic ")


def test_api_requires_auth_when_basic_auth_is_configured(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "settings",
        replace(
            main_module.settings,
            basic_auth_username="agent",
            basic_auth_password="secret",
            openai_api_key=None,
        ),
    )
    monkeypatch.setattr(main_module, "service", build_deterministic_agent_service())
    client = main_module.app.test_client()

    response = client.post("/api/briefing", json={})

    assert response.status_code == 401
    assert response.json == {"error": "Authentication required"}
    assert response.headers["WWW-Authenticate"].startswith("Basic ")


def test_authenticated_requests_can_use_ui_and_api(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "settings",
        replace(
            main_module.settings,
            basic_auth_username="agent",
            basic_auth_password="secret",
            openai_api_key=None,
        ),
    )
    monkeypatch.setattr(main_module, "service", build_deterministic_agent_service())
    client = main_module.app.test_client()
    headers = _auth_header("agent", "secret")

    index_response = client.get("/", headers=headers)
    briefing_response = client.post("/api/briefing", json={}, headers=headers)

    assert index_response.status_code == 200
    assert briefing_response.status_code == 200
    assert "session_id" in briefing_response.json


def test_health_endpoint_stays_open(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "settings",
        replace(
            main_module.settings,
            basic_auth_username="agent",
            basic_auth_password="secret",
        ),
    )
    client = main_module.app.test_client()

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json == {"status": "ok"}
