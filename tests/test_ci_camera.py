import base64
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from ci import camera_publish as cp
from ci import finish_camera as fc

NS = "{http://www.w3.org/2000/svg}"
SHA = "a" * 40
OID = "b" * 40


# ---- finish camera SVG ---------------------------------------------------


def _lane(mode, index, status):
    return {"type": "lane", "mode": mode, "index": index, "status": status}


FRAMES = [
    (0.0, _lane("race", 0, "running")),
    (0.0, _lane("race", 1, "running")),
    (0.0, _lane("auto", 0, "running")),
    (1.0, _lane("race", 1, "target")),
    (2.0, _lane("race", 0, "red")),
    (3.0, _lane("race", 1, "green")),
    (3.5, _lane("race", 2, "cancelled")),
]


def _parse(svg):
    assert svg.startswith('<?xml version="1.0" encoding="UTF-8"?>\n')
    return ET.fromstring(svg.split("\n", 1)[1])


def _lines(root, **match):
    return [e for e in root.iter(f"{NS}line") if all(e.get(k) == v for k, v in match.items())]


def test_render_is_deterministic_and_valid():
    a = fc.render_svg(FRAMES, 1, 3.0)
    assert a == fc.render_svg(FRAMES, 1, 3.0)
    root = _parse(a)
    assert root.get("viewBox") == f"0 0 {fc.W} {fc.H}"
    labels = [t.text for t in root.iter(f"{NS}text")]
    for row in fc.ROWS:
        assert row in labels
    assert "Finish 3.00 s" in labels
    assert "Elapsed time" in labels


def test_winner_lane_is_thick_yellow_up_to_finish():
    root = _parse(fc.render_svg(FRAMES, 1, 3.0))
    winners = _lines(root, stroke=fc.YELLOW, **{"stroke-width": "6.0"})
    assert len(winners) == 2  # running 0..1, then target 1..finish
    assert winners[-1].get("x2") == f"{fc.PAD_L + 3.0 / 5 * (fc.W - fc.PAD_L - fc.PAD_R):.1f}"
    finish = [c for c in root.iter(f"{NS}circle") if c.get("fill") == fc.YELLOW]
    assert len(finish) == 1 and finish[0].get("r") == "4"


def test_red_and_cancelled_lanes_get_end_dots():
    root = _parse(fc.render_svg(FRAMES, 1, 3.0))
    fills = sorted(c.get("fill") for c in root.iter(f"{NS}circle") if c.get("r") == "2.5")
    assert fills == sorted([fc.RED, fc.MUTED])


def test_auto_overrun_draws_arrow():
    frames = [(0.0, _lane("auto", 0, "running")), (40.0, _lane("auto", 0, "suite"))]
    root = _parse(fc.render_svg(frames, 0, 2.0))
    assert root.find(f"{NS}defs/{NS}marker") is not None
    assert _lines(root, **{"marker-end": "url(#arrow)"})


def test_auto_without_overrun_has_no_arrow():
    root = _parse(fc.render_svg(FRAMES, 1, 3.0))
    assert root.find(f"{NS}defs") is None


@pytest.mark.parametrize(
    "frame",
    [
        (-1.0, _lane("race", 0, "running")),
        (float("nan"), _lane("race", 0, "running")),
        (True, _lane("race", 0, "running")),
        (0.0, "not a dict"),
        (0.0, {"type": "result"}),
        (0.0, _lane("race", 0, "weird")),
        (0.0, _lane("race", True, "running")),
        (0.0, _lane("race", 8, "running")),
        (0.0, _lane("other", 0, "running")),
    ],
)
def test_bad_frames_are_ignored(frame):
    base = fc.render_svg([], 0, 1.0)
    assert fc.render_svg([frame, (1.0, _lane("race", 0, "red"))], 0, 1.0).count("<line") == base.count("<line")


def test_text_is_escaped():
    frames = [(0.0, {"type": "lane", "mode": "race", "index": 0, "status": "running", "label": "<script>"})]
    assert "<script>" not in fc.render_svg(frames, 0, 1.0)


@pytest.mark.parametrize("winner", [-1, 8, True, "1", None])
def test_render_rejects_bad_winner(winner):
    with pytest.raises(ValueError, match="winner"):
        fc.render_svg([], winner, 1.0)


@pytest.mark.parametrize("seconds", [-1, float("inf"), "1", None, True])
def test_render_rejects_bad_seconds(seconds):
    with pytest.raises(ValueError, match="seconds"):
        fc.render_svg([], 0, seconds)


