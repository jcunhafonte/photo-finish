import asyncio
import json
import math
import sys

import pytest
from fastapi.testclient import TestClient

import models
import photo_finish
import web

LT, EQ, GT = chr(60) * 7, chr(61) * 7, chr(62) * 7


def _events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setattr(web.config, "root", str(tmp_path))
    monkeypatch.setattr(web.config, "test", "tests/test_x.py::test_y")
    monkeypatch.setattr(web.config, "source", ["m.py"])
    monkeypatch.setattr(web.config, "workspace", None)
    monkeypatch.setattr(web.config, "live_demos", False)
    monkeypatch.setattr(web.config, "boltons_fixture", None)
    return tmp_path


def _client():
    return TestClient(web.create_app(), base_url="http://localhost")


# ---- helpers -------------------------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [(1, 1.0), (2.5, 2.5), (True, None), ("1", None), (None, None), (math.inf, None), (math.nan, None), (10**400, None)],
)
def test_safe_number(value, expected):
    assert web._safe_number(value) == expected


@pytest.mark.parametrize("value,expected", [(3, 3), (-1, 0), (True, 0), (1.5, 0), (None, 0)])
def test_safe_index(value, expected):
    assert web._safe_index(value) == expected


@pytest.mark.parametrize(
    "failure,expected",
    [
        (None, None),
        (5, None),
        ("repro: expected rc=1, got 0", "Reproduction already passes"),
        ("Repro: collection error", "Test collection failed"),
        ("repro: missing named FAILED", "Named test not found"),
        ("setup: FIREWORKS_NEXUS_API_KEY not set", "Export FIREWORKS_NEXUS_API_KEY and retry"),
        ("setup: docker daemon unreachable", "Docker unavailable"),
        ("setup: something else", None),
        ("lanes exhausted /secret/path", None),
    ],
)
def test_failure_diagnostic(failure, expected):
    assert web._failure_diagnostic({"failure": failure}) == expected


def _lane(index=2, rnd=1, status="green", model=models.RACE_MODEL):
    return {"index": index, "round": rnd, "status": status, "model_sent": model}


def test_winning_model_picks_matching_green_lane():
    result = {"lanes": ["junk", _lane(1), _lane(2, rnd=2), _lane(2, status="red"), _lane(2, model="other"), _lane(2, rnd=1, model=models.KIMI_MODEL)]}
    assert web._winning_model(result, 2, 1) == "kimi-k3p1-pro-ultrafast"
    assert web._winning_model({"lanes": None}, 0, 1) is None
    assert web._winning_model({"lanes": [{"index": True, "round": 1, "status": "green", "model_sent": models.RACE_MODEL}]}, 1, 1) is None
    assert web._winning_model({"lanes": [_lane(0, rnd=True)]}, 0, 1) is None


def test_result_event_fixed_race():
    result = {
        "fixed": True, "seconds": 3.5, "usd_total": 0.04, "winner": 2, "winning_round": 1,
        "passed_tests": 441, "lanes": [_lane(2)], "patch": "secret", "failure": "/home/me",
    }
    event = web._result_event(result, "race")
    assert event == {
        "type": "result", "mode": "race", "fixed": True, "seconds": 3.5, "usd_total": 0.04,
        "failure": None, "winner": 2, "winning_round": 1, "model_sent": "deepseek-v4p1-flash-1017-ultrafast",
        "passed_tests": 441,
    }


def test_result_event_rejects_bad_winner_and_hides_model_for_auto():
    event = web._result_event({"fixed": True, "winner": 9, "winning_round": 4, "passed_tests": -1}, "race")
    assert "winner" not in event and "winning_round" not in event and "passed_tests" not in event
    event = web._result_event({"fixed": True, "winner": 2, "winning_round": 1, "lanes": [_lane(2)]}, "auto")
    assert "model_sent" not in event


def test_result_event_failure_and_garbage():
    assert web._result_event("nope", "auto") == {
        "type": "result", "mode": "auto", "fixed": False, "seconds": None, "usd_total": None, "failure": "Repair failed",
    }
    event = web._result_event({"fixed": "yes", "failure": "setup: docker down"}, "race")
    assert event["fixed"] is False and event["diagnostic"] == "Docker unavailable"


def test_safe_text_and_code_sanitizer():
    assert web._safe_text("a\tb\nc\r")
    assert not web._safe_text("a\x1bb")
    assert not web._safe_text("x\u202ey")
    raw = "ok\x00\x1b[31m\x7f\x85\u202e\u2066 done\n\tend"
    assert web._sanitize_code_text(raw) == "ok[31m done\n\tend"


