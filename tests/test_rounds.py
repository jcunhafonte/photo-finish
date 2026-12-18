import argparse
import asyncio
from pathlib import Path

import photo_finish

NODE = "tests/test_mod.py::test_value"
REPRO_FAILURE = f"FAILED {NODE} - assert 1 == 3\n"
ROUND_FAILURE = f"FAILED {NODE} - assert 2 == 3\n"


def _block(search, replacement):
    return (
        "FILE: mod.py\n"
        "<<<<<<< SEARCH\n"
        f"{search}\n"
        "=======\n"
        f"{replacement}\n"
        ">>>>>>> REPLACE\n"
    )


def _fixture(root):
    (root / "tests").mkdir()
    (root / "mod.py").write_text("value = 1\n")
    (root / "tests" / "test_mod.py").write_text(
        "from mod import value\n\n"
        "def test_value():\n"
        "    assert value == 3\n"
    )


def _args(root, mode="auto"):
    return argparse.Namespace(
        root=str(root),
        test=NODE,
        source=["mod.py"],
        image="offline",
        pythonpath=".",
        mode=mode,
        edit_format="blocks",
        output=str(root / "result.json"),
        min_passed=1,
        max_rounds=2,
    )


def _stub_pytest(monkeypatch):
    runs = []

    async def fake_pytest_run(dest, image, pythonpath, test):
        source = (Path(dest) / "mod.py").read_text()
        runs.append((test, source))
        if "value = 3" in source:
            return 0, "1 passed"
        if "value = 2" in source:
            return 1, ROUND_FAILURE
        return 1, REPRO_FAILURE

    monkeypatch.setattr(photo_finish, "pytest_run", fake_pytest_run)
    return runs


def _without_reference(runs):
    """Drop the one full-suite reference run on the unfixed copy; keep the order of the rest."""
    ref = [i for i, (test, src) in enumerate(runs) if test is None and "value = 3" not in src and "value = 2" not in src]
    assert len(ref) == 1
    return [test for i, (test, _) in enumerate(runs) if i != ref[0]]


def _is_kimi(override):
    return bool(override and "kimi" in str(override).lower())


def _round_numbers(events):
    return {
        event["round"]
        for event in events
        if isinstance(event, dict) and "round" in event
    }


def test_run_repair_retries_with_kimi_and_feedback(tmp_path, monkeypatch):
    _fixture(tmp_path)
    runs = _stub_pytest(monkeypatch)
    calls = []
    events = []

    async def fake_suggest(client, mode, ctx, idx, rec, **kwargs):
        override = kwargs.get("model_override")
        calls.append((override, ctx))
        replacement = "value = 3" if _is_kimi(override) else "value = 2"
        return _block("value = 1", replacement)

    monkeypatch.setattr(photo_finish.models, "suggest", fake_suggest)
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "offline")
    assert photo_finish.repro_ok(1, REPRO_FAILURE, NODE) == (True, "")

    result = asyncio.run(
        photo_finish.run_repair(
            _args(tmp_path, mode="race"), emit=events.append
        )
    )

    assert result["fixed"] is True
    assert result["winner"] is not None
    assert "value = 3" in result["patch"]
    kimi = [i for i, (override, _) in enumerate(calls) if _is_kimi(override)]
    assert kimi
    assert kimi[0] > 0
    assert ROUND_FAILURE in calls[kimi[0]][1]
    assert _round_numbers(events) == {1, 2}
    assert _without_reference(runs) == [NODE, NODE, NODE, None]
    lane_runs = [src for test, src in runs if "value = 2" in src or "value = 3" in src]
    assert "value = 2" in lane_runs[0]
    assert "value = 3" in lane_runs[1]
    assert "value = 3" in lane_runs[2]
    assert (tmp_path / "mod.py").read_text() == "value = 1\n"


def test_run_repair_first_green_skips_kimi_and_cancels_race(tmp_path, monkeypatch):
    _fixture(tmp_path)
    runs = _stub_pytest(monkeypatch)
    overrides = []
    events = []

    async def fake_suggest(client, mode, ctx, idx, rec, **kwargs):
        overrides.append(kwargs.get("model_override"))
        if idx:
            await asyncio.sleep(10)
        return _block("value = 1", "value = 3")

    monkeypatch.setattr(photo_finish.models, "suggest", fake_suggest)
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "offline")
    args = _args(tmp_path, mode="race")

    async def run():
        result = await photo_finish.run_repair(args, emit=events.append)
        await asyncio.sleep(0)
        current = asyncio.current_task()
        assert all(
            task.done()
            for task in asyncio.all_tasks()
            if task is not current
        )
        return result

    result = asyncio.run(run())

    assert result["fixed"] is True
    assert result["winner"] == 0
    assert overrides
    assert not any(_is_kimi(override) for override in overrides)
    assert _round_numbers(events) == {1}
    assert _without_reference(runs) == [NODE, NODE, None]
    assert (tmp_path / "mod.py").read_text() == "value = 1\n"
