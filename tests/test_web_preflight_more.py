import argparse
import asyncio
import json

import pytest
from fastapi import HTTPException

import web_preflight

NODE = "tests/test_sample.py::test_case"
DEFAULTS = argparse.Namespace(image="img", pythonpath=".", min_passed=1, max_rounds=2, root="/default", test="t", source=("d.py",))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    root = workspace / "sample"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_sample.py").write_text("def test_case(): assert False\n")
    (root / "module.py").write_text("x = 1\n")
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "unit-test-key")

    async def ready():
        return None

    monkeypatch.setattr(web_preflight, "_docker_ready", ready)
    return workspace, root


def _data(repo_root, **override):
    return {"root": str(repo_root), "command": f"pytest {NODE}", "source": ["module.py"]} | override


def _prepare(data, workspace):
    return asyncio.run(web_preflight.prepare(data, workspace, DEFAULTS))


def _error(data, workspace):
    with pytest.raises(HTTPException) as info:
        _prepare(data, workspace)
    return info.value.status_code, info.value.detail


def _pytest_result(monkeypatch, rc, output=f"FAILED {NODE} - AssertionError"):
    async def run(copy, image, pythonpath, node):
        return rc, output

    monkeypatch.setattr(web_preflight.sandbox, "pytest_run", run)


def test_prepare_success_returns_merged_settings(repo, monkeypatch):
    workspace, root = repo
    _pytest_result(monkeypatch, 1)
    settings = _prepare(_data(root, command=f"python -m pytest {NODE}"), workspace)
    assert settings.root == str(root.resolve())
    assert settings.test == NODE
    assert settings.source == ("module.py",)
    assert settings.image == "img" and settings.max_rounds == 2


@pytest.mark.parametrize(
    "override",
    [
        {"root": None},
        {"command": 5},
        {"root": "relative/path"},
        {"root": "/definitely/missing/dir"},
    ],
)
def test_prepare_rejects_bad_roots(repo, override):
    workspace, root = repo
    code, _ = _error(_data(root, **override), workspace)
    assert code == 400


def test_prepare_rejects_root_outside_workspace(repo, tmp_path):
    workspace, _ = repo
    outside = tmp_path / "outside"
    outside.mkdir()
    code, detail = _error(_data(outside), workspace)
    assert code == 400 and "workspace" in detail


def test_prepare_rejects_file_as_root(repo):
    workspace, root = repo
    code, _ = _error(_data(root / "module.py"), workspace)
    assert code == 400


@pytest.mark.parametrize(
    "command",
    [
        "pytest",
        f"pytest {NODE} -x",
        f"python pytest {NODE}",
        f"bash -c 'pytest {NODE}'",
        "pytest tests/test_sample.py",
        "pytest tests/test_sample.py::",
        "pytest tests/missing.py::test_case",
        "pytest tests/../tests/test_sample.py::test_case",
        "pytest other/test_sample.py::test_case",
        "pytest 'unterminated",
    ],
)
def test_prepare_rejects_bad_commands(repo, command):
    workspace, root = repo
    code, detail = _error(_data(root, command=command), workspace)
    assert code == 400 and "pytest node" in detail


@pytest.mark.parametrize(
    "source",
    [
        "module.py",
        [],
        ["a.py"] * 9,
        [1],
        ["module.txt"],
    ],
)
def test_prepare_rejects_bad_source_lists(repo, source):
    workspace, root = repo
    code, detail = _error(_data(root, source=source), workspace)
    assert code == 400 and "one to eight" in detail


@pytest.mark.parametrize("source", [["missing.py"], ["tests/test_sample.py"]])
def test_prepare_rejects_unusable_sources(repo, source):
    workspace, root = repo
    code, detail = _error(_data(root, source=source), workspace)
    assert code == 400 and "non-test Python file" in detail


def test_prepare_requires_key(repo, monkeypatch):
    workspace, root = repo
    monkeypatch.delenv("FIREWORKS_NEXUS_API_KEY")
    code, detail = _error(_data(root), workspace)
    assert code == 503 and "FIREWORKS_NEXUS_API_KEY" in detail
    assert "unit-test-key" not in detail


@pytest.mark.parametrize(
    "rc,output,expected",
    [
        (0, "1 passed", "already passes"),
        (124, "", "timed out"),
        (125, "", "could not run the pytest image"),
        (1, "ERROR collecting tests/test_sample.py\nerrors during collection", "could not collect"),
        # pytest's real exit code for collection errors
        (2, "ERROR collecting tests/test_sample.py\nerrors during collection", "could not collect"),
        (2, "!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!", "No ordinary failure"),
        (1, "FAILED tests/other.py::x", "No ordinary failure"),
    ],
)
def test_prepare_reproduction_messages(repo, monkeypatch, rc, output, expected):
    workspace, root = repo
    _pytest_result(monkeypatch, rc, output)
    code, detail = _error(_data(root), workspace)
    assert code == 400 and expected in detail


