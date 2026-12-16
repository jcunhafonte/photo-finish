import asyncio
import json
from types import SimpleNamespace

import pytest

from eval import benchmark


def _fixtures(tmp_path, count):
    return [
        {
            "id": f"fx{i}",
            "root": str(tmp_path),
            "node": "tests/test_x.py::test_x",
            "source": "mod.py",
            "pythonpath": "",
            "min_passed": 1,
            "holdout": str(tmp_path / "holdout.py"),
        }
        for i in range(count)
    ]


def _record(fixture, arm):
    return {
        "arm": arm[0],
        "fixture": fixture["id"],
        "fixed": False,
        "seconds": 1.0,
        "usd_total": 0.5,
        "failure": None,
        "failure_class": None,
        "lanes": [
            {"usd": 0.2, "cost_source": "reported"},
            {"usd": 0.2, "cost_source": "estimate"},
            {"usd": 0.1, "cost_source": "reserved"},
        ],
        "hidden": None,
        "infra": False,
    }


def _args(tmp_path, workspace, output):
    return SimpleNamespace(
        workspace=str(workspace),
        output=str(output),
        ledger_start=0.0,
        arms=None,
    )


def test_run_covers_every_fixture_and_arm(tmp_path, monkeypatch):
    fixtures = _fixtures(tmp_path, 3)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "fixtures.json").write_text(json.dumps(fixtures))

    calls = []

    async def fake_run_arm(fixture, arm):
        calls.append((fixture["id"], arm[0]))
        return _record(fixture, arm)

    monkeypatch.setattr(benchmark, "run_arm", fake_run_arm)
    monkeypatch.setattr(benchmark, "RESERVE_USD", 0.0)
    monkeypatch.setattr(benchmark, "ARM_RESERVE_USD", 0.0)

    output = tmp_path / "out" / "records.jsonl"
    output.parent.mkdir()
    args = _args(tmp_path, workspace, output)

    with open(output, "x", encoding="utf-8") as out:
        asyncio.run(benchmark._run(args, out))

    arm_names = [arm[0] for arm in benchmark.ARMS]
    for idx, fixture in enumerate(fixtures):
        expected = arm_names[idx % 4:] + arm_names[: idx % 4]
        got = [arm for fid, arm in calls if fid == fixture["id"]]
        assert got == expected

    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert len(records) == len(fixtures) * len(benchmark.ARMS)

    results = json.loads((output.parent / "results.json").read_text())
    assert set(results) == set(arm_names)
    for summary in results.values():
        assert summary["usd_total"] == pytest.approx(0.5 * len(fixtures))
        assert summary["usd_reported"] == pytest.approx(0.2 * len(fixtures))
        assert summary["usd_estimated"] == pytest.approx(0.2 * len(fixtures))
        assert summary["usd_reserved"] == pytest.approx(0.1 * len(fixtures))


def test_run_stops_at_cost_cap(tmp_path, monkeypatch):
    fixtures = _fixtures(tmp_path, 3)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "fixtures.json").write_text(json.dumps(fixtures))

    calls = []

    async def fake_run_arm(fixture, arm):
        calls.append((fixture["id"], arm[0]))
        return _record(fixture, arm)

    monkeypatch.setattr(benchmark, "run_arm", fake_run_arm)
    monkeypatch.setattr(benchmark, "RESERVE_USD", 0.0)
    monkeypatch.setattr(benchmark, "ARM_RESERVE_USD", 0.0)
    monkeypatch.setattr(benchmark, "CAP_USD", 1.0)

    output = tmp_path / "out" / "records.jsonl"
    output.parent.mkdir()
    args = _args(tmp_path, workspace, output)

    with open(output, "x", encoding="utf-8") as out:
        asyncio.run(benchmark._run(args, out))

    # The per-arm checkpoint stops once the ledger reaches the cap, so only
    # the first two arms of the first fixture run.
    assert [fid for fid, _ in calls] == [fixtures[0]["id"]] * 2


def test_run_rejects_empty_fixtures(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "fixtures.json").write_text("[]")

    called = []

    async def fake_run_arm(fixture, arm):
        called.append(arm)
        return _record(fixture, arm)

    monkeypatch.setattr(benchmark, "run_arm", fake_run_arm)

    output = tmp_path / "out" / "records.jsonl"
    output.parent.mkdir()
    args = _args(tmp_path, workspace, output)

    with (
        open(output, "x", encoding="utf-8") as out,
        pytest.raises(SystemExit) as excinfo,
    ):
        asyncio.run(benchmark._run(args, out))

    assert "fixtures" in str(excinfo.value).lower()
    assert called == []


