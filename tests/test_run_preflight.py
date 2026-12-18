"""/run must say why a race can't start instead of streaming "Repair failed"."""
from __future__ import annotations

import warnings

import pytest
from fastapi import HTTPException

with warnings.catch_warnings():
    # fastapi's TestClient warns about httpx on import; nothing to fix in this repo.
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

import web

pytestmark = pytest.mark.real_run_preflight

HEADERS = {"X-Race-Request": "1"}


@pytest.fixture
def client() -> TestClient:
    web.config.root = "/tmp/root"
    web.config.test = "test_example.py"
    web.config.source = ["src.py"]
    return TestClient(web.create_app(), base_url="http://localhost")


def test_missing_key_is_reported(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIREWORKS_NEXUS_API_KEY", raising=False)
    response = client.post("/run", headers=HEADERS)
    assert response.status_code == 400
    assert response.json()["detail"] == "Export FIREWORKS_NEXUS_API_KEY and retry"


def test_empty_key_is_reported(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "")
    response = client.post("/run", headers=HEADERS)
    assert response.status_code == 400


def test_docker_down_is_reported(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "test-key-not-real")

    async def docker_down() -> None:
        raise HTTPException(503, "Start Docker and check daemon access, then try again.")

    monkeypatch.setattr(web, "_docker_ready", docker_down)
    response = client.post("/run", headers=HEADERS)
    assert response.status_code == 503
    assert "Start Docker" in response.json()["detail"]


def test_failed_preflight_frees_the_run_slot(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIREWORKS_NEXUS_API_KEY", raising=False)
    assert client.post("/run", headers=HEADERS).status_code == 400
    # A second attempt is rejected for the same reason, not as "already running".
    assert client.post("/run", headers=HEADERS).status_code == 400


def test_header_is_checked_before_preflight(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIREWORKS_NEXUS_API_KEY", raising=False)
    assert client.post("/run").status_code == 403