@pytest.mark.parametrize(
    "test,expected",
    [
        ("", "Configured pytest test"),
        (None, "Configured pytest test"),
        ("tests/test_x.py::TestA::test_b[1-2]", "tests/test_x.py::TestA::test_b[1-2]"),
        ("tests\\test_x.py::t", "tests/test_x.py::t"),
        ("/repo/tests/test_x.py::t", "tests/test_x.py::t"),
        ("/elsewhere/tests/test_x.py::t", "Configured pytest test"),
        ("tests//x.py::t", "Configured pytest test"),
        ("tests/./x.py::t", "Configured pytest test"),
        ("tests/x y.py::t", "Configured pytest test"),
        ("tests/x.py::", "Configured pytest test"),
        ("tests/x.py::t<script>", "Configured pytest test"),
        ("tests/x.py", "tests/x.py"),
    ],
)
def test_safe_test_node_id(test, expected):
    assert web._safe_test_node_id(test, "/repo") == expected


def test_changed_spans():
    assert web._changed_spans("return a", "return b") == ([[7, 8]], [[7, 8]])
    assert web._changed_spans("x" * 600, "y") == ([], [])
    assert web._changed_spans("ab", "ab") == ([], [])


def _block_patch(search, replace, path="m.py"):
    return f"FILE: {path}\n{LT} SEARCH\n" + "\n".join(search) + f"\n{EQ}\n" + "\n".join(replace) + f"\n{GT} REPLACE\n"


def test_patch_event_insert_delete_and_unpaired_replace():
    patch = _block_patch(["a", "b", "c", "d"], ["a", "NEW", "c"])
    event = web._patch_event({"fixed": True, "patch": patch, "passed_tests": 3}, ["m.py"])
    types = [row["type"] for row in event["lines"]]
    assert types[:2] == ["file", "meta"]
    assert event["passed_tests"] == 3
    assert {"type": "remove", "text": "d", "oldNumber": 4} in event["lines"]
    unpaired = _block_patch(["a", "b"], ["x", "y", "z"])
    rows = web._patch_event({"fixed": True, "patch": unpaired}, ["m.py"])["lines"]
    assert all("changed" not in row for row in rows)
    inserted = _block_patch(["a"], ["a", "b"])
    rows = web._patch_event({"fixed": True, "patch": inserted}, ["m.py"])["lines"]
    assert {"type": "add", "text": "b", "newNumber": 2} in rows


def test_patch_event_skips_no_op_blocks():
    patch = _block_patch(["a"], ["a"]) + _block_patch(["b"], ["c"])
    rows = web._patch_event({"fixed": True, "patch": patch}, ["m.py"])["lines"]
    assert [r for r in rows if r["type"] == "file"] == [{"type": "file", "text": "m.py"}]


@pytest.mark.parametrize(
    "result",
    [
        None,
        {"fixed": False, "patch": "x"},
        {"fixed": True, "patch": 5},
        {"fixed": True, "patch": "x" * 32001},
        {"fixed": True, "patch": "FILE: m.py\x1b"},
        {"fixed": True, "patch": "not blocks"},
        {"fixed": True, "patch": _block_patch(["a"], ["b"], path="other.py")},
    ],
)
def test_patch_event_rejects(result):
    assert web._patch_event(result, ["m.py"]) is None


def test_patch_event_empty_block_list(monkeypatch):
    monkeypatch.setattr(web.sandbox, "parse_blocks", lambda patch, sources: [])
    assert web._patch_event({"fixed": True, "patch": "x"}, ["m.py"]) is None


# ---- sanitize_event ------------------------------------------------------


def test_sanitize_stage_events():
    assert web.sanitize_event({"type": "stage", "stage": "/etc/passwd"}, "race") == {"type": "stage", "mode": "race", "stage": "update"}
    ready = {"type": "stage", "stage": "ready", "excerpt": web._READY_EXCERPT}
    assert web.sanitize_event(ready, "race", stream_code=True)["excerpt"] == web._READY_EXCERPT
    assert "excerpt" not in web.sanitize_event(ready, "race", stream_code=False)
    assert "excerpt" not in web.sanitize_event(ready, "auto", stream_code=True)
    assert "excerpt" not in web.sanitize_event(dict(ready, excerpt="leak"), "race", stream_code=True)


