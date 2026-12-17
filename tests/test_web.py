import asyncio
import datetime
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import models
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


def test_race_info(client: TestClient) -> None:
    response = client.get("/race-info")
    assert response.status_code == 200
    assert response.json() == {"test": "test_example.py"}


def test_safe_test_node_id() -> None:
    root = "/tmp/root"
    assert (
        web._safe_test_node_id("tests/test_web.py::test_missing_header", root)
        == "tests/test_web.py::test_missing_header"
    )
    assert web._safe_test_node_id("tests/test_web.py", root) == "tests/test_web.py"
    fallback = "Configured pytest test"
    for bad in (
        "../etc/passwd",
        "/etc/passwd",
        "C:\\Windows\\system32",
        "tests/test_web.py\x00",
        "tests/test_web.py\n",
        "",
    ):
        assert web._safe_test_node_id(bad, root) == fallback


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
            "passed_tests": 5,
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
        "passed_tests": 5,
    }
    for bad in (-1, "many", None, 1.5, True):
        invalid = web.sanitize_event(
            {
                "type": "result",
                "fixed": True,
                "seconds": 1.0,
                "usd_total": 0.01,
                "passed_tests": bad,
            },
            "race",
        )
        assert "passed_tests" not in invalid


def test_demo_boltons_fixture() -> None:
    path = (
        Path(__file__).resolve().parent.parent
        / "static"
        / "demo-boltons.json"
    )
    data = json.loads(path.read_text())
    frames = data["frames"]
    timestamps = [ms for ms, _ in frames]
    events = [event for _, event in frames]

    assert timestamps == sorted(timestamps)

    def index_of(predicate: Any) -> int:
        for i, event in enumerate(events):
            if predicate(event):
                return i
        raise AssertionError("expected event not found")

    race_ready = index_of(
        lambda e: e.get("type") == "stage"
        and e.get("mode") == "race"
        and e.get("stage") == "ready"
    )
    race_fixed = index_of(
        lambda e: e.get("type") == "result"
        and e.get("mode") == "race"
        and e.get("fixed") is True
    )
    auto_fixed = index_of(
        lambda e: e.get("type") == "result"
        and e.get("mode") == "auto"
        and e.get("fixed") is True
    )
    assert race_ready < race_fixed
    assert race_fixed < auto_fixed

    patch_events = [e for e in events if e.get("type") == "patch"]
    assert patch_events
    for event in patch_events:
        passed = event.get("passed_tests")
        assert isinstance(passed, int) and not isinstance(passed, bool)
        assert passed > 0


def test_demo_featured_fixture() -> None:
    path = (
        Path(__file__).resolve().parent.parent
        / "static"
        / "demo-featured.json"
    )
    data = json.loads(path.read_text())

    recorded_on = data["recorded_on"]
    assert datetime.date.fromisoformat(recorded_on).isoformat() == recorded_on
    assert isinstance(data["label"], str) and data["label"].strip()
    assert isinstance(data["test"], str) and data["test"].strip()
    assert data["excerpt"] == "Failed: DID NOT RAISE <class 'IndexError'>"

    frames = data["frames"]
    timestamps = [ms for ms, _ in frames]
    assert timestamps == sorted(timestamps)
    assert all(ms >= 0 for ms in timestamps)
    events = [event for _, event in frames]

    def index_of(predicate: Any) -> int:
        for i, event in enumerate(events):
            if predicate(event):
                return i
        raise AssertionError("expected event not found")

    race_ready = index_of(
        lambda e: e.get("type") == "stage"
        and e.get("mode") == "race"
        and e.get("stage") == "ready"
    )
    race_fixed = index_of(
        lambda e: e.get("type") == "result"
        and e.get("mode") == "race"
        and e.get("fixed") is True
    )
    auto_fixed = index_of(
        lambda e: e.get("type") == "result"
        and e.get("mode") == "auto"
        and e.get("fixed") is True
    )
    assert race_ready < race_fixed

    race_result = events[race_fixed]
    auto_result = events[auto_fixed]
    assert auto_result["seconds"] > race_result["seconds"]
    assert race_result["model_sent"] == models.RACE_MODEL.rsplit("/", 1)[-1]

    patch_events = [e for e in events if e.get("type") == "patch"]
    assert patch_events
    line_types = {
        row.get("type")
        for event in patch_events
        for row in event.get("lines", [])
    }
    assert "context" in line_types
    assert "add" in line_types
    assert "remove" in line_types

    race_statuses = {
        e.get("status")
        for e in events
        if e.get("type") == "lane" and e.get("mode") == "race"
    }
    assert {"green", "red", "cancelled"} <= race_statuses


