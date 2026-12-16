import argparse
import asyncio
from pathlib import Path

import pytest

import photo_finish
import sandbox


def _diff(path, old, new):
    return (
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -1 +1 @@\n"
        f"-{old}\n"
        f"+{new}\n"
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
            None, 0, Path("."), args, "ctx", {"pkg/mod.py"}, set(), asyncio.Lock(), rec
        )
        return res, rec

    res, rec = asyncio.run(run())
    assert res is None
    assert rec["reason"] == "Auto routing violation"
