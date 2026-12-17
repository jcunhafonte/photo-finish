from pathlib import Path

from fastapi.testclient import TestClient

import web
import web_preflight


def test_new_race_preflight(tmp_path, monkeypatch):
    workspace = tmp_path / "fixtures"
    root = workspace / "sample"
    (root / "tests").mkdir(parents=True)
    node = "tests/test_sample.py::test_case"
    (root / "tests/test_sample.py").write_text("def test_case(): assert False\n")
    source = root / "module.py"
    source.write_text("x = 1\n")
    monkeypatch.setattr(web.config, "workspace", workspace)
    monkeypatch.setattr(web.config, "image", "fixture-image")
    monkeypatch.delenv("FIREWORKS_NEXUS_API_KEY", raising=False)
    docker_calls = []
    arms = []
    rc = 0

    async def docker_ready():
        docker_calls.append(True)

    async def run_test(copy, image, pythonpath, selected):
        assert copy != root and (copy / "module.py").read_text() == "x = 1\n"
        assert (image, selected) == ("fixture-image", node)
        return rc, f"FAILED {node} - AssertionError"

    async def run_mode(mode, settings, queue):
        arms.append((mode, Path(settings.root), settings.test, settings.source))
        queue.put_nowait(None)

    monkeypatch.setattr(web_preflight, "_docker_ready", docker_ready)
    monkeypatch.setattr(web_preflight.sandbox, "pytest_run", run_test)
    monkeypatch.setattr(web, "_run_mode", run_mode)
    body = {"root": str(root), "command": f"pytest {node}", "source": ["module.py"], "public_fixture": True}

    with TestClient(web.create_app(), base_url="http://localhost") as client:
        def run(**override):
            return client.post("/run", headers={"X-Race-Request": "1"}, json=body | override)

        assert client.get("/race-info").json()["workspace_enabled"] is True
        assert run(root=str(tmp_path)).status_code == 400
        assert run(command=f"pytest {node} --collect-only").status_code == 400
        assert run(public_fixture=False).status_code == 400
        missing_key = run()
        assert missing_key.status_code == 503 and "Export" in missing_key.json()["detail"]
        assert not docker_calls
        monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "unit-test-key")
        passing = run()
        assert passing.status_code == 400 and "already passes" in passing.json()["detail"]
        assert not arms
        rc = 1
        accepted = run()
        assert accepted.status_code == 200
        assert accepted.headers["X-Photo-Finish-Test"] == node
    assert set(arms) == {(mode, root, node, ("module.py",)) for mode in ("race", "auto")}
    assert source.read_text() == "x = 1\n"


def test_new_race_requires_opt_in(monkeypatch):
    monkeypatch.setattr(web.config, "workspace", None)
    with TestClient(web.create_app(), base_url="http://localhost") as client:
        assert client.post("/run", json={}, headers={"X-Race-Request": "1"}).status_code == 403
