from __future__ import annotations

import pytest

import web


@pytest.fixture(autouse=True)
def run_preflight_ok(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend a key is exported and Docker is up, so /run tests reach the stream.

    Mark a test with ``real_run_preflight`` to keep the real checks.
    """
    if request.node.get_closest_marker("real_run_preflight"):
        return
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "test-key-not-real")

    async def docker_ok() -> None:
        return None

    monkeypatch.setattr(web, "_docker_ready", docker_ok)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "real_run_preflight: keep the real /run key and Docker checks")
