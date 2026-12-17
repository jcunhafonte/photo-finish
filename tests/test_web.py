import asyncio
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import web


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    web.config.root = "/tmp/root"
    web.config.test = "test_example.py"
    web.config.source = ["src.py"]
    web.config.pythonpath = "."
    web.config.image = "photo-finish-pytest:local"
    web.config.min_passed = 1
    web.config.max_rounds = 2
    web.config.port = 8000

    async def stub_run_repair(args: Any, emit: Any = None) -> dict[str, Any]:
        assert args.root == "/tmp/root"
        assert args.test == "test_example.py"
        assert args.source == ["src.py"]
        assert args.mode in {"race", "auto"}
        assert args.edit_format == "blocks"
        assert args.pythonpath == "."
        assert args.image == "photo-finish-pytest:local"
        assert args.min_passed == 1
        assert args.max_rounds == 2
        seconds = 1.2 if args.mode == "race" else 1.5
        usd = 0.02 if args.mode == "race" else 0.03
        if emit:
            emit({"type": "stage", "mode": args.mode, "stage": "reproduce"})
            emit({
                "type": "lane",
                "mode": args.mode,
                "round": 1,
                "index": 0,
                "status": "running",
                "seconds": 0.1,
                "usd": 0.01,
                "reason": f"start {args.root}/file.py",
                "patch": "diff --git a/file b/file",
            })
            emit({
                "type": "lane",
                "mode": args.mode,
                "round": 1,
                "index": 0,
                "status": "green",
                "seconds": seconds,
                "usd": usd,
                "reason": f"ok {args.root}/file.py",
                "failure": f"{args.root}/failure.txt",
            })
            emit({"type": "stage", "mode": args.mode, "stage": "ready"})
        return {
            "fixed": True,
            "seconds": seconds,
            "usd_total": usd,
            "failure": f"{args.root}/failure.txt",
            "lanes": [
                {
                    "index": 0,
                    "status": "green",
                    "seconds": seconds,
                    "usd": usd,
                    "reason": f"{args.root}/file.py",
                }
            ],
            "patch": "diff --git a/file b/file",
        }

    monkeypatch.setattr(web, "run_repair", stub_run_repair)
    app = web.create_app()
    return TestClient(app, base_url="http://localhost")


def test_missing_header(client: TestClient) -> None:
    response = client.post("/run")
    assert response.status_code == 403


def test_cross_origin(client: TestClient) -> None:
    response = client.post(
        "/run",
        headers={"X-Race-Request": "1", "Origin": "http://evil.com"},
    )
    assert response.status_code == 403


def test_same_origin(client: TestClient) -> None:
    response = client.post(
        "/run",
        headers={"X-Race-Request": "1", "Origin": "http://localhost"},
    )
    assert response.status_code == 200


def test_untrusted_host(client: TestClient) -> None:
    response = client.post(
        "/run",
        headers={"X-Race-Request": "1", "Host": "attacker.example"},
    )
    assert response.status_code == 400


def test_options(client: TestClient) -> None:
    response = client.options("/run")
    assert response.status_code == 403