def test_auto_photo_finish_races_auto_and_race(tmp_path, monkeypatch):
    fixture = _fixtures(tmp_path, 1)[0]
    arm = ("auto-photo-finish", "race", 8, 2, None)

    async def fake_run_repair(args):
        if args.mode == "auto":
            await asyncio.sleep(0.02)
            return {
                "fixed": True,
                "seconds": 2.0,
                "usd_total": 0.3,
                "failure": None,
                "failure_class": None,
                "lanes": [{"usd": 0.3, "cost_source": "reported"}],
                "patch": "auto-patch",
            }
        await asyncio.sleep(0.01)
        return {
            "fixed": True,
            "seconds": 1.0,
            "usd_total": 0.7,
            "failure": None,
            "failure_class": None,
            "lanes": [{"usd": 0.7, "cost_source": "reported"}],
            "patch": "race-patch",
        }

    async def fake_score_hidden(fixture, args, result, record):
        record["hidden"] = True

    monkeypatch.setattr(benchmark, "run_repair", fake_run_repair)
    monkeypatch.setattr(benchmark, "_score_hidden", fake_score_hidden)

    record = asyncio.run(benchmark.run_arm(fixture, arm))

    assert record["arm"] == "auto-photo-finish"
    assert record["fixed"] is True
    assert record["winner_mode"] == "race"
    assert record["usd_total"] == pytest.approx(1.0)
    assert record["seconds"] == pytest.approx(1.0)
    assert record["hidden"] is True
    assert [lane["mode"] for lane in record["lanes"]] == ["race", "auto"]
    assert sum(lane["usd"] for lane in record["lanes"]) == pytest.approx(1.0)


def test_auto_photo_finish_skips_unfixed_first_completion(tmp_path, monkeypatch):
    fixture = _fixtures(tmp_path, 1)[0]
    arm = ("auto-photo-finish", "race", 8, 2, None)

    async def fake_run_repair(args):
        if args.mode == "auto":
            await asyncio.sleep(0.02)
            return {
                "fixed": True,
                "seconds": 2.0,
                "usd_total": 0.3,
                "failure": None,
                "failure_class": None,
                "lanes": [{"usd": 0.3, "cost_source": "reported"}],
                "patch": "auto-patch",
            }
        await asyncio.sleep(0.01)
        return {
            "fixed": False,
            "seconds": 1.0,
            "usd_total": 0.7,
            "failure": "boom",
            "failure_class": "test",
            "lanes": [{"usd": 0.7, "cost_source": "reported"}],
            "patch": None,
        }

    async def fake_score_hidden(fixture, args, result, record):
        record["hidden"] = True

    monkeypatch.setattr(benchmark, "run_repair", fake_run_repair)
    monkeypatch.setattr(benchmark, "_score_hidden", fake_score_hidden)

    record = asyncio.run(benchmark.run_arm(fixture, arm))

    assert record["fixed"] is True
    assert record["winner_mode"] == "auto"
    assert record["usd_total"] == pytest.approx(1.0)
    assert record["seconds"] == pytest.approx(2.0)
    assert record["hidden"] is True


def test_arms_race_eight_dispatches_explicit_race_arm(tmp_path, monkeypatch):
    fixtures = _fixtures(tmp_path, 1)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "fixtures.json").write_text(json.dumps(fixtures))

    calls = []

    async def fake_run_arm(fixture, arm):
        calls.append((fixture["id"], arm))
        return _record(fixture, arm)

    monkeypatch.setattr(benchmark, "run_arm", fake_run_arm)
    monkeypatch.setattr(benchmark, "RESERVE_USD", 0.0)
    monkeypatch.setattr(benchmark, "ARM_RESERVE_USD", 0.0)

    output = tmp_path / "out" / "records.jsonl"
    output.parent.mkdir()
    args = _args(tmp_path, workspace, output)
    args.arms = ["race-eight"]

    with open(output, "x", encoding="utf-8") as out:
        asyncio.run(benchmark._run(args, out))

    # Only the explicitly selected arm runs, and it is dispatched with the
    # race mode, 8 attempts, and 2 rounds from RACE_EIGHT.
    assert len(calls) == 1
    fid, arm = calls[0]
    assert fid == fixtures[0]["id"]
    assert arm == ("race-eight", "race", 8, 2, None)
    assert arm[1] == "race"
    assert arm[2] == 8
    assert arm[3] == 2