def test_main_writes_svg_from_replay(tmp_path):
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({
        "frames": [
            [0, _lane("race", 0, "running")],
            "garbage",
            [1, 2, 3],
            ["x", {}],
            [2500, {"type": "result", "mode": "auto", "winner": 7, "seconds": 9}],
            [3000, _lane("race", 0, "green")],
            [3000, {"type": "result", "mode": "race", "winner": 0, "seconds": 3.0}],
        ]
    }))
    out = tmp_path / "nested" / "camera.svg"
    fc.main(["--replay", str(replay), "--output", str(out)])
    root = _parse(out.read_text())
    assert "Finish 3.00 s" in [t.text for t in root.iter(f"{NS}text")]


def test_main_requires_race_result(tmp_path):
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({"frames": [[0, _lane("race", 0, "running")]]}))
    with pytest.raises(SystemExit, match="no result"):
        fc.main(["--replay", str(replay), "--output", str(tmp_path / "x.svg")])


def test_main_renders_recorded_demo():
    replay = Path(__file__).resolve().parent.parent / "static" / "demo-featured.json"
    data = json.loads(replay.read_text())
    if not any(isinstance(f, list) and len(f) == 2 and isinstance(f[1], dict) and f[1].get("type") == "result" for f in data.get("frames", [])):
        pytest.skip("featured replay has no frames list")
    out = Path(__file__).parent / "_camera_tmp.svg"
    try:
        fc.main(["--replay", str(replay), "--output", str(out)])
        _parse(out.read_text())
    finally:
        out.unlink(missing_ok=True)


# ---- camera publish ------------------------------------------------------


def _event(**changes):
    event = {
        "pull_request": {
            "head": {"sha": SHA, "ref": "feature/x", "repo": {"full_name": "owner/repo", "private": False}},
            "base": {"ref": "main", "repo": {"full_name": "owner/repo"}},
        }
    }
    pr = event["pull_request"]
    for path, value in changes.items():
        target = pr
        keys = path.split("__")
        for key in keys[:-1]:
            target = target[key]
        if value is _DELETE:
            target.pop(keys[-1])
        else:
            target[keys[-1]] = value
    return event


_DELETE = object()


@pytest.mark.parametrize("repo", ["owner/repo", "cloudbeds/photo-finish", "a-b/d_e.f", "o/.github", "a/..x"])
def test_validate_repository_ok(repo):
    assert cp._validate_repository(repo) == repo


@pytest.mark.parametrize(
    "repo",
    [None, "", "owner", "owner/repo/x", "own er/repo", "owner/", "../x", "./x", "owner/..",
     "owner/.", "-owner/repo", "own_er/repo", "o.wner/repo", "a" * 40 + "/repo"],
)
def test_validate_repository_rejects(repo):
    with pytest.raises(RuntimeError, match="invalid repository"):
        cp._validate_repository(repo)


@pytest.mark.parametrize("ref", ["feature/x", "fix-1", "a.b", "v1/2/3"])
def test_validate_branch_ok(ref):
    assert cp._validate_branch(ref, "main") == ref


@pytest.mark.parametrize(
    "ref",
    [None, "", "-x", "x/", "x.", "a..b", "a//b", ".hidden", "a/.b", "x.lock", "a/b.lock", "sp ace", "a~1", "a^", "a:b"],
)
def test_validate_branch_rejects(ref):
    with pytest.raises(RuntimeError, match="invalid branch"):
        cp._validate_branch(ref, "main")


def test_validate_branch_refuses_base():
    with pytest.raises(RuntimeError, match="base branch"):
        cp._validate_branch("main", "main")


def test_extract_branch_ok():
    assert cp._extract_branch(_event(), "owner/repo", SHA) == "feature/x"
    assert cp._extract_branch(_event(base__repo=_DELETE), "owner/repo", SHA) == "feature/x"
    assert cp._extract_branch(_event(base__repo={"full_name": None}), "owner/repo", SHA) == "feature/x"


@pytest.mark.parametrize(
    "changes,error",
    [
        ({"head": _DELETE}, "invalid event"),
        ({"base": _DELETE}, "invalid event"),
        ({"head__repo": _DELETE}, "invalid event"),
        ({"head__repo": {"full_name": "fork/repo", "private": False}}, "does not match"),
        ({"head__repo": {"full_name": "owner/repo", "private": True}}, "not public"),
        ({"head__repo": {"full_name": "owner/repo"}}, "not public"),
        ({"head__sha": "short"}, "invalid head sha"),
        ({"head__sha": "c" * 40}, "does not match event"),
        ({"base__ref": ""}, "invalid base ref"),
        ({"base__repo": {"full_name": "other/repo"}}, "base repository"),
        ({"head__ref": "main"}, "base branch"),
    ],
)
def test_extract_branch_rejects(changes, error):
    with pytest.raises(RuntimeError, match=error):
        cp._extract_branch(_event(**changes), "owner/repo", SHA)