def test_stream_events(client: TestClient) -> None:
    with client.stream(
        "POST", "/run", headers={"X-Race-Request": "1"}
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = []
        raw_lines = []
        for line in response.iter_lines():
            if line.startswith("data: "):
                raw_lines.append(line)
                events.append(json.loads(line[6:]))
    raw = "\n".join(raw_lines)
    assert "/tmp/root" not in raw
    assert "file.py" not in raw
    assert "failure.txt" not in raw
    assert "diff --git" not in raw
    assert any(e["type"] == "stage" for e in events)
    assert any(e["type"] == "lane" and e["mode"] == "race" for e in events)
    assert any(e["type"] == "lane" and e["mode"] == "auto" for e in events)
    race_result = next(
        e for e in events if e["type"] == "result" and e["mode"] == "race"
    )
    assert race_result["fixed"] is True
    assert race_result["seconds"] == 1.2
    assert race_result["usd_total"] == 0.02
    assert race_result["failure"] is None
    assert set(race_result) == {
        "type",
        "mode",
        "fixed",
        "seconds",
        "usd_total",
        "failure",
    }
    auto_result = next(
        e for e in events if e["type"] == "result" and e["mode"] == "auto"
    )
    assert auto_result["fixed"] is True
    assert auto_result["seconds"] == 1.5
    assert auto_result["usd_total"] == 0.03
    lane_event = next(
        e
        for e in events
        if e["type"] == "lane"
        and e["mode"] == "race"
        and e["status"] == "running"
    )
    assert lane_event["reason"] == "running"
    assert set(lane_event) == {
        "type",
        "mode",
        "round",
        "index",
        "status",
        "seconds",
        "usd",
        "reason",
    }
    follow_up = client.post("/run", headers={"X-Race-Request": "1"})
    assert follow_up.status_code == 200


def test_patch_event_race_only(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    valid_patch = (
        "FILE: src.py\n"
        "<<<<<<< SEARCH\n"
        "old\n"
        "=======\n"
        "new\n"
        ">>>>>>> REPLACE\n"
    )

    async def stub_run_repair(args: Any, emit: Any = None) -> dict[str, Any]:
        if args.mode == "race":
            return {
                "fixed": True,
                "seconds": 1.0,
                "usd_total": 0.01,
                "patch": valid_patch,
                "passed_tests": 2,
            }
        return {
            "fixed": True,
            "seconds": 1.0,
            "usd_total": 0.01,
            "patch": valid_patch,
            "passed_tests": 1,
        }

    monkeypatch.setattr(web, "run_repair", stub_run_repair)
    with client.stream(
        "POST", "/run", headers={"X-Race-Request": "1"}
    ) as response:
        assert response.status_code == 200
        events = []
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    patch_events = [e for e in events if e["type"] == "patch"]
    assert len(patch_events) == 1
    patch_event = patch_events[0]
    assert patch_event["mode"] == "race"
    assert patch_event["patch"] == valid_patch
    assert patch_event["passed_tests"] == 2


def test_only_one_active_run(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    async def blocking_run_repair(
        args: Any, emit: Any = None
    ) -> dict[str, Any]:
        started.set()
        await release.wait()
        return {"fixed": True, "seconds": 0.1, "usd_total": 0.01}

    monkeypatch.setattr(web, "run_repair", blocking_run_repair)

    async def scenario() -> None:
        app = web.create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://localhost"
        ) as async_client:
            headers = {"X-Race-Request": "1"}
            first_task = asyncio.create_task(
                async_client.post("/run", headers=headers)
            )
            try:
                await asyncio.wait_for(started.wait(), timeout=5)
                second = await asyncio.wait_for(
                    async_client.post("/run", headers=headers), timeout=5
                )
                assert second.status_code == 409
            finally:
                release.set()
            first = await asyncio.wait_for(first_task, timeout=5)
            assert first.status_code == 200
            third = await async_client.post("/run", headers=headers)
            assert third.status_code == 200

    asyncio.run(scenario())


def test_sanitize_lane_red_guard_rejected() -> None:
    event = web.sanitize_event(
        {
            "type": "lane",
            "round": 1,
            "index": 0,
            "status": "red",
            "seconds": 0.5,
            "usd": 0.01,
            "reason": "/tmp/root/secret.py",
            "diagnostic": "guard_rejected",
            "failure_class": "bad_edit",
        },
        "race",
    )
    assert event == {
        "type": "lane",
        "mode": "race",
        "round": 1,
        "index": 0,
        "status": "red",
        "seconds": 0.5,
        "usd": 0.01,
        "reason": "failed",
        "diagnostic": "Candidate blocked by the edit guard",
        "failure_class": "bad_edit",
    }
    assert "/tmp/root" not in json.dumps(event)
    forged = web.sanitize_event(
        {"type": "lane", "status": "red", "diagnostic": "attacker"}, "race"
    )
    assert "diagnostic" not in forged


def test_sanitize_result_winner_metadata() -> None:
    event = web.sanitize_event(
        {
            "type": "result",
            "fixed": True,
            "seconds": 1.0,
            "usd_total": 0.01,
            "winner": 3,
            "winning_round": 2,
        },
        "race",
    )
    assert event == {
        "type": "result",
        "mode": "race",
        "fixed": True,
        "seconds": 1.0,
        "usd_total": 0.01,
        "failure": None,
        "winner": 3,
        "winning_round": 2,
    }