@pytest.mark.parametrize(
    "exc,code,expected",
    [
        (TimeoutError(), 503, "did not respond"),
        (OSError("boom"), 400, "Could not prepare"),
        (ValueError("boom"), 400, "Could not prepare"),
    ],
)
def test_prepare_infra_errors(repo, monkeypatch, exc, code, expected):
    workspace, root = repo

    async def run(*args):
        raise exc

    monkeypatch.setattr(web_preflight.sandbox, "pytest_run", run)
    got_code, detail = _error(_data(root), workspace)
    assert got_code == code and expected in detail
    assert "boom" not in detail


def test_prepare_does_not_touch_original(repo, monkeypatch):
    workspace, root = repo
    seen = {}

    async def run(copy, image, pythonpath, node):
        seen["copy"] = copy
        (copy / "module.py").write_text("changed\n")
        return 1, f"FAILED {NODE} - AssertionError"

    monkeypatch.setattr(web_preflight.sandbox, "pytest_run", run)
    _prepare(_data(root), workspace)
    assert seen["copy"] != root
    assert (root / "module.py").read_text() == "x = 1\n"
    assert not seen["copy"].exists()  # temporary copy cleaned up


# ---- docker readiness ----------------------------------------------------


class _Proc:
    def __init__(self, code=0, hang=False):
        self._code = code
        self.hang = hang
        self.returncode = None
        self.killed = False

    async def wait(self):
        if self.hang and not self.killed:
            await asyncio.sleep(10)
        self.returncode = -9 if self.killed else self._code
        return self.returncode

    def kill(self):
        self.killed = True


def _exec(monkeypatch, proc=None, error=None):
    async def fake(*cmd, **kw):
        if error:
            raise error
        return proc

    monkeypatch.setattr(web_preflight.asyncio, "create_subprocess_exec", fake)


def test_docker_ready_ok(monkeypatch):
    _exec(monkeypatch, _Proc(0))
    asyncio.run(web_preflight._docker_ready())


def test_docker_missing(monkeypatch):
    _exec(monkeypatch, error=FileNotFoundError("docker"))
    with pytest.raises(HTTPException) as info:
        asyncio.run(web_preflight._docker_ready())
    assert info.value.status_code == 503 and "Install Docker" in info.value.detail


def test_docker_daemon_down(monkeypatch):
    _exec(monkeypatch, _Proc(1))
    with pytest.raises(HTTPException) as info:
        asyncio.run(web_preflight._docker_ready())
    assert "Start Docker" in info.value.detail


def test_docker_hang_is_killed(monkeypatch):
    proc = _Proc(hang=True)
    _exec(monkeypatch, proc)
    real_wait_for = asyncio.wait_for

    async def quick(aw, timeout):
        return await real_wait_for(aw, 0.01)

    monkeypatch.setattr(web_preflight.asyncio, "wait_for", quick)
    with pytest.raises(TimeoutError):
        asyncio.run(web_preflight._docker_ready())
    assert proc.killed


# ---- request parsing -----------------------------------------------------


class _Request:
    def __init__(self, body: bytes, content_type="application/json", chunk=1024):
        self.headers = {"content-type": content_type}
        self._body = body
        self._chunk = chunk

    async def stream(self):
        for i in range(0, len(self._body), self._chunk):
            yield self._body[i:i + self._chunk]


def _settings(request, workspace):
    return asyncio.run(web_preflight.settings_from_request(request, workspace, DEFAULTS))


def test_settings_non_json_uses_defaults(tmp_path):
    assert _settings(_Request(b"", "text/plain"), None) is DEFAULTS
    assert _settings(_Request(b"", ""), tmp_path) is DEFAULTS


def test_settings_json_requires_workspace():
    with pytest.raises(HTTPException) as info:
        _settings(_Request(b"{}", "application/json; charset=utf-8"), None)
    assert info.value.status_code == 403


@pytest.mark.parametrize(
    "body,code",
    [
        (b"x" * 9000, 413),
        (b"{not json", 400),
        (b"\xff\xfe", 400),
        (b"[]", 400),
        (json.dumps({"public_fixture": "yes"}).encode(), 400),
        (json.dumps({}).encode(), 400),
    ],
)
def test_settings_body_errors(tmp_path, body, code):
    with pytest.raises(HTTPException) as info:
        _settings(_Request(body), tmp_path)
    assert info.value.status_code == code


def test_settings_delegates_to_prepare(tmp_path, monkeypatch):
    seen = {}

    async def prepare(data, workspace, defaults):
        seen.update(data=data, workspace=workspace)
        return "ok"

    monkeypatch.setattr(web_preflight, "prepare", prepare)
    body = json.dumps({"public_fixture": True, "root": "/x"}).encode()
    assert _settings(_Request(body), tmp_path) == "ok"
    assert seen == {"data": {"public_fixture": True, "root": "/x"}, "workspace": tmp_path}
