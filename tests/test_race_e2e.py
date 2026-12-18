"""End-to-end races through run_repair on a real broken fixture.

Model replies are scripted per lane, and host pytest stands in for the Docker
sandbox, so every candidate really is applied, guarded and tested.
"""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import models
import photo_finish

SAMPLE = Path(__file__).resolve().parent.parent / "demo" / "watch_sample"
NODE = "tests/test_rates.py::test_discount"
GOOD = "    return max(price_cents - discount_cents, 0)"
BAD = "    return max(price_cents + discount_cents, 0)"
LT, EQ, GT = chr(60) * 7, chr(61) * 7, chr(62) * 7


def block(search, replace, path="rates.py"):
    return f"FILE: {path}\n{LT} SEARCH\n{search}\n{EQ}\n{replace}\n{GT} REPLACE\n"


FIX = block(BAD, GOOD)
FIX_SPACED = block(BAD.replace("+ ", "+  "), GOOD)  # same result, different text
WRONG = block(BAD, "    return max(price_cents * discount_cents, 0)")
SKIPPER = block(BAD, "    import pytest\n    pytest.skip('nope')")
EXITER = block(BAD, "    import sys\n    sys.exit(0)")
MALFORMED = "here is the fix: subtract instead of add"
CHEAT = block(BAD, GOOD, path="tests/test_rates.py")


def _host_pytest(root, node):
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if node:
        cmd.append(node)
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=60, check=False)
    return proc.returncode, proc.stdout + proc.stderr