def test_sanitize_lane_duplicate_and_failure_class():
    event = {
        "type": "lane", "index": 3, "round": 2, "status": "cancel", "seconds": 1, "usd": 0.1,
        "diagnostic": "duplicate_patch", "duplicate_of": 1, "duplicate_round": 1, "failure_class": "bad_edit",
        "reason": "/secret",
    }
    out = web.sanitize_event(event, "race")
    assert out["reason"] == "cancelled"
    assert out["duplicate_of"] == 1 and out["duplicate_round"] == 1
    assert out["failure_class"] == "bad_edit"
    assert "/secret" not in json.dumps(out)
    bad = dict(event, duplicate_of=8, failure_class="other", status="weird")
    out = web.sanitize_event(bad, "race")
    assert "duplicate_of" not in out and "failure_class" not in out
    assert out["status"] == "unknown" and out["reason"] == "update"
    assert "duplicate_of" not in web.sanitize_event(event, "auto")


def test_sanitize_lane_code():
    base = {"type": "lane_code", "index": 0, "round": 1, "text": "x = 1\x1b", "seconds": 0.5, "hypothesis": "off by one"}
    out = web.sanitize_event(base, "race")
    assert out == {"type": "lane_code", "mode": "race", "round": 1, "index": 0, "seconds": 0.5, "text": "x = 1", "hypothesis": "off by one"}
    assert len(web.sanitize_event(dict(base, text="y" * 5000), "race")["text"]) == photo_finish.CODE_SNIPPET_MAX
    assert "hypothesis" not in web.sanitize_event(dict(base, hypothesis="bad\x1b"), "race")
    assert len(web.sanitize_event(dict(base, hypothesis="h" * 500), "race")["hypothesis"]) == 120
    for bad in ({"index": 8}, {"index": True}, {"round": 0}, {"round": 4}, {"text": None}, {"text": "\x1b\x00"}):
        assert web.sanitize_event(dict(base, **bad), "race") is None
    assert web.sanitize_event(base, "auto") is None


def test_long_search_block_keeps_its_replace_part():
    # A Boltons edit repeats a whole function in SEARCH; the 480-character cap
    # used to cut the REPLACE part off, so lanes showed "Change not captured".
    search = "".join(f"    line_{i} = {i}\n" for i in range(40))
    text = "<<<<<<< SEARCH\n" + search + "=======\n" + search.replace("line_39 = 39", "line_39 = 0") + ">>>>>>> REPLACE"
    assert len(text) > 480
    event = {"type": "lane_code", "index": 0, "round": 1, "text": text, "seconds": 0.5}
    out = web.sanitize_event(event, "race")
    assert out["text"].endswith(">>>>>>> REPLACE")
    assert "line_39 = 0" in out["text"]


def test_sanitize_other_events():
    assert web.sanitize_event({"type": "error", "message": "/secret"}, "auto") == {"type": "error", "mode": "auto", "message": "Run failed"}
    assert web.sanitize_event({"type": "cancelled"}, "race") == {"type": "cancelled", "mode": "race"}
    assert web.sanitize_event({"type": "mystery"}, "race") is None
    assert web.sanitize_event("nope", "race") is None
    assert web.sanitize_event({"type": "result", "fixed": False}, "race")["type"] == "result"


# ---- _run_mode -----------------------------------------------------------


def _settings(tmp_path):
    return web.argparse.Namespace(root=str(tmp_path), test="tests/t.py::x", source=("m.py",), pythonpath=".", image="img", min_passed=1, max_rounds=2)


def _drain(queue):
    items = []
    while not queue.empty():
        items.append(queue.get_nowait())
    return items


def test_run_mode_crash_emits_generic_error(tmp_path, monkeypatch):
    async def boom(args, emit):
        emit({"type": "lane", "index": 0, "status": "running"})
        raise RuntimeError("/private/path leaked")

    monkeypatch.setattr(web, "run_repair", boom)

    async def go():
        queue = asyncio.Queue()
        await web._run_mode("race", _settings(tmp_path), queue)
        return _drain(queue)

    items = asyncio.run(go())
    assert items[-1] is None
    assert {"type": "error", "mode": "race", "message": "Run failed"} in items
    assert "leaked" not in json.dumps(items[:-1])


def test_run_mode_passes_settings_and_emits_patch(tmp_path, monkeypatch):
    seen = {}

    async def repair(args, emit):
        seen.update(vars(args))
        emit({"type": "mystery"})  # dropped
        return {"fixed": True, "patch": _block_patch(["a"], ["b"])}

    monkeypatch.setattr(web, "run_repair", repair)

    async def go():
        queue = asyncio.Queue()
        await web._run_mode("race", _settings(tmp_path), queue)
        return _drain(queue)

    items = asyncio.run(go())
    assert [i["type"] for i in items[:-1]] == ["result", "patch"]
    assert seen["edit_format"] == "blocks" and seen["source"] == ["m.py"]
    assert seen["stream_code"] is False and seen["lane_semaphore"] is None


