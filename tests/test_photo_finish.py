import argparse
import asyncio
import json
from pathlib import Path

import httpx
import pytest

import photo_finish
import sandbox
import web


def _diff(path, old, new):
    return (
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -1 +1 @@\n"
        f"-{old}\n"
        f"+{new}\n"
    )


def _block(path, search, replacement):
    return (
        f"FILE: {path}\n"
        f"<<<<<<< SEARCH\n"
        f"{search}\n"
        f"=======\n"
        f"{replacement}\n"
        f">>>>>>> REPLACE\n"
    )


def test_patch_text_rejects_tests_path():
    with pytest.raises(ValueError):
        sandbox.patch_text(_diff("tests/test_mod.py", "a", "b"), {"pkg/mod.py"})


def test_patch_text_rejects_config():
    with pytest.raises(ValueError):
        sandbox.patch_text(_diff("pyproject.toml", "a", "b"), {"pkg/mod.py"})


def test_patch_text_rejects_traversal():
    with pytest.raises(ValueError):
        sandbox.patch_text(_diff("../evil.py", "a", "b"), {"pkg/mod.py"})


def test_patch_text_rejects_mode_change():
    patch = (
        "diff --git a/pkg/mod.py b/pkg/mod.py\n"
        "old mode 100644\n"
        "new mode 100755\n"
    )
    with pytest.raises(ValueError):
        sandbox.patch_text(patch, {"pkg/mod.py"})


def test_patch_text_rejects_rename():
    patch = (
        "diff --git a/pkg/mod.py b/pkg/other.py\n"
        "similarity index 100%\n"
        "rename from pkg/mod.py\n"
        "rename to pkg/other.py\n"
    )
    with pytest.raises(ValueError):
        sandbox.patch_text(patch, {"pkg/mod.py"})


def test_patch_text_accepts_source_patch():
    patch = sandbox.patch_text(_diff("pkg/mod.py", "a", "b"), {"pkg/mod.py"})
    assert "pkg/mod.py" in patch
    assert "+b" in patch


def test_blocks_parse_multiple_edits_and_preserve_indentation():
    raw = _block("pkg/mod.py", "def f():\n    return 1", "def f():\n    return 2")
    raw += "\n" + _block("pkg/other.py", "value = 1", "value = 2")
    assert sandbox.parse_blocks(raw, {"pkg/mod.py", "pkg/other.py"}) == [
        sandbox.EditBlock("pkg/mod.py", ("def f():", "    return 1"), ("def f():", "    return 2")),
        sandbox.EditBlock("pkg/other.py", ("value = 1",), ("value = 2",)),
    ]


@pytest.mark.parametrize("path", [
    "tests/test_mod.py", "pkg/test_mod.py", "pkg/mod_test.py",
    "config/settings.py", "pkg/config.py", "pyproject.toml", "../mod.py",
])
def test_blocks_reject_protected_paths_even_if_allowlisted(path):
    with pytest.raises(ValueError):
        sandbox.parse_blocks(_block(path, "a", "b"), {path})


@pytest.mark.parametrize("raw", [
    "",
    _block("mod.py", "   ", "b"),
    _block("mod.py", "a", "b").replace(">>>>>>> REPLACE\n", ""),
    _block("other.py", "a", "b"),
    _diff("mod.py", "a", "b"),
])
def test_blocks_reject_malformed_or_unlisted_edits(raw):
    with pytest.raises(ValueError):
        sandbox.parse_blocks(raw, {"mod.py"})


def test_blocks_apply_whitespace_fallback_to_original_span(tmp_path):
    src = tmp_path / "mod.py"
    src.write_bytes(b"def f():\r\n    return  1  \r\n\r\nuntouched =  3")
    raw = _block("mod.py", "def f():\n  return 1", "def f():\n    return 2")
    expected = b"def f():\r\n    return 2\r\n\r\nuntouched =  3"
    assert sandbox.apply_blocks(tmp_path, raw, {"mod.py"}) == (("mod.py", expected),)
    assert src.read_bytes() == expected


def test_blocks_prefer_exact_match_and_apply_in_order(tmp_path):
    src = tmp_path / "mod.py"
    src.write_bytes(b"value =  1\nvalue = 1")
    raw = _block("mod.py", "value = 1", "value = 2")
    raw += _block("mod.py", "value = 2", "value = 3")
    sandbox.apply_blocks(tmp_path, raw, {"mod.py"})
    assert src.read_bytes() == b"value =  1\nvalue = 3"


@pytest.mark.parametrize(("search", "reason"), [
    ("value =\t1", "ambiguous search"),
    ("absent", "unmatched search"),
])
def test_blocks_do_not_write_when_a_later_block_fails(tmp_path, search, reason):
    src = tmp_path / "mod.py"
    original = "value =  1\nvalue = 1\nbefore = True\n"
    src.write_text(original)
    raw = _block("mod.py", "before = True", "before = False")
    raw += _block("mod.py", search, "value = 2")
    with pytest.raises(ValueError, match=reason):
        sandbox.apply_blocks(tmp_path, raw, {"mod.py"})
    assert src.read_text() == original


