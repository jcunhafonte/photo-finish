"""eval/prepare.py end to end on a tiny local git repo, with host pytest in place of Docker."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from eval import prepare

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

EVAL_DIR = Path(prepare.__file__).resolve().parent
CASE_FILES = sorted(EVAL_DIR.glob("*-cases.json")) + sorted(EVAL_DIR.glob("hard-*.json"))
REQUIRED = {"id", "project", "source", "import", "visible", "hidden", "old", "new"}

TOY = '''\
def clamp(value, low, high):
    if value < low:
        return low
    if value > high:
        return high
    return value
'''

CASE = {
    "id": "toy-clamp-high",
    "project": "toy",
    "source": "toy/core.py",
    "import": "from toy.core import clamp",
    "visible": "assert clamp(15, 0, 10) == 10",
    "hidden": "assert clamp(11, 0, 10) == 10",
    "old": "    if value > high:\n        return high",
    "new": "    if value > high:\n        return value",
}


def _git(cwd, *args):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()


@pytest.fixture
def toy_repo(tmp_path, monkeypatch):
    repos = tmp_path / "repos"
    repo = repos / "photo-finish-fixture-toy"
    (repo / "toy").mkdir(parents=True)
    (repo / "toy" / "__init__.py").write_text("")
    (repo / "toy" / "core.py").write_text(TOY)
    (repo / "LICENSE").write_text("MIT\n")
    (repo / "README.md").write_text("not copied\n")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "init")
    sha = _git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(prepare, "REPOS", {"toy": {"revision": sha, "package": "toy"}})
    return repos


def _host_pytest(root, pythonpath, node):
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if node:
        cmd.append(node)
    proc = subprocess.run(cmd, cwd=root, env={**os.environ, "PYTHONPATH": pythonpath}, capture_output=True, text=True, timeout=60, check=False)
    return proc.returncode, proc.stdout + proc.stderr


@pytest.fixture
def host_pytest(monkeypatch):
    calls = []

    async def run(root, pythonpath, node=None):
        calls.append((Path(root).name, node))
        return _host_pytest(root, pythonpath, node)

    monkeypatch.setattr(prepare, "run_pytest", run)
    return calls


# ---- shipped case files --------------------------------------------------


def test_shipped_case_files_are_well_formed():
    assert CASE_FILES
    seen = set()
    for path in CASE_FILES:
        data = json.loads(path.read_text())
        assert isinstance(data, list) and data, path
        for case in data:
            assert REQUIRED <= set(case), (path.name, case.get("id"))
            assert case["id"] not in seen, case["id"]
            seen.add(case["id"])
            assert case["project"] in prepare.REPOS, case["id"]
            assert case["source"].startswith(prepare.REPOS[case["project"]]["package"] + "/"), case["id"]
            assert case["source"].endswith(".py")
            assert case["old"] != case["new"], case["id"]
            assert case["old"].strip(), case["id"]
            compile(case["import"], case["id"], "exec")
            for key in ("visible", "hidden"):
                compile(case[key], f"{case['id']}:{key}", "exec")


def test_default_load_cases_reads_all_default_files():
    defaults = sorted(EVAL_DIR.glob("*-cases.json"))
    expected = sum(len(json.loads(p.read_text())) for p in defaults)
    assert len(prepare.load_cases()) == expected


# ---- helpers -------------------------------------------------------------


def test_write_visible_and_holdout(tmp_path):
    prepare.write_visible(tmp_path, "import os", "with pytest.raises(ValueError):\n    int('x')")
    text = (tmp_path / prepare.VISIBLE_REL).read_text()
    assert text.startswith("import pytest\nimport os\n")
    assert "def test_import():" in text and "def test_contract():\n    with pytest.raises" in text
    compile(text, "visible", "exec")
    prepare.write_holdout(tmp_path, "import os", "assert os.sep")
    hold = (tmp_path / prepare.HOLDOUT_REL).read_text()
    assert not hold.startswith("import pytest")
    assert "def test_holdout():\n    assert os.sep" in hold


def test_apply_replacement_requires_single_match(tmp_path):
    f = tmp_path / "m.py"
    f.write_text("a\na\nb\n")
    with pytest.raises(ValueError, match="found 2"):
        prepare.apply_replacement(f, "a", "x")
    with pytest.raises(ValueError, match="found 0"):
        prepare.apply_replacement(f, "zzz", "x")
    prepare.apply_replacement(f, "b", "c")
    assert f.read_text() == "a\na\nc\n"


def test_copy_package_includes_licenses_only(tmp_path):
    src = tmp_path / "src"
    (src / "src" / "pkg").mkdir(parents=True)
    (src / "src" / "pkg" / "m.py").write_text("x")
    (src / "LICENSE.txt").write_text("L")
    (src / "setup.py").write_text("s")
    dest = tmp_path / "dest"
    out = prepare.copy_package(src, "src/pkg", dest)
    assert out == dest / "src" / "pkg"
    assert sorted(p.name for p in dest.iterdir()) == ["LICENSE.txt", "src"]


def test_prepare_cache_extracts_pinned_revision(toy_repo, tmp_path):
    cache = prepare.prepare_cache(toy_repo, tmp_path / "cache")
    assert set(cache) == {"toy"}
    assert (cache["toy"] / "toy" / "core.py").read_text() == TOY


def test_prepare_cache_skips_missing_repo(tmp_path, monkeypatch):
    monkeypatch.setattr(prepare, "REPOS", {"ghost": {"revision": "0" * 40, "package": "ghost"}})
    (tmp_path / "repos").mkdir()
    assert prepare.prepare_cache(tmp_path / "repos", tmp_path / "cache") == {}


# ---- process_case end to end ---------------------------------------------


def _process(case, workspace, cache):
    return asyncio.run(prepare.process_case(case, workspace, cache, asyncio.Semaphore(1)))


def test_process_case_builds_fixture_with_separate_holdout(toy_repo, host_pytest, tmp_path):
    cache = prepare.prepare_cache(toy_repo, tmp_path / "cache")
    workspace = tmp_path / "ws"
    fixture, rejection = _process(CASE, workspace, cache)
    assert rejection is None
    root = workspace / CASE["id"]
    assert fixture == {
        "id": CASE["id"], "project": "toy", "root": str(root.resolve()), "source": "toy/core.py",
        "pythonpath": "src", "node": prepare.VISIBLE_NODE,
        "holdout": str((workspace / "private" / CASE["id"] / prepare.HOLDOUT_REL).resolve()), "min_passed": 2,
    }
    # the visible fixture is mutated, and the holdout never ships inside it
    assert "return value" in (root / "toy" / "core.py").read_text()
    assert not (root / prepare.HOLDOUT_REL).exists()
    private = workspace / "private" / CASE["id"]
    assert "return high" in (private / "toy" / "core.py").read_text()  # reference stays clean
    assert [c[1] for c in host_pytest] == [None, prepare.VISIBLE_NODE, prepare.HOLDOUT_NODE]


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"project": "nope"}, "unknown project"),
        ({"source": "toy/missing.py"}, "missing source"),
        ({"visible": "assert clamp(1, 0, 10) == 99"}, "reference suite did not pass"),
        ({"old": "    return value\n    return value"}, "expected exactly one match"),
        ({"visible": "assert clamp(5, 0, 10) == 5"}, "mutant target did not fail"),
        ({"hidden": "assert clamp(5, 0, 10) == 5"}, "mutant hidden did not fail"),
    ],
)
def test_process_case_rejections(toy_repo, host_pytest, tmp_path, changes, reason):
    cache = prepare.prepare_cache(toy_repo, tmp_path / "cache")
    fixture, rejection = _process(CASE | changes, tmp_path / "ws", cache)
    assert fixture is None
    assert rejection["id"] == CASE["id"]
    assert reason in rejection["reason"]


def test_process_case_repo_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(prepare, "REPOS", {"toy": {"revision": "x", "package": "toy"}})
    fixture, rejection = _process(CASE, tmp_path / "ws", {})
    assert fixture is None and rejection == {"id": CASE["id"], "reason": "repo unavailable: toy"}


def test_run_all_sorts_and_limits(monkeypatch, tmp_path):
    async def fake(case, workspace, cache, sem):
        if case["id"].startswith("bad"):
            return None, {"id": case["id"], "reason": "x"}
        return {"id": case["id"]}, None

    monkeypatch.setattr(prepare, "process_case", fake)
    cases = [{"id": i} for i in ("c", "bad2", "a", "b", "bad1")]
    fixtures, preflight = asyncio.run(prepare.run_all(cases, tmp_path, {}, 2))
    assert [f["id"] for f in fixtures] == ["a", "b"]
    assert [p["id"] for p in preflight] == ["bad1", "bad2"]


def test_main_writes_outputs(toy_repo, host_pytest, tmp_path, monkeypatch):
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([CASE, CASE | {"id": "toy-unknown", "project": "nope"}]))
    workspace = tmp_path / "ws"
    assert prepare.main(["--repos", str(toy_repo), "--workspace", str(workspace), "--cases", str(cases)]) == 0
    fixtures = json.loads((workspace / "fixtures.json").read_text())
    preflight = json.loads((workspace / "preflight.json").read_text())
    assert [f["id"] for f in fixtures] == [CASE["id"]]
    assert preflight == [{"id": "toy-unknown", "reason": "unknown project: nope"}]


def test_main_refuses_existing_workspace(tmp_path):
    (tmp_path / "ws").mkdir()
    with pytest.raises(SystemExit):
        prepare.main(["--repos", str(tmp_path), "--workspace", str(tmp_path / "ws")])