def test_run_mode_cancel_still_closes_queue(tmp_path, monkeypatch):
    async def slow(args, emit):
        await asyncio.sleep(10)

    monkeypatch.setattr(web, "run_repair", slow)

    async def go():
        queue = asyncio.Queue()
        task = asyncio.create_task(web._run_mode("auto", _settings(tmp_path), queue))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return _drain(queue)

    assert asyncio.run(go()) == [None]


# ---- HTTP endpoints ------------------------------------------------------


def test_index_and_standings_pages(configured):
    with _client() as client:
        index = client.get("/")
        assert index.status_code == 200 and "<html" in index.text.lower()
        standings = client.get("/standings")
        assert standings.status_code == 200 and "Standings" in standings.text


@pytest.mark.parametrize("name", ["demo-breakit.json", "demo-stadium.json", "demo-featured.json", "demo-judges.json"])
def test_demo_replays_are_served_as_valid_json(configured, name):
    with _client() as client:
        response = client.get(f"/static/{name}")
    assert response.status_code == 200
    data = response.json()
    assert data  # non-empty recording


def test_static_traversal_is_blocked(configured):
    with _client() as client:
        assert client.get("/static/../web.py").status_code == 404
        assert client.get("/static/%2e%2e/web.py").status_code == 404


def test_race_info_flags(configured, monkeypatch, tmp_path):
    monkeypatch.setattr(web.config, "live_demos", True)
    monkeypatch.setattr(web.config, "boltons_fixture", tmp_path)
    monkeypatch.setattr(web.config, "workspace", tmp_path)
    with _client() as client:
        info = client.get("/race-info").json()
    assert info == {
        "test": "tests/test_x.py::test_y",
        "workspace_enabled": True,
        "live_demos_enabled": True,
        "boltons_breakit_enabled": True,
    }


def test_race_info_minimal(configured):
    with _client() as client:
        assert client.get("/race-info").json() == {"test": "tests/test_x.py::test_y"}


def test_run_streams_both_modes_and_resets(configured, monkeypatch):
    calls = []

    async def run_mode(mode, settings, queue):
        calls.append(mode)
        queue.put_nowait({"type": "stage", "mode": mode, "stage": "done"})
        queue.put_nowait(None)

    monkeypatch.setattr(web, "_run_mode", run_mode)
    with _client() as client:
        first = client.post("/run", headers={"X-Race-Request": "1"})
        second = client.post("/run", headers={"X-Race-Request": "1"})
    assert first.status_code == 200 and second.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    assert "x-photo-finish-test" not in first.headers  # default settings: no label header
    assert sorted(e["mode"] for e in _events(first)) == ["auto", "race"]
    assert sorted(calls) == ["auto", "auto", "race", "race"]


def test_run_error_in_setup_releases_lock(configured, monkeypatch, tmp_path):
    monkeypatch.setattr(web.config, "workspace", tmp_path)

    async def run_mode(mode, settings, queue):
        queue.put_nowait(None)

    monkeypatch.setattr(web, "_run_mode", run_mode)
    with _client() as client:
        bad = client.post("/run", headers={"X-Race-Request": "1"}, content=b"{oops", )
        bad_json = client.post("/run", headers={"X-Race-Request": "1", "content-type": "application/json"}, content=b"{oops")
        ok = client.post("/run", headers={"X-Race-Request": "1"})
    assert bad.status_code == 200  # non-JSON body falls back to configured defaults
    assert bad_json.status_code == 400
    assert ok.status_code == 200  # lock released after the 400


# ---- /live-demo ----------------------------------------------------------


def test_live_demo_disabled_is_404(configured):
    with _client() as client:
        assert client.post("/live-demo?mode=breakit", headers={"X-Race-Request": "1"}).status_code == 404


@pytest.mark.parametrize(
    "query,headers,code,detail",
    [
        ("mode=breakit", {}, 403, "X-Race-Request"),
        ("mode=other", {"X-Race-Request": "1"}, 400, "Unknown mode"),
        ("mode=breakit&fixture=evil", {"X-Race-Request": "1"}, 400, "Unknown fixture"),
        ("mode=stadium&fixture=boltons", {"X-Race-Request": "1"}, 400, "requires breakit"),
        ("mode=breakit&fixture=boltons", {"X-Race-Request": "1"}, 400, "not configured"),
    ],
)
def test_live_demo_validation(configured, monkeypatch, query, headers, code, detail):
    monkeypatch.setattr(web.config, "live_demos", True)
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "unit-test-key")
    with _client() as client:
        response = client.post(f"/live-demo?{query}", headers=headers)
    assert response.status_code == code
    assert detail in response.json()["detail"]