def test_demo_judges_fixture() -> None:
    path = (
        Path(__file__).resolve().parent.parent
        / "static"
        / "demo-judges.json"
    )
    data = json.loads(path.read_text())

    frames = data["frames"]
    timestamps = [ms for ms, _ in frames]
    assert timestamps == sorted(timestamps)
    assert all(ms >= 0 for ms in timestamps)
    events = [event for _, event in frames]

    def index_of(predicate: Any) -> int:
        for i, event in enumerate(events):
            if predicate(event):
                return i
        raise AssertionError("expected event not found")

    race_ready = index_of(
        lambda e: e.get("type") == "stage"
        and e.get("mode") == "race"
        and e.get("stage") == "ready"
    )
    race_fixed = index_of(
        lambda e: e.get("type") == "result"
        and e.get("mode") == "race"
        and e.get("fixed") is True
    )
    auto_fixed = index_of(
        lambda e: e.get("type") == "result"
        and e.get("mode") == "auto"
        and e.get("fixed") is True
    )
    assert race_ready < race_fixed

    expected_excerpt = "Failed: DID NOT RAISE <class 'IndexError'>"
    race_ready_event = events[race_ready]
    assert (
        race_ready_event.get("excerpt") or data.get("excerpt")
    ) == expected_excerpt

    race_result = events[race_fixed]
    auto_result = events[auto_fixed]
    assert race_result["fixed"] is True
    assert auto_result["fixed"] is True
    assert auto_result["seconds"] > race_result["seconds"]

    lane_codes: dict[Any, Any] = {}
    for event in events:
        if event.get("type") == "lane_code" and event.get("mode") == "race":
            lane_codes[event.get("index")] = event["text"]
    assert set(lane_codes) == set(range(8))
    for code in lane_codes.values():
        assert isinstance(code, str) and code.strip()


def test_patch_event_unified_context_and_changed_spans() -> None:
    patch = (
        "FILE: src.py\n"
        "<<<<<<< SEARCH\n"
        "def f(x):\n"
        "    if x > 0:\n"
        "        return 1\n"
        "=======\n"
        "def f(x):\n"
        "    if x >= 0:\n"
        "        return 1\n"
        ">>>>>>> REPLACE\n"
    )
    original = patch
    event = web._patch_event({"fixed": True, "patch": patch}, ["src.py"])
    assert event is not None
    assert event["patch"] == patch
    assert patch == original
    rows = event["lines"]
    types = [row["type"] for row in rows]
    assert types.count("add") == 1
    assert types.count("remove") == 1
    assert types.count("context") == 2
    context_texts = [row["text"] for row in rows if row["type"] == "context"]
    assert len(context_texts) == len(set(context_texts))
    for row in rows:
        assert row["type"] in {"file", "meta", "context", "add", "remove"}
        if row["type"] in {"file", "meta"}:
            assert "oldNumber" not in row
            assert "newNumber" not in row
        elif row["type"] == "context":
            assert "oldNumber" in row
            assert "newNumber" in row
        elif row["type"] == "remove":
            assert "oldNumber" in row
            assert "newNumber" not in row
        elif row["type"] == "add":
            assert "newNumber" in row
            assert "oldNumber" not in row
    added = next(row for row in rows if row["type"] == "add")
    assert added["text"] == "    if x >= 0:"
    assert len(added["changed"]) == 1
    start, end = added["changed"][0]
    assert added["text"][start:end] == "="
    removed = next(row for row in rows if row["type"] == "remove")
    assert removed["text"] == "    if x > 0:"


def test_patch_event_multi_hunk() -> None:
    patch = (
        "FILE: src.py\n"
        "<<<<<<< SEARCH\n"
        "a = 1\n"
        "b = 2\n"
        "c = 3\n"
        "d = 4\n"
        "e = 5\n"
        "f = 6\n"
        "g = 7\n"
        "h = 8\n"
        "i = 9\n"
        "=======\n"
        "a = 1\n"
        "b = 20\n"
        "c = 3\n"
        "d = 4\n"
        "e = 5\n"
        "f = 6\n"
        "g = 7\n"
        "h = 80\n"
        "i = 9\n"
        ">>>>>>> REPLACE\n"
    )
    event = web._patch_event({"fixed": True, "patch": patch}, ["src.py"])
    assert event is not None
    rows = event["lines"]
    assert sum(1 for row in rows if row["type"] == "add") == 2
    assert sum(1 for row in rows if row["type"] == "remove") == 2
    assert sum(1 for row in rows if row["type"] == "meta") == 2


def test_patch_event_changed_spans_use_codepoints() -> None:
    patch = (
        "FILE: src.py\n"
        "<<<<<<< SEARCH\n"
        "s = 'é'\n"
        "=======\n"
        "s = 'è'\n"
        ">>>>>>> REPLACE\n"
    )
    event = web._patch_event({"fixed": True, "patch": patch}, ["src.py"])
    assert event is not None
    rows = event["lines"]
    added = next(row for row in rows if row["type"] == "add")
    assert added["text"] == "s = 'è'"
    assert len(added["changed"]) == 1
    start, end = added["changed"][0]
    assert added["text"][start:end] == "è"