def test_extract_branch_rejects_non_mapping():
    for event in (None, [], {"pull_request": "x"}):
        with pytest.raises(RuntimeError, match="invalid event"):
            cp._extract_branch(event, "owner/repo", SHA)


def test_build_input_is_additions_only():
    payload = cp._build_input("owner/repo", "feature/x", SHA, "<svg/>")
    assert payload["expectedHeadOid"] == SHA
    additions = payload["fileChanges"]["additions"]
    assert additions == [{"path": ".photo-finish/finish-camera.svg", "contents": base64.b64encode(b"<svg/>").decode()}]
    assert "deletions" not in payload["fileChanges"]
    for svg in ("", None, b"<svg/>"):
        with pytest.raises(RuntimeError, match="invalid svg"):
            cp._build_input("owner/repo", "feature/x", SHA, svg)


def test_subprocess_env_strips_secrets(monkeypatch):
    for name in cp._STRIPPED_ENV:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("GITHUB_TOKEN", "keep")
    env = cp._subprocess_env()
    assert not set(env) & cp._STRIPPED_ENV
    assert env["GITHUB_TOKEN"] == "keep"


def _completed(returncode=0, stdout=""):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="private detail")


def test_run_gh_sends_mutation_to_github_com(monkeypatch):
    seen = {}

    def run(cmd, **kwargs):
        seen.update(cmd=cmd, **kwargs)
        return _completed(stdout='{"ok": 1}')

    monkeypatch.setenv("FIREWORKS_NEXUS_API_KEY", "secret")
    monkeypatch.setattr(cp.subprocess, "run", run)
    assert cp._run_gh({"a": 1}) == {"ok": 1}
    assert seen["cmd"] == ["gh", "api", "graphql", "--hostname", "github.com", "--input", "-"]
    body = json.loads(seen["input"])
    assert "createCommitOnBranch" in body["query"]
    assert body["variables"] == {"input": {"a": 1}}
    assert "FIREWORKS_NEXUS_API_KEY" not in seen["env"]
    assert seen["timeout"] == cp._TIMEOUT_SECONDS


@pytest.mark.parametrize(
    "behavior,error",
    [
        (OSError("no gh"), "failed to run gh"),
        (subprocess.TimeoutExpired("gh", 60), "failed to run gh"),
        (_completed(returncode=1), "gh command failed"),
        (_completed(stdout="not json"), "invalid gh response"),
    ],
)
def test_run_gh_errors_are_static(monkeypatch, behavior, error):
    def run(*a, **k):
        if isinstance(behavior, BaseException):
            raise behavior
        return behavior

    monkeypatch.setattr(cp.subprocess, "run", run)
    with pytest.raises(RuntimeError, match=error) as info:
        cp._run_gh({})
    assert "private detail" not in str(info.value)


@pytest.mark.parametrize(
    "response,error",
    [
        (None, "invalid gh response"),
        ({"data": {}}, "invalid gh response"),
        ({"data": {"createCommitOnBranch": {"commit": {"oid": "xyz"}}}}, "invalid commit oid"),
        ({"data": {"createCommitOnBranch": {"commit": {"oid": None}}}}, "invalid commit oid"),
    ],
)
def test_parse_oid_errors(response, error):
    with pytest.raises(RuntimeError, match=error):
        cp._parse_oid(response)


def test_publish_camera_end_to_end(monkeypatch):
    sent = {}

    def gh(payload):
        sent.update(payload)
        return {"data": {"createCommitOnBranch": {"commit": {"oid": OID}}}}

    monkeypatch.setattr(cp, "_run_gh", gh)
    url = cp.publish_camera(_event(), "owner/repo", SHA, "<svg/>")
    assert url == f"https://raw.githubusercontent.com/owner/repo/{OID}/.photo-finish/finish-camera.svg"
    assert sent["branch"] == {"repositoryNameWithOwner": "owner/repo", "branchName": "feature/x"}


@pytest.mark.parametrize("sha", [None, "short", "A" * 40])
def test_publish_camera_rejects_bad_sha(sha):
    with pytest.raises(RuntimeError, match="invalid head sha"):
        cp.publish_camera(_event(), "owner/repo", sha, "<svg/>")