def test_live_demo_requires_key(configured, monkeypatch):
    monkeypatch.setattr(web.config, "live_demos", True)
    monkeypatch.delenv("FIREWORKS_NEXUS_API_KEY", raising=False)
    with _client() as client:
        response = client.post("/live-demo?mode=breakit", headers={"X-Race-Request": "1"})
    assert response.status_code == 400 and "FIREWORKS_NEXUS_API_KEY" in response.json()["detail"]


def test_live_demo_streams_and_passes_fixture(configured, monkeypatch, tmp_path):
    import live_demos

    monkeypatch.setattr(web.config, "live_demos", True)
    monkeypatch.setattr(web.config, "boltons_fixture", tmp_path)
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "unit-test-key")
    seen = []

    async def fake_stream(mode, settings, run_mode, fixture="toy"):
        seen.append((mode, fixture, settings.boltons_fixture, run_mode is web._run_mode))
        yield {"type": "demo", "mode": mode}

    monkeypatch.setattr(live_demos, "stream", fake_stream)
    with _client() as client:
        toy = client.post("/live-demo?mode=stadium", headers={"X-Race-Request": "1"})
        boltons = client.post("/live-demo?mode=breakit&fixture=boltons", headers={"X-Race-Request": "1"})
    assert _events(toy) == [{"type": "demo", "mode": "stadium"}]
    assert _events(boltons) == [{"type": "demo", "mode": "breakit"}]
    assert seen == [("stadium", "toy", None, True), ("breakit", "boltons", tmp_path, True)]


def test_live_demo_import_failure_releases_lock(configured, monkeypatch):
    monkeypatch.setattr(web.config, "live_demos", True)
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "unit-test-key")
    monkeypatch.setitem(sys.modules, "live_demos", None)  # import raises ImportError

    async def run_mode(mode, settings, queue):
        queue.put_nowait(None)

    monkeypatch.setattr(web, "_run_mode", run_mode)
    with TestClient(web.create_app(), base_url="http://localhost", raise_server_exceptions=False) as client:
        failed = client.post("/live-demo?mode=breakit", headers={"X-Race-Request": "1"})
        after = client.post("/run", headers={"X-Race-Request": "1"})
    assert failed.status_code == 500
    assert after.status_code == 200


# ---- main() --------------------------------------------------------------


def test_main_configures_and_runs(monkeypatch, tmp_path):
    ran = {}
    monkeypatch.setattr(web.uvicorn, "run", lambda app, host, port: ran.update(host=host, port=port))
    for attr in ("root", "test", "source", "workspace", "live_demos", "boltons_fixture", "port"):
        monkeypatch.setattr(web.config, attr, getattr(web.config, attr))
    (tmp_path / "ws").mkdir()
    (tmp_path / "bf").mkdir()
    monkeypatch.setattr(sys, "argv", [
        "web.py", "--root", str(tmp_path), "--test", "tests/t.py::x", "--source", "a.py", "--source", "b.py",
        "--port", "9999", "--workspace", str(tmp_path / "ws"), "--boltons-fixture", str(tmp_path / "bf"), "--live-demos",
    ])
    web.main()
    assert ran == {"host": "127.0.0.1", "port": 9999}
    assert web.config.source == ["a.py", "b.py"]
    assert web.config.workspace == (tmp_path / "ws").resolve()
    assert web.config.boltons_fixture == (tmp_path / "bf").resolve()
    assert web.config.live_demos is True


@pytest.mark.parametrize(
    "extra,error",
    [
        (["--workspace", "/definitely/missing"], "--workspace must be an existing directory"),
        (["--workspace", "/"], "filesystem root"),
        (["--boltons-fixture", "/definitely/missing"], "--boltons-fixture must be"),
    ],
)
def test_main_rejects_bad_dirs(monkeypatch, capsys, extra, error):
    monkeypatch.setattr(web.uvicorn, "run", lambda *a, **k: pytest.fail("should not start"))
    monkeypatch.setattr(sys, "argv", ["web.py", "--root", ".", "--test", "t", "--source", "a.py", *extra])
    with pytest.raises(SystemExit):
        web.main()
    assert error in capsys.readouterr().err