def test_blocks_reject_symlinks_and_missing_files(tmp_path):
    real = tmp_path / "real.py"
    real.write_text("a\n")
    (tmp_path / "link.py").symlink_to(real)
    for path in ("link.py", "missing.py"):
        with pytest.raises(ValueError):
            sandbox.apply_blocks(tmp_path, _block(path, "a", "b"), {path})
    assert real.read_text() == "a\n"
    assert not (tmp_path / "missing.py").exists()


def test_test_method_extracts_only_target(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_mod.py").write_text(
        "def test_one():\n"
        "    assert 1\n"
        "\n"
        "def test_two():\n"
        "    assert 2\n"
    )
    src = photo_finish.test_method(tmp_path, "tests/test_mod.py::test_two")
    assert "def test_two" in src
    assert "def test_one" not in src


def test_test_method_rejects_traversal(tmp_path):
    assert photo_finish.test_method(tmp_path, "../outside.py::test_x") == ""


def test_test_method_rejects_symlink(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    real = tmp_path / "real.py"
    real.write_text("def test_x():\n    assert True\n")
    (tests / "test_link.py").symlink_to(real)
    assert photo_finish.test_method(tmp_path, "tests/test_link.py::test_x") == ""


def test_race_first_green_cancels_pending(monkeypatch):
    async def fake_suggest(client, mode, ctx, idx, rec):
        if idx == 0:
            return "raw"
        await asyncio.sleep(10)
        return "raw"

    monkeypatch.setattr(photo_finish.models, "suggest", fake_suggest)
    monkeypatch.setattr(photo_finish, "patch_text", lambda raw, sources: "PATCH")
    monkeypatch.setattr(photo_finish, "solution_copy", lambda root, dest: None)
    monkeypatch.setattr(photo_finish, "apply_patch", lambda dest, patch: None)
    monkeypatch.setattr(photo_finish, "validate_candidate", lambda *_: None)

    async def fake_pytest_run(dest, image, pythonpath, test):
        return 0, "1 passed"

    monkeypatch.setattr(photo_finish, "pytest_run", fake_pytest_run)

    args = argparse.Namespace(
        mode="race", image="img", pythonpath=".", test="tests/test_mod.py::test_x", min_passed=1
    )
    winner, patch, recs = asyncio.run(
        photo_finish.race(None, Path("."), args, "ctx", {"pkg/mod.py"})
    )
    assert winner == 0
    assert patch == "PATCH"
    assert recs[0]["reason"] == "green"
    assert all(r["reason"] == "cancelled" for r in recs[1:])
    assert all("failure_class" not in r for r in recs)


def test_lane_preserves_empty_suggest_reason(monkeypatch):
    async def fake_suggest(client, mode, ctx, idx, rec):
        rec["reason"] = "Auto routing violation"
        return ""

    monkeypatch.setattr(photo_finish.models, "suggest", fake_suggest)
    args = argparse.Namespace(
        mode="auto", image="img", pythonpath=".", test="t", min_passed=1
    )

    async def run():
        rec = {"index": 0, "reason": "started", "usd": 0.0}
        res = await photo_finish.lane(
            None, 0, Path("."), args, "ctx", {"pkg/mod.py"}, {}, asyncio.Lock(), rec
        )
        return res, rec

    res, rec = asyncio.run(run())
    assert res is None
    assert rec["reason"] == "Auto routing violation"
    assert rec["failure_class"] == "infra"


def test_blocks_model_prompt_preserves_auto_routing():
    raw = _block("mod.py", "x = 1", "x = 2")

    def handler(request):
        payload = json.loads(request.content)
        assert payload["model"] == "auto"
        assert request.headers["x-nexus-providers"] == "fireworks"
        assert "reasoning_effort" not in payload
        system, user = payload["messages"]
        assert "<<<<<<< SEARCH" in system["content"]
        assert user["content"].startswith("original context\n\nHint: ")
        assert all("diff" not in message["content"].lower() for message in (system, user))
        chunk = {
            "model": "accounts/fireworks/models/glm-5p3",
            "choices": [{"delta": {"content": raw}, "finish_reason": "stop"}],
        }
        return httpx.Response(200, text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    async def run():
        async with httpx.AsyncClient(
            base_url="https://example.test/", transport=httpx.MockTransport(handler)
        ) as client:
            return await photo_finish.models.suggest(
                client, "auto", "original context", 6, {}, edit_format="blocks"
            )

    assert asyncio.run(run()) == raw


@pytest.mark.parametrize(("model_reason", "expected"), [
    ("", "bad_edit"), ("stop", "bad_edit"), ("length", "bad_edit"),
    ("model timeout", "timeout"), ("http 503", "infra"),
])
def test_lane_classifies_empty_model_response(monkeypatch, model_reason, expected):
    async def fake_suggest(client, mode, ctx, idx, rec, *, edit_format):
        assert edit_format == "blocks"
        rec["reason"] = model_reason
        return ""

    monkeypatch.setattr(photo_finish.models, "suggest", fake_suggest)
    args = argparse.Namespace(mode="auto", edit_format="blocks")
    rec = {}

    async def run():
        return await photo_finish.lane(
            None, 0, Path("."), args, "ctx", {"mod.py"}, {}, asyncio.Lock(), rec
        )

    assert asyncio.run(run()) is None
    assert rec["failure_class"] == expected


@pytest.mark.parametrize(("rc", "expected"), [
    (1, "wrong_fix"), (124, "timeout"), (125, "infra"),
])
def test_blocks_auto_deduplicates_results_before_running_tests(monkeypatch, tmp_path, rc, expected):
    (tmp_path / "mod.py").write_text("x = 1\n")
    attempted = []
    tested = []

    async def fake_suggest(client, mode, ctx, idx, rec, *, edit_format):
        assert edit_format == "blocks"
        attempted.append(idx)
        search = "x = 1" if idx == 0 else "x  =  1"
        return _block("mod.py", search, "x = 2")

    async def fake_pytest_run(dest, image, pythonpath, test):
        assert (dest / "mod.py").read_text() == "x = 2\n"
        tested.append(test)
        return (0, "1 passed") if test else (rc, "")

    monkeypatch.setattr(photo_finish.models, "suggest", fake_suggest)
    monkeypatch.setattr(photo_finish, "pytest_run", fake_pytest_run)
    args = argparse.Namespace(
        mode="auto", edit_format="blocks", image="img", pythonpath=".",
        test="tests/test_mod.py::test_x", min_passed=1,
    )
    winner, patch, recs = asyncio.run(
        photo_finish.auto(None, tmp_path, args, "ctx", {"mod.py"})
    )
    assert (winner, patch) == (None, None)
    assert attempted == list(range(8))
    assert tested == [args.test, None]
    assert recs[0]["failure_class"] == expected
    assert all(r["reason"] == "duplicate patch" and r["failure_class"] == "bad_edit" for r in recs[1:])
    assert (tmp_path / "mod.py").read_text() == "x = 1\n"


def test_lane_race_shared_seen_marks_duplicate(monkeypatch, tmp_path):
    (tmp_path / "mod.py").write_text("x = 1\n")
    tested = []

    async def fake_suggest(client, mode, ctx, idx, rec, *, edit_format):
        assert edit_format == "blocks"
        search = "x = 1" if idx == 2 else "x  =  1"
        return _block("mod.py", search, "x = 2")

    async def fake_pytest_run(dest, image, pythonpath, test):
        assert (dest / "mod.py").read_text() == "x = 2\n"
        tested.append(test)
        return 1, ""

    monkeypatch.setattr(photo_finish.models, "suggest", fake_suggest)
    monkeypatch.setattr(photo_finish, "pytest_run", fake_pytest_run)
    args = argparse.Namespace(
        mode="race", edit_format="blocks", image="img", pythonpath=".",
        test="tests/test_mod.py::test_x", min_passed=1,
    )

    async def run():
        seen = {}
        lock = asyncio.Lock()
        events = []
        rec1 = {"index": 2, "reason": "started", "usd": 0.0}
        res1 = await photo_finish.lane(
            None, 2, tmp_path, args, "ctx", {"mod.py"}, seen, lock, rec1
        )
        rec2 = {"index": 5, "reason": "started", "usd": 0.0}
        res2 = await photo_finish.lane(
            None, 5, tmp_path, args, "ctx", {"mod.py"}, seen, lock, rec2,
            emit=events.append,
        )
        return res1, rec1, res2, rec2, events[-1]

    res1, rec1, res2, rec2, last_event = asyncio.run(run())
    assert res1 is None
    assert rec1["failure_class"] == "wrong_fix"
    assert res2 is None
    assert rec2["reason"] == "duplicate patch"
    assert rec2["failure_class"] == "bad_edit"
    event = web.sanitize_event(last_event, "race")
    assert event["duplicate_of"] == 2
    assert event["duplicate_round"] == 1
    assert tested == [args.test]


def test_repro_ok_reports_collection_error_with_pytest_exit_code_2() -> None:
    out = (
        "==================================== ERRORS ====================================\n"
        "_____________________ ERROR collecting tests/test_x.py ______________________\n"
        "ImportError while importing test module\n"
        "!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!\n"
    )
    assert photo_finish.repro_ok(2, out, "tests/test_x.py::test_y") == (False, "repro: collection error")


def test_repro_ok_still_needs_exit_code_1_without_collection_errors() -> None:
    assert photo_finish.repro_ok(2, "Interrupted", "tests/test_x.py::test_y") == (
        False,
        "repro: expected rc=1, got 2",
    )
    assert photo_finish.repro_ok(1, "FAILED tests/test_x.py::test_y - AssertionError", "tests/test_x.py::test_y") == (True, "")
