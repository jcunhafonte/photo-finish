"""Live-demo heats, exercised with the real toy fixture and host pytest instead of Docker."""

import argparse
import asyncio
import os
import subprocess
import sys

import pytest

import live_demo_fixture as ldf

SETTINGS = argparse.Namespace(image="img", pythonpath=".", min_passed=1, max_rounds=2, source=("x.py",), root="/r", test="t")


def _host_pytest(root, image, pythonpath, node):
    """Stand-in for the Docker sandbox: run pytest for real on the host."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", node],
        cwd=root,
        env={**os.environ, "PYTHONPATH": pythonpath},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr


@pytest.fixture
def host_pytest(monkeypatch):
    calls = []

    async def run(root, image, pythonpath, node):
        calls.append(node)
        return _host_pytest(root, image, pythonpath, node)

    monkeypatch.setattr(ldf.sandbox, "pytest_run", run)
    return calls


def test_mutation_tables_are_consistent():
    labels = [m.label for m in ldf._ALL_MUTATIONS]
    assert len(labels) == len(set(labels))
    assert len(ldf.MUTATIONS) >= 4  # stadium needs four heats
    assert all(m.fixture == "toy" and m.source is None for m in ldf.MUTATIONS)
    assert all(m.source == "boltons/setutils.py" and m.min_passed == 441 for m in ldf.BOLTONS_MUTATIONS)
    assert all(m.before != m.after for m in ldf._ALL_MUTATIONS)


@pytest.mark.parametrize("mutation", ldf.MUTATIONS, ids=lambda m: m.label)
def test_every_toy_mutation_turns_its_test_red(tmp_path, host_pytest, mutation):
    result = asyncio.run(ldf.prepare_heat(str(tmp_path / "heat"), mutation, SETTINGS))
    assert result is not None, f"{mutation.label} did not reproduce"
    heat, info = result
    node = f"tests/test_stadium_fixture.py::{mutation.test}"
    assert host_pytest == [node, node]  # clean run, then mutated run
    assert heat.test == node and heat.source == ("demo/stadium_fixture.py",)
    assert heat.min_passed == 5 and heat.max_rounds == 1
    assert heat.image == "img"
    assert info["before"] == mutation.before and info["after"] == mutation.after
    source_lines = (tmp_path / "heat" / "demo" / "stadium_fixture.py").read_text().splitlines()
    assert source_lines[info["line"] - 1] == mutation.after
    assert str(tmp_path) not in info["assertion"]
    # the repository's own fixture is never touched
    assert mutation.before in (ldf._FIXTURE_DIR / "stadium_fixture.py").read_text()


def test_toy_heat_rejected_when_clean_run_fails(tmp_path, monkeypatch):
    async def red(*a):
        return 1, ""

    monkeypatch.setattr(ldf.sandbox, "pytest_run", red)
    assert asyncio.run(ldf.prepare_heat(str(tmp_path), ldf.MUTATIONS[0], SETTINGS)) is None


def test_toy_heat_rejected_when_mutation_line_missing(tmp_path, host_pytest):
    ghost = ldf.Mutation(label="ghost", test="test_is_podium", before="    nope()", after="    x")
    assert asyncio.run(ldf.prepare_heat(str(tmp_path), ghost, SETTINGS)) is None


def test_toy_heat_rejected_when_mutation_does_not_fail(tmp_path, host_pytest):
    harmless = ldf.Mutation(
        label="harmless", test="test_is_podium",
        before="    return place <= 3", after="    return place <= 3  # same",
    )
    assert asyncio.run(ldf.prepare_heat(str(tmp_path), harmless, SETTINGS)) is None


def test_toy_heat_missing_fixture_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(ldf, "_FIXTURE_DIR", tmp_path / "missing")
    assert asyncio.run(ldf.prepare_heat(str(tmp_path / "h"), ldf.MUTATIONS[0], SETTINGS)) is None


# ---- boltons heats (fake fixture tree) -----------------------------------

SETUTILS = """\
def scalar_index(index, dead):
        real_index = index
        for d_start, d_stop in dead:
            real_index += d_stop - d_start
        return real_index