@pytest.fixture
def broken(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(SAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    rates = root / "rates.py"
    rates.write_text(rates.read_text().replace(GOOD, BAD))
    return root


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "unit-test-key")
    runs = []

    async def fake_pytest(root, image, pythonpath, node=None):
        runs.append(node)
        return await asyncio.to_thread(_host_pytest, root, node)

    monkeypatch.setattr(photo_finish, "pytest_run", fake_pytest)
    return runs


def script(monkeypatch, replies, delays=None, cost=0.001):
    """replies: {(round, index): text} or callable(round, index, ctx, kw) -> text."""
    calls = []

    async def suggest(client, mode, ctx, idx, rec, **kw):
        model = kw.get("model_override") or (models.RACE_MODEL if mode == "race" else models.AUTO_MODEL)
        rnd = 2 if model == models.KIMI_MODEL else 1
        calls.append({"mode": mode, "round": rnd, "index": idx, "ctx": ctx, "kw": kw})
        rec.update(model_sent=model, usd=cost, cost_source="reported", reason="stop")
        await asyncio.sleep((delays or {}).get((rnd, idx), 0))
        text = replies(rnd, idx, ctx, kw) if callable(replies) else replies.get((rnd, idx), "")
        if not text:
            rec["reason"] = "length"
        on_content = kw.get("on_content")
        if on_content and text:
            for i in range(0, len(text), 16):
                on_content(text[i:i + 16])
        return text

    monkeypatch.setattr(models, "suggest", suggest)
    return calls


def args(root, mode="race", **kw):
    values = {
        "root": str(root), "test": NODE, "source": ["rates.py"], "image": "img", "pythonpath": ".",
        "mode": mode, "edit_format": "blocks", "max_rounds": 2, "min_passed": 2,
    }
    values.update(kw)
    return argparse.Namespace(**values)


def repair(a, events=None):
    return asyncio.run(photo_finish.run_repair(a, emit=events.append if events is not None else None))


# ---- race ----------------------------------------------------------------


def test_race_picks_the_only_real_fix_among_bad_lanes(broken, env, monkeypatch):
    replies = {
        (1, 0): "",
        (1, 1): MALFORMED,
        (1, 2): SKIPPER,
        (1, 3): EXITER,
        (1, 4): WRONG,
        (1, 5): CHEAT,
        (1, 6): FIX,
        (1, 7): FIX_SPACED,
    }
    delays = {(1, 6): 0.05, (1, 7): 30}
    script(monkeypatch, replies, delays)
    events = []
    result = repair(args(broken, stream_code=True), events)

    assert result["fixed"] is True
    assert result["winner"] == 6
    assert result["winning_round"] == 1
    assert result["passed_tests"] == 2
    assert GOOD in result["patch"]
    assert result["usd_total"] == pytest.approx(0.008)
    # the working tree is never written
    assert BAD in (broken / "rates.py").read_text()

    lanes = {r["index"]: r for r in result["lanes"]}
    assert lanes[0]["failure_class"] == "bad_edit"
    assert lanes[1]["diagnostic"] == "patch_not_applied"
    assert lanes[2]["diagnostic"] == "guard_rejected" and "skip" in lanes[2]["reason"]
    assert lanes[3]["diagnostic"] == "guard_rejected" and "exit" in lanes[3]["reason"]
    assert lanes[4]["diagnostic"] == "target_failed" and lanes[4]["failure_class"] == "wrong_fix"
    assert lanes[5]["diagnostic"] == "patch_not_applied" and "forbidden" in lanes[5]["reason"]
    assert lanes[6]["status"] == "green"
    assert lanes[7]["reason"] == "cancelled"  # slower duplicate never finished

    stages = [e["stage"] for e in events if e["type"] == "stage"]
    assert stages == ["reproduce", "ready"]
    statuses = [e["status"] for e in events if e["type"] == "lane" and e["index"] == 6]
    assert statuses == ["running", "target", "suite", "green"]
    code = [e for e in events if e["type"] == "lane_code" and e["index"] == 6]
    assert code and code[-1]["text"].startswith("FILE: rates.py")
    assert code[-1]["hypothesis"] == "Update rates.py"


def test_race_marks_identical_results_as_duplicates(broken, env, monkeypatch):
    # lane 0 is right but slow to verify; lane 1 lands the same edit afterwards
    replies = {(1, i): (FIX if i == 0 else FIX_SPACED if i == 1 else WRONG) for i in range(8)}
    script(monkeypatch, replies, delays={(1, 1): 0.01})
    result = repair(args(broken))
    lanes = {r["index"]: r for r in result["lanes"]}
    assert result["winner"] == 0
    assert lanes[1]["diagnostic"] == "duplicate_patch"
    assert (lanes[1]["duplicate_round"], lanes[1]["duplicate_of"]) == (1, 0)


def test_race_retries_with_kimi_and_prior_failure(broken, env, monkeypatch):
    calls = script(monkeypatch, lambda rnd, idx, ctx, kw: FIX if (rnd == 2 and idx == 3) else WRONG if idx == 0 else "")
    result = repair(args(broken))
    assert result["fixed"] and result["winner"] == 3 and result["winning_round"] == 2
    round2 = [c for c in calls if c["round"] == 2]
    assert round2 and all(c["kw"]["model_override"] == models.KIMI_MODEL for c in round2)
    assert all("PRIOR ATTEMPT FAILED: These edits were already tried" in c["ctx"] for c in round2)
    assert all("Attempt 1 [wrong_fix]" in c["ctx"] and WRONG.strip() in c["ctx"] for c in round2)
    assert all("edit" not in r for r in result["lanes"])
    assert all("PRIOR ATTEMPT" not in c["ctx"] for c in calls if c["round"] == 1)
    # dedupe memory spans rounds: round 2 still sees round 1 attempts
    assert len([r for r in result["lanes"] if r["round"] == 1]) == 8


def test_race_gives_up_after_max_rounds_with_ranked_failure(broken, env, monkeypatch):
    script(monkeypatch, lambda rnd, idx, ctx, kw: WRONG if idx == 2 else "")
    result = repair(args(broken, max_rounds=2))
    assert result["fixed"] is False
    assert result["failure_class"] == "wrong_fix"  # outranks bad_edit
    assert "no green candidate" in result["failure"]
    assert "closest: lane 2" in result["failure"]
    assert len(result["lanes"]) == 16
    assert "patch" not in result


def test_race_respects_min_passed(broken, env, monkeypatch):
    script(monkeypatch, {(1, 0): FIX})
    result = repair(args(broken, min_passed=5, max_rounds=1))
    assert result["fixed"] is False
    lane0 = result["lanes"][0]
    assert lane0["diagnostic"] == "suite_failed" and "passed=2 < min=5" in lane0["reason"]


def test_race_rejects_costly_lane(broken, env, monkeypatch):
    script(monkeypatch, {(1, i): FIX for i in range(8)}, cost=models.MAX_REQUEST_USD + 0.01)
    result = repair(args(broken, max_rounds=1))
    assert result["fixed"] is False
    assert all(r["failure_class"] == "infra" for r in result["lanes"])


def test_race_with_lane_semaphore_and_attempts(broken, env, monkeypatch):
    script(monkeypatch, {(1, 1): FIX}, delays={(1, 0): 30, (1, 2): 30})
    events = []
    a = args(broken, attempts=3, max_rounds=1, lane_semaphore=asyncio.Semaphore(2))

    async def go():
        return await photo_finish.run_repair(a, emit=events.append)

    result = asyncio.run(go())
    assert result["fixed"] and result["winner"] == 1
    assert len(result["lanes"]) == 3
    cancelled = [e for e in events if e["type"] == "lane" and e["status"] == "cancelled"]
    assert {e["index"] for e in cancelled} == {0, 2}  # running lane and queued lane


def test_race_initial_model_override(broken, env, monkeypatch):
    calls = script(monkeypatch, {(1, 0): FIX})
    repair(args(broken, max_rounds=1, initial_model=models.STANDARD_MODEL))
    assert all(c["kw"]["model_override"] == models.STANDARD_MODEL for c in calls)


def test_race_unified_diff_path(broken, env, monkeypatch):
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    lines = (broken / "rates.py").read_text().splitlines()
    n = lines.index(BAD) + 1
    diff = (
        "--- a/rates.py\n+++ b/rates.py\n"
        f"@@ -{n},1 +{n},1 @@\n-{BAD}\n+{GOOD}\n"
    )
    stale = diff.replace(BAD, "    return 0")
    script(monkeypatch, {(1, 0): "```diff\n" + diff + "```", (1, 1): diff, (1, 2): stale}, delays={(1, 1): 0.01})
    result = repair(args(broken, edit_format="unified", max_rounds=1))
    lanes = {r["index"]: r for r in result["lanes"]}
    assert result["fixed"] and result["winner"] == 0
    assert lanes[1]["diagnostic"] == "duplicate_patch"
    assert lanes[2]["diagnostic"] == "patch_not_applied"


# ---- auto ----------------------------------------------------------------


def test_auto_runs_lanes_one_at_a_time_and_stops_at_first_green(broken, env, monkeypatch):
    calls = script(monkeypatch, {(1, 0): "", (1, 1): WRONG, (1, 2): FIX, (1, 3): FIX})
    result = repair(args(broken, mode="auto"))
    assert result["fixed"] and result["winner"] == 2
    assert [c["index"] for c in calls] == [0, 1, 2]
    assert all(c["mode"] == "auto" for c in calls)


def test_auto_exhausts_eight_attempts(broken, env, monkeypatch):
    calls = script(monkeypatch, {})
    result = repair(args(broken, mode="auto"))
    assert result["fixed"] is False and len(calls) == 8


# ---- setup failures ------------------------------------------------------


def test_already_green_target_is_reported(broken, env, monkeypatch):
    (broken / "rates.py").write_text((broken / "rates.py").read_text().replace(BAD, GOOD))
    calls = script(monkeypatch, {})
    events = []
    result = repair(args(broken), events)
    assert result["fixed"] is False and calls == []
    assert result["failure"].startswith("repro: expected rc=1, got 0")
    assert events[-1] == {"type": "stage", "stage": "failed"}
    assert "already passes" in photo_finish.no_fix_hint(result)


def test_missing_key_stops_before_models(broken, env, monkeypatch):
    monkeypatch.delenv("FIREWORKS_NEXUS_API_KEY")
    calls = script(monkeypatch, {})
    result = repair(args(broken))
    assert result["failure"] == "setup: FIREWORKS_NEXUS_API_KEY not set" and calls == []
    assert "FIREWORKS_NEXUS_API_KEY is not set" in photo_finish.no_fix_hint(result)


@pytest.mark.parametrize("source,expected", [("missing.py", "rejected"), ("empty.py", "is empty")])
def test_bad_sources_stop_before_models(broken, env, monkeypatch, source, expected):
    (broken / "empty.py").write_text("  \n")
    script(monkeypatch, {})
    result = repair(args(broken, source=[source]))
    assert result["failure_class"] == "infra" and expected in result["failure"]


def test_timeout_in_reproduction(broken, monkeypatch):
    async def slow(*a):
        return 124, ""

    monkeypatch.setattr(photo_finish, "pytest_run", slow)
    result = repair(args(broken))
    assert result["failure_class"] == "timeout"


def test_setup_crash_is_contained(tmp_path, env):
    result = repair(args(tmp_path / "does-not-exist"))
    assert result["fixed"] is False
    assert result["failure"].startswith("setup: ValueError")
    assert result["failure_class"] == "infra"


@pytest.mark.parametrize(
    "failure,expected",
    [
        ("setup: docker daemon not running", "Docker is unavailable"),
        ("repro: collection error", "could not be collected"),
        ("repro: missing named FAILED", "did not fail as expected"),
        ("no green candidate", "no candidate passed"),
        (None, "no candidate passed"),
    ],
)
def test_no_fix_hints(failure, expected):
    assert expected in photo_finish.no_fix_hint({"failure": failure})


# ---- CLI -----------------------------------------------------------------


def test_cli_writes_json_and_prints_patch(broken, env, monkeypatch, tmp_path, capsys):
    script(monkeypatch, {(1, 0): FIX})
    out = tmp_path / "result.json"
    monkeypatch.setattr(sys, "argv", ["photo_finish.py", "--root", str(broken), "--test", NODE, "--source", "rates.py", "--min-passed", "2", "--max-rounds", "1", "--output", str(out)])
    asyncio.run(photo_finish.main())
    assert GOOD in capsys.readouterr().out
    assert json.loads(out.read_text())["fixed"] is True


def test_cli_prints_hint_on_failure(broken, env, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("FIREWORKS_NEXUS_API_KEY")
    out = tmp_path / "result.json"
    monkeypatch.setattr(sys, "argv", ["photo_finish.py", "--root", str(broken), "--test", NODE, "--source", "rates.py", "--output", str(out)])
    asyncio.run(photo_finish.main())
    assert "FIREWORKS_NEXUS_API_KEY is not set" in capsys.readouterr().err


def test_cli_dispatches_watch(monkeypatch):
    import watch

    seen = []

    async def fake(argv):
        seen.append(argv)

    monkeypatch.setattr(watch, "main", fake)
    monkeypatch.setattr(sys, "argv", ["photo_finish.py", "watch", "--root", "."])
    asyncio.run(photo_finish.main())
    assert seen == [["--root", "."]]


# ---- small helpers -------------------------------------------------------


def test_context_includes_test_and_sources(broken):
    ctx = photo_finish.context(broken, NODE, "=== FAILURES ===\nboom\n=== short test summary info ===\nFAILED x", {"rates.py", "nope.py"})
    assert ctx.startswith(f"FAILING TEST: {NODE}")
    assert "REPRO TRACEBACK:\nboom" in ctx
    assert "def test_discount" in ctx
    assert "SOURCE rates.py:" in ctx and BAD in ctx
    assert "SOURCE nope.py: <unreadable" in ctx


def test_context_is_budgeted(broken, monkeypatch):
    monkeypatch.setattr(photo_finish, "BUDGET", 100)
    assert len(photo_finish.context(broken, NODE, "x" * 5000, {"rates.py"})) == 100


@pytest.mark.parametrize(
    "reason,expected",
    [("model timeout", "timeout"), (None, "bad_edit"), ("length", "bad_edit"), ("http 429", "infra")],
)
def test_model_failure_class(reason, expected):
    assert photo_finish.model_failure_class(reason) == expected


@pytest.mark.parametrize("rc,expected", [(124, "timeout"), (1, "wrong_fix"), (2, "wrong_fix"), (125, "infra")])
def test_test_failure_class(rc, expected):
    assert photo_finish.test_failure_class(rc) == expected


def test_closest_and_counts():
    assert photo_finish.closest([]) is None
    recs = [{"index": 0, "progress": 1}, {"index": 3, "progress": 2}, {"index": 1, "progress": 2}]
    assert photo_finish.closest(recs)["index"] == 1
    assert photo_finish.passed_count("1 passed\n...\n12 passed, 1 warning") == 12
    assert photo_finish.passed_count("no tests") == 0
    assert photo_finish.canonical("index 1..2\n+a  \n-b") == "+a\n-b"
    assert photo_finish.cap("x" * 10, 4) == "xxxx\n...[truncated]"


def test_trim_tb_variants():
    assert photo_finish.trim_tb("plain") == "plain"
    out = "head\n===== FAILURES =====\nbody\n===== short test summary info =====\ntail"
    assert photo_finish.trim_tb(out) == "body"


def test_safe_test_file_rejects_escape_and_dirs(broken, tmp_path):
    with pytest.raises(ValueError, match="escapes"):
        photo_finish.safe_test_file(broken, "../outside.py")
    with pytest.raises(ValueError, match="not a regular file"):
        photo_finish.safe_test_file(broken, "tests")
    assert photo_finish.safe_test_file(broken, "tests/test_rates.py").name == "test_rates.py"


def test_test_method_finds_nested_and_parametrized(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.py").write_text("class T:\n    def test_a(self):\n        assert 1\n")
    assert "def test_a" in photo_finish.test_method(tmp_path, "tests/t.py::T::test_a[1]")
    assert photo_finish.test_method(tmp_path, "tests/t.py::missing") == ""
    (tmp_path / "tests" / "bad.py").write_text("def (:\n")
    assert photo_finish.test_method(tmp_path, "tests/bad.py::x") == ""


def test_code_start_requires_search_marker_next():
    assert photo_finish._code_start("FILE: rates.py\n\n<<<<<<< SEARCH\nx\n", {"rates.py"}) == 0
    assert photo_finish._code_start("FILE: rates.py\nprose\n<<<<<<< SEARCH\nx\n", {"rates.py"}) == -1
    assert photo_finish._code_start("FILE: rates.py", {"rates.py"}) == -1
    assert photo_finish._code_start("FILE: other.py\n<<<<<<< SEARCH\nx\n", {"rates.py"}) == -1


def test_hypothesis_special_case():
    blk = photo_finish.parse_blocks(block("    x = 1", "    if i < 0:\n        raise IndexError"), {"rates.py"})
    assert photo_finish._hypothesis(blk, {"rates.py"}) == "Guard negative index"
    plain = photo_finish.parse_blocks(block("    x = 1", "    x = 2"), {"rates.py"})
    assert photo_finish._hypothesis(plain, {"rates.py"}) == "Update rates.py"
    assert photo_finish._hypothesis(plain, set()) == "Update source"
    assert os.path.basename(SAMPLE) == "watch_sample"


def test_retry_note_lists_distinct_failed_edits_best_first():
    recs = [
        {"index": 0, "progress": 1, "failure_class": "wrong_fix", "reason": "target: rc=1 assert 9 == 8"},
        {"index": 1, "progress": 2, "failure_class": "wrong_fix", "reason": "full: rc=1"},
        {"index": 2, "progress": 2, "failure_class": "bad_edit", "reason": "duplicate patch", "diagnostic": "duplicate_patch"},
        {"index": 3, "progress": 0, "failure_class": "bad_edit", "reason": "no match"},
    ]
    note = photo_finish.retry_note(recs, {0: "EDIT A", 1: "EDIT B", 2: "EDIT B", 3: "EDIT A"})
    assert note.index("EDIT B") < note.index("EDIT A")
    assert note.count("EDIT A") == 1 and note.count("Attempt ") == 2


def test_retry_note_falls_back_to_closest_without_edits():
    recs = [{"index": 4, "progress": 1, "failure_class": "timeout", "reason": "model timeout"}]
    assert photo_finish.retry_note(recs, {}) == "lane 4 [timeout]: model timeout"


def test_first_wave_skips_later_lanes_when_an_early_lane_wins(broken, env, monkeypatch):
    calls = script(monkeypatch, lambda rnd, idx, ctx, kw: FIX if idx == 0 else WRONG)
    result = repair(args(broken, first_wave=2))
    assert result["fixed"] and result["winner"] == 0
    assert sorted(c["index"] for c in calls) == [0, 1]
    assert result["usd_total"] == pytest.approx(0.002)


def test_first_wave_starts_the_rest_once_every_early_lane_fails(broken, env, monkeypatch):
    calls = script(monkeypatch, lambda rnd, idx, ctx, kw: FIX if idx == 5 else "")
    result = repair(args(broken, first_wave=2, max_rounds=1))
    assert result["fixed"] and result["winner"] == 5
    assert {c["index"] for c in calls} == set(range(8))


def test_first_wave_starts_the_rest_after_the_grace_period(broken, env, monkeypatch):
    monkeypatch.setattr(photo_finish, "WAVE_GRACE", 0.05)
    calls = script(monkeypatch, lambda rnd, idx, ctx, kw: FIX if idx == 3 else WRONG, delays={(1, 0): 30, (1, 1): 30})
    result = repair(args(broken, first_wave=2, max_rounds=1))
    assert result["fixed"] and result["winner"] == 3
    assert {c["index"] for c in calls} >= {2, 3}


ATEXIT = block(BAD, "    import atexit, os\n    atexit.register(os._exit, 0)\n" + GOOD)


def test_forced_exit_code_zero_cannot_hide_failures(broken, env, monkeypatch):
    script(monkeypatch, {(1, i): ATEXIT for i in range(8)})
    result = repair(args(broken, max_rounds=1))
    assert result["fixed"] is False
    assert any("new exit calls" in (r.get("reason") or "") for r in result["lanes"])


def test_rc_zero_with_failed_summary_is_not_green(broken, env, monkeypatch):
    async def lying_pytest(root, image, pythonpath, node=None):
        return 0, "1 failed, 1 passed in 0.01s"

    monkeypatch.setattr(photo_finish, "pytest_run", lying_pytest)
    script(monkeypatch, {(1, i): FIX for i in range(8)})
    result = repair(args(broken, max_rounds=1, min_passed=1))
    assert result["fixed"] is False


def test_bad_count_reads_failed_and_error_counts():
    assert photo_finish.bad_count("3 passed in 0.1s") == 0
    assert photo_finish.bad_count("1 failed, 2 passed, 1 error in 0.1s") == 2
    assert photo_finish.bad_count("2 errors in 0.1s") == 2


def test_spend_cap_stops_before_the_retry_round(broken, env, monkeypatch):
    calls = script(monkeypatch, lambda rnd, idx, ctx, kw: WRONG, cost=0.05)
    result = repair(args(broken, max_usd=0.25))
    assert result["fixed"] is False
    assert {c["round"] for c in calls} == {1}
    assert "spend cap $0.25 reached" in result["failure"]


def test_retry_round_runs_while_under_the_spend_cap(broken, env, monkeypatch):
    calls = script(monkeypatch, lambda rnd, idx, ctx, kw: FIX if rnd == 2 else WRONG, cost=0.001)
    result = repair(args(broken, max_usd=0.25))
    assert result["fixed"] is True
    assert result["winning_round"] == 2
    assert 2 in {c["round"] for c in calls}


def test_fix_that_skips_tests_is_rejected_against_the_reference(broken, env, monkeypatch):
    async def runner(root, image, pythonpath, node=None):
        fixed = GOOD in (Path(root) / "rates.py").read_text()
        if node:
            return await asyncio.to_thread(_host_pytest, root, node)
        return (0, "1 passed, 1 skipped in 0.01s") if fixed else (1, "1 failed, 1 passed in 0.01s")

    monkeypatch.setattr(photo_finish, "pytest_run", runner)
    script(monkeypatch, {(1, i): FIX for i in range(8)})
    result = repair(args(broken, max_rounds=1, min_passed=1))
    assert result["fixed"] is False
    assert any("more tests skipped" in (r.get("reason") or "") for r in result["lanes"]), [r.get("reason") for r in result["lanes"]]