@pytest.mark.parametrize(
    "diagnostic,expected,failure_class,expected_failure_class",
    [
        (
            "guard_rejected",
            "Candidate blocked by the edit guard",
            "bad_edit",
            "bad_edit",
        ),
    ],
)
def test_sanitize_lane_diagnostic_mapping(
    diagnostic: str,
    expected: str,
    failure_class: str,
    expected_failure_class: str,
) -> None:
    event = web.sanitize_event(
        {
            "type": "lane",
            "round": 1,
            "index": 0,
            "status": "red",
            "seconds": 0.5,
            "usd": 0.01,
            "reason": "/tmp/root/secret.py",
            "diagnostic": diagnostic,
            "failure_class": failure_class,
        },
        "race",
    )
    assert event["diagnostic"] == expected
    assert event["failure_class"] == expected_failure_class
    assert "/tmp/root" not in json.dumps(event)


@pytest.mark.parametrize(
    "mode,winner,winning_round,lanes,expected",
    [
        (
            "race",
            0,
            2,
            [
                {
                    "index": 0,
                    "round": 2,
                    "status": "green",
                    "model_sent": models.RACE_MODEL,
                }
            ],
            models.RACE_MODEL.rsplit("/", 1)[-1],
        ),
        (
            "race",
            0,
            2,
            [
                {
                    "index": 0,
                    "round": 2,
                    "status": "green",
                    "model_sent": models.KIMI_MODEL,
                }
            ],
            models.KIMI_MODEL.rsplit("/", 1)[-1],
        ),
        (
            "race",
            0,
            2,
            [
                {
                    "index": 0,
                    "round": 2,
                    "status": "green",
                    "model_sent": "private/secret-token",
                }
            ],
            None,
        ),
        (
            "auto",
            0,
            2,
            [
                {
                    "index": 0,
                    "round": 2,
                    "status": "green",
                    "model_sent": models.RACE_MODEL,
                }
            ],
            None,
        ),
        (
            "race",
            0,
            2,
            [
                {
                    "index": 0,
                    "round": 1,
                    "status": "green",
                    "model_sent": models.RACE_MODEL,
                }
            ],
            None,
        ),
        (
            "race",
            0,
            2,
            [
                {
                    "index": 1,
                    "round": 2,
                    "status": "green",
                    "model_sent": models.RACE_MODEL,
                }
            ],
            None,
        ),
        (
            "race",
            0,
            2,
            [
                {
                    "index": 0,
                    "round": 2,
                    "status": "red",
                    "model_sent": models.RACE_MODEL,
                }
            ],
            None,
        ),
        (
            "race",
            0,
            2,
            [
                {
                    "index": 0,
                    "round": 1,
                    "status": "green",
                    "model_sent": models.RACE_MODEL,
                },
                {
                    "index": 0,
                    "round": 2,
                    "status": "green",
                    "model_sent": models.KIMI_MODEL,
                },
            ],
            models.KIMI_MODEL.rsplit("/", 1)[-1],
        ),
    ],
)
def test_sanitize_result_model_metadata(
    mode: str,
    winner: int,
    winning_round: int,
    lanes: list[dict[str, str | int]],
    expected: str | None,
) -> None:
    event = web.sanitize_event(
        {
            "type": "result",
            "fixed": True,
            "seconds": 1.0,
            "usd_total": 0.01,
            "winner": winner,
            "winning_round": winning_round,
            "lanes": lanes,
        },
        mode,
    )
    if expected is None:
        assert "model_sent" not in event
    else:
        assert event["model_sent"] == expected
    assert "private/secret-token" not in json.dumps(event)


def test_index_serves_broadcast_assets_and_static_files() -> None:
    async def scenario() -> None:
        app = web.create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://localhost"
        ) as async_client:
            index = await async_client.get("/")
            assert index.status_code == 200
            assert index.headers["content-type"].startswith("text/html")
            html = index.text
            lowered = html.lower()
            assert "broadcast" in lowered
            assert 'id="broadcast-toggle"' in html
            assert 'id="broadcast"' in html
            assert 'id="broadcast-play"' in html
            assets = {
                match.group(1)
                for match in re.finditer(r'(?:src|href)="([^"]+)"', html)
                if match.group(1).endswith((".js", ".css"))
            }
            assert any(url.endswith(".js") for url in assets)
            assert any(url.endswith(".css") for url in assets)
            for url in assets:
                response = await async_client.get(url)
                assert response.status_code == 200, url

    asyncio.run(scenario())


def test_diff_rows_use_file_line_numbers(tmp_path):
    (tmp_path / "m.py").write_text("a\nb\nc\nd\ne\nf\n")
    blocks = [
        web.sandbox.EditBlock(path="m.py", search=("b",), replacement=("b", "x")),
        web.sandbox.EditBlock(path="m.py", search=("e",), replacement=("E",)),
    ]
    metas = [r["text"] for r in web._diff_rows(blocks, str(tmp_path)) if r["type"] == "meta"]
    assert metas == ["@@ -2,1 +2,2 @@", "@@ -5,1 +6,1 @@"]
    assert next(r["text"] for r in web._diff_rows(blocks) if r["type"] == "meta") == "@@ -1,1 +1,2 @@"