"""


def _boltons(tmp_path):
    src = tmp_path / "boltons_src"
    (src / "boltons").mkdir(parents=True)
    (src / "tests").mkdir()
    (src / "boltons" / "setutils.py").write_text(SETUTILS)
    return src


def _settings(fixture):
    return argparse.Namespace(**vars(SETTINGS), boltons_fixture=fixture)


@pytest.mark.parametrize("mutation", ldf.BOLTONS_MUTATIONS, ids=lambda m: m.label)
def test_boltons_heat_success(tmp_path, monkeypatch, mutation):
    src = _boltons(tmp_path)
    runs = []

    async def run(root, image, pythonpath, node):
        runs.append(node)
        if len(runs) == 1:
            return 0, "1 passed"
        return 1, f"E   assert 3 == {tmp_path}/secret\nFAILED {node} - AssertionError: assert 3 == 2"

    monkeypatch.setattr(ldf.sandbox, "pytest_run", run)
    heat_root = tmp_path / "heat"
    heat, info = asyncio.run(ldf.prepare_heat(str(heat_root), mutation, _settings(str(src))))
    assert heat.test == f"tests/test_setutils.py::{mutation.test}"
    assert heat.source == ("boltons/setutils.py",)
    assert heat.min_passed == 441 and heat.max_rounds == 2
    assert info["fixture"] == "boltons"
    assert info["assertion"] == "AssertionError: assert 3 == 2"  # path-leaking line skipped
    assert mutation.after in (heat_root / "boltons" / "setutils.py").read_text()
    assert (src / "boltons" / "setutils.py").read_text() == SETUTILS


@pytest.mark.parametrize(
    "fixture",
    [None, "", "/definitely/missing"],
)
def test_boltons_heat_requires_fixture(tmp_path, fixture):
    mutation = ldf.BOLTONS_MUTATIONS[0]
    assert asyncio.run(ldf.prepare_heat(str(tmp_path / "h"), mutation, _settings(fixture))) is None


def test_boltons_heat_requires_mutation_source(tmp_path):
    bad = ldf.Mutation(label="x", test="t", before="a", after="b", fixture="boltons", source=None)
    assert asyncio.run(ldf.prepare_heat(str(tmp_path / "h"), bad, _settings(str(_boltons(tmp_path))))) is None


@pytest.mark.parametrize(
    "results",
    [
        [(1, "")],
        [(0, ""), (0, "1 passed")],
        [(0, ""), (2, "errors during collection")],
    ],
)
def test_boltons_heat_rejects_bad_runs(tmp_path, monkeypatch, results):
    src = _boltons(tmp_path)
    queue = list(results)

    async def run(*a):
        return queue.pop(0)

    monkeypatch.setattr(ldf.sandbox, "pytest_run", run)
    assert asyncio.run(ldf.prepare_heat(str(tmp_path / "h"), ldf.BOLTONS_MUTATIONS[0], _settings(str(src)))) is None


def test_boltons_heat_missing_line(tmp_path, monkeypatch):
    src = _boltons(tmp_path)
    (src / "boltons" / "setutils.py").write_text("pass\n")

    async def run(*a):
        return 0, ""

    monkeypatch.setattr(ldf.sandbox, "pytest_run", run)
    assert asyncio.run(ldf.prepare_heat(str(tmp_path / "h"), ldf.BOLTONS_MUTATIONS[0], _settings(str(src)))) is None


# ---- pure helpers --------------------------------------------------------


def test_apply_mutation_requires_unique_line(tmp_path):
    target = tmp_path / "m.py"
    target.write_text("a\nb\na\n")
    assert ldf._apply_mutation(target, ldf.Mutation("l", "t", "a", "z")) is None
    assert ldf._apply_mutation(target, ldf.Mutation("l", "t", "b", "z")) == 2
    assert target.read_text() == "a\nz\na\n"


def test_apply_mutation_matches_crlf_lines(tmp_path):
    target = tmp_path / "m.py"
    target.write_bytes(b"a\r\nb\r\n")
    assert ldf._apply_mutation(target, ldf.Mutation("l", "t", "b", "z")) == 2


KNOWN = ("demo/stadium_fixture.py", "tests/test_stadium_fixture.py")


@pytest.mark.parametrize(
    "detail,expected",
    [
        ("assert 1 == 2", "assert 1 == 2"),
        ("bad\x1b[31m value\x7f", "bad[31m value"),
        ("see https://example.com/x", "see https://example.com/x"),
        ("in (demo/stadium_fixture.py)", "in (demo/stadium_fixture.py)"),
        ("at demo/stadium_fixture.py:3", None),  # path:line is dropped conservatively
        ("node tests/test_stadium_fixture.py::test_x", "node tests/test_stadium_fixture.py::test_x"),
        ("leak /home/user/x.py", None),
        ("leak 'tmp/heat/demo'", None),
    ],
)
def test_sanitize_detail(detail, expected):
    assert ldf._sanitize_detail(detail, KNOWN) == expected


def test_sanitize_detail_truncates():
    assert len(ldf._sanitize_detail("x" * 500, KNOWN)) == ldf._MAX_ASSERTION


def test_short_failure_prefers_first_safe_detail():
    out = "E   \nE   AssertionError: /tmp/leak/path\nFAILED other/test.py::x - nope\nFAILED tests/test_stadium_fixture.py::test_x - assert 9 == 10"
    assert ldf._short_failure(out, KNOWN) == "assert 9 == 10"
    assert ldf._short_failure("all good", KNOWN) == ""
    assert ldf._short_failure("FAILED tests/test_stadium_fixture.py::t - ", KNOWN) == ""
