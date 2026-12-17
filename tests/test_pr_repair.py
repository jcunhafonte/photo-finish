"""Tests for ci.pr_repair."""
from __future__ import annotations

import json
import sys
import types

import pytest

from ci import pr_repair

HEX40 = "0123456789abcdef0123456789abcdef01234567"
REPO = "owner/repo"
ARGV = [
    "--root", "/repo",
    "--node", "node",
    "--source", "a.py",
    "--image", "img",
    "--pythonpath", "/py",
    "--min-passed", "1",
]


def _event(**overrides):
    event = {
        "number": 7,
        "repository": {"full_name": REPO, "private": False},
        "pull_request": {
            "head": {"repo": {"full_name": REPO}, "sha": HEX40},
            "base": {"repo": {"full_name": REPO}},
        },
        "sender": {"login": "alice"},
    }
    event.update(overrides)
    return event


def _result(**overrides):
    result = {
        "fixed": True,
        "patch": "<<<<<<< SEARCH\n-a\n=======\n+b\n>>>>>>> REPLACE\n",
        "seconds": 1.5,
        "usd_total": 0.0123,
    }
    result.update(overrides)
    return result


@pytest.fixture
def env(tmp_path, monkeypatch):
    def setup(event=None):
        path = tmp_path / "event.json"
        path.write_text(json.dumps(event or _event()), encoding="utf-8")
        monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
        monkeypatch.setenv("GITHUB_ACTOR", "alice")

    return setup


def _engine(monkeypatch, result, captured):
    async def fake(ns):
        captured.update(vars(ns))
        return result

    module = types.ModuleType("photo_finish")
    module.run_repair = fake
    monkeypatch.setitem(sys.modules, "photo_finish", module)


def _post(monkeypatch, captured):
    def fake(repository, number, body):
        captured.update(repository=repository, number=number, body=body)

    monkeypatch.setattr(pr_repair, "_post_comment", fake)


def test_live_routes_verified_fix(env, monkeypatch):
    env()
    engine, post = {}, {}
    _engine(monkeypatch, _result(), engine)
    _post(monkeypatch, post)

    assert pr_repair.main(ARGV) == 0
    assert engine["mode"] == "race"
    assert engine["max_rounds"] == 2
    assert engine["edit_format"] == "blocks"
    assert engine["root"] == "/repo"
    assert engine["source"] == ["a.py"]
    assert engine["test"] == "node"
    assert post["repository"] == REPO
    assert post["number"] == 7
    assert "+b" in post["body"]
    assert "1.50" in post["body"]
    assert "0.0123" in post["body"]
    assert f"Head commit: `{HEX40[:12]}` · Photo Finish never pushes code." in post["body"]


def test_dry_run_prints_without_posting(env, monkeypatch, tmp_path, capsys):
    env()
    result_path = tmp_path / "result.json"
    result_path.write_text(json.dumps(_result()), encoding="utf-8")
    post = {}
    _post(monkeypatch, post)

    assert pr_repair.main([*ARGV, "--dry-run-result", str(result_path)]) == 0
    assert post == {}
    assert "Verified fix in 1.50 s" in capsys.readouterr().out


def test_unfixed_does_not_post(env, monkeypatch):
    env()
    engine, post = {}, {}
    _engine(monkeypatch, _result(fixed=False), engine)
    _post(monkeypatch, post)

    assert pr_repair.main(ARGV) == 0
    assert post == {}


def test_private_rejected_before_engine(env, monkeypatch):
    env(_event(repository={"full_name": REPO, "private": True}))
    engine, post = {}, {}
    _engine(monkeypatch, _result(), engine)
    _post(monkeypatch, post)

    with pytest.raises(SystemExit):
        pr_repair.main(ARGV)
    assert engine == {}
    assert post == {}


def test_fork_rejected_before_engine(env, monkeypatch):
    event = _event()
    event["pull_request"]["head"]["repo"]["full_name"] = "fork/repo"
    env(event)
    engine, post = {}, {}
    _engine(monkeypatch, _result(), engine)
    _post(monkeypatch, post)

    with pytest.raises(SystemExit):
        pr_repair.main(ARGV)
    assert engine == {}
    assert post == {}


def test_dynamic_fencing(env, monkeypatch):
    env()
    engine, post = {}, {}
    _engine(monkeypatch, _result(patch="```\ncode\n```\n"), engine)
    _post(monkeypatch, post)

    assert pr_repair.main(ARGV) == 0
    assert "````text" in post["body"]


def test_post_comment_argv_and_isolation(monkeypatch):
    captured = {}

    class Completed:
        returncode = 0

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return Completed()

    monkeypatch.setattr(pr_repair.subprocess, "run", fake_run)
    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "secret")

    pr_repair._post_comment(REPO, 7, "hello")

    argv = captured["argv"]
    assert argv[:2] == ["gh", "api"]
    assert argv[2:4] == ["--hostname", "github.com"]
    assert f"repos/{REPO}/issues/7/comments" in argv
    assert argv[argv.index("--method") + 1] == "POST"
    assert argv[argv.index("--input") + 1] == "-"
    assert json.loads(captured["kwargs"]["input"]) == {"body": "hello"}
    assert "FIREWORKS_NEXUS_API_KEY" not in captured["kwargs"]["env"]
    assert captured["kwargs"]["check"] is False
