import argparse
import asyncio
import xml.etree.ElementTree as ET

from ci import pr_repair, prepared_comment


def test_default_camera_is_an_artifact(tmp_path, monkeypatch):
    from ci import camera_publish

    patch = "FILE: a.py\n<<<<<<< SEARCH\nold\n=======\nnew\n>>>>>>> REPLACE\n"

    async def run(settings, emit):
        emit({"type": "lane", "index": 0, "status": "running"})
        emit({"type": "lane", "index": 0, "status": "green"})
        return {
            "fixed": True, "patch": patch, "seconds": 1.5 if settings.mode == "race" else 4.5,
            "usd_total": 0.01, "winner": 0, "winning_round": 1, "passed_tests": 4,
            "lanes": [{"index": 0, "round": 1, "model_sent": "public-model", "status": "green"}],
        }

    def unexpected(*args):
        raise AssertionError("default must not publish")

    monkeypatch.setattr(prepared_comment.photo_finish, "run_repair", run)
    monkeypatch.setattr(camera_publish, "publish_camera", unexpected)
    settings = argparse.Namespace(
        root=".", node="test.py", source=["a.py"], image="fixture", pythonpath=".",
        min_passed=1, prepare_dir=tmp_path, publish_camera=False,
    )
    asyncio.run(prepared_comment.prepare(settings, {}, "owner/repo", "a" * 40))
    assert ET.parse(tmp_path / "finish-camera.svg").getroot().tag.endswith("svg")
    comment = (tmp_path / "comment.md").read_text()
    assert "## Verified fix in 1.50 s · 3.00× faster than Auto alone" in comment
    assert "### Race vs Auto" in comment
    assert "| Approach | Time to green | Modeled cost |" in comment
    assert "| --- | --- | --- |" in comment
    assert "Lanes: 1 tried, 0 failed" in comment
    assert "`a.py` +1 −1" in comment
    assert comment.index("`a.py` +1 −1") < comment.index("<details>")
    assert "3.00× faster than Auto alone" in comment
    assert "suggestion" in comment
    assert "Tests passed: 4" in comment
    assert "public-model" in comment

    posts = []
    monkeypatch.setattr(pr_repair, "_post_comment", lambda *args: posts.append(args))
    url = "https://github.com/owner/repo/actions/runs/12/artifacts/34"
    prepared_comment.post(argparse.Namespace(post_dir=tmp_path, artifact_url=url), "owner/repo", 9)
    assert len(posts) == 1
    assert posts[0][:2] == ("owner/repo", 9)
    assert url in posts[0][2]
    body = posts[0][2]
    footer = "Head commit: `aaaaaaaaaaaa` · Photo Finish never pushes code."
    assert footer in body
    assert body.index(url) < body.index(footer)


def test_camera_publish_is_an_expected_head_svg_only_commit(monkeypatch):
    from ci import camera_publish

    sha, oid = "a" * 40, "b" * 40
    event = {"pull_request": {
        "head": {"ref": "feature", "sha": sha, "repo": {"full_name": "owner/repo", "private": False}},
        "base": {"ref": "main"},
    }}
    calls = []

    def gh(payload):
        calls.append(payload)
        return {"data": {"createCommitOnBranch": {"commit": {"oid": oid}}}}

    monkeypatch.setattr(camera_publish, "_run_gh", gh)
    url = camera_publish.publish_camera(event, "owner/repo", sha, "<svg/>")
    assert url == f"https://raw.githubusercontent.com/owner/repo/{oid}/.photo-finish/finish-camera.svg"
    assert len(calls) == 1
    assert calls[0]["expectedHeadOid"] == sha
    assert calls[0]["branch"] == {"repositoryNameWithOwner": "owner/repo", "branchName": "feature"}
    assert calls[0]["fileChanges"] == {"additions": [
        {"path": ".photo-finish/finish-camera.svg", "contents": "PHN2Zy8+"}
    ]}


def test_unverified_auto_has_no_faster_claim(tmp_path, monkeypatch):
    patch = (
        "FILE: a.py\n"
        "<<<<<<< SEARCH\n"
        "++old\n"
        "--old\n"
        "=======\n"
        "++new\n"
        "--new\n"
        ">>>>>>> REPLACE\n"
    )

    async def run(settings, emit):
        if settings.mode == "race":
            return {
                "fixed": True, "patch": patch, "seconds": 1.5,
                "usd_total": 0.01, "winner": 0, "winning_round": 1, "passed_tests": 4,
                "lanes": [{"index": 0, "round": 1, "model_sent": "public-model", "status": "green"}],
            }
        return {
            "fixed": False, "patch": "", "seconds": 4.5,
            "usd_total": 0.02, "winner": None, "winning_round": None, "passed_tests": 0,
            "lanes": [{"index": 0, "round": 1, "model_sent": "public-model", "status": "red"}],
        }

    monkeypatch.setattr(prepared_comment.photo_finish, "run_repair", run)
    settings = argparse.Namespace(
        root=".", node="test.py", source=["a.py"], image="fixture", pythonpath=".",
        min_passed=1, prepare_dir=tmp_path, publish_camera=False,
    )
    asyncio.run(prepared_comment.prepare(settings, {}, "owner/repo", "a" * 40))
    comment = (tmp_path / "comment.md").read_text()
    assert "faster than Auto alone" not in comment
    assert "Did not verify" in comment
    assert "4.50 s" not in comment
    assert "`a.py` +2 −2" in comment
