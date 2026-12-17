"""Trusted composite-action runner that posts verified PR repair comments.

The module is intentionally self-contained. It validates the GitHub pull
request event, optionally runs the repair engine, and posts a single comment
through the ``gh`` CLI. It never pushes and never prints captured command
output.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, NoReturn

_OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MAX_BODY = 60000
_GH_TIMEOUT = 60
_MAX_ROUNDS = 2
_DISALLOWED_ACTOR = "dependabot[bot]"
_MODEL_RE = re.compile(r"[a-zA-Z0-9./_-]{1,120}")


def _fail(message: str) -> NoReturn:
    print(f"pr_repair: {message}", file=sys.stderr)
    raise SystemExit(1)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _load_event() -> dict[str, Any]:
    if os.environ.get("GITHUB_EVENT_NAME", "") != "pull_request":
        _fail("GITHUB_EVENT_NAME must be pull_request")
    path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not path:
        _fail("GITHUB_EVENT_PATH is required")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            event = json.load(handle)
    except (OSError, json.JSONDecodeError):
        _fail("cannot read GITHUB_EVENT_PATH")
    if not isinstance(event, dict):
        _fail("event payload must be a JSON object")
    return event


def _pr_number(event: dict[str, Any]) -> int:
    number = event.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        _fail("event number must be a positive integer")
    return number


def _validate_repository(event: dict[str, Any]) -> tuple[str, str]:
    repository = event.get("repository")
    if not isinstance(repository, dict):
        _fail("event missing repository")
    if repository.get("private") is not False:
        _fail("repository must be public")
    full_name = repository.get("full_name")
    if not isinstance(full_name, str) or not _OWNER_REPO_RE.fullmatch(full_name):
        _fail("repository.full_name is not a safe owner/repo")
    expected = os.environ.get("GITHUB_REPOSITORY", "")
    if not _OWNER_REPO_RE.fullmatch(expected):
        _fail("GITHUB_REPOSITORY is not a safe owner/repo")
    if full_name != expected:
        _fail("repository.full_name does not match GITHUB_REPOSITORY")

    pull_request = event.get("pull_request")
    if not isinstance(pull_request, dict):
        _fail("event missing pull_request")
    for side in ("head", "base"):
        branch = pull_request.get(side)
        if not isinstance(branch, dict):
            _fail(f"pull_request.{side} missing")
        side_repo = branch.get("repo")
        if not isinstance(side_repo, dict):
            _fail(f"pull_request.{side}.repo missing")
        if side_repo.get("full_name") != expected:
            _fail(f"pull_request.{side}.repo.full_name must equal GITHUB_REPOSITORY")

    head = pull_request.get("head")
    sha = head.get("sha") if isinstance(head, dict) else None
    if not isinstance(sha, str) or not _SHA_RE.fullmatch(sha):
        _fail("pull_request.head.sha must be a 40-char hex SHA")

    sender = event.get("sender")
    actor = sender.get("login") if isinstance(sender, dict) else None
    if actor == _DISALLOWED_ACTOR or os.environ.get("GITHUB_ACTOR") == _DISALLOWED_ACTOR:
        _fail("dependabot[bot] is not allowed")
    return full_name, sha


def _verified_patch(result: Any) -> str | None:
    if result is None:
        return None
    if _get(result, "fixed") is not True:
        return None
    patch = _get(result, "patch")
    if not isinstance(patch, str) or not patch.strip():
        return None
    return patch


def _metric(result: Any, key: str) -> float | None:
    value = _get(result, key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _meta(result: Any) -> list[str]:
    meta = []
    seconds = _metric(result, "seconds")
    cost = _metric(result, "usd_total")
    if seconds is not None:
        meta.append(f"seconds: {seconds:.2f}")
    if cost is not None:
        meta.append(f"estimated USD: {cost:.4f}")
    return meta


def _sanitize(text: str) -> str:
    return _CONTROL_RE.sub("", text)


def _fence_for(text: str) -> str:
    longest = 0
    run = 0
    for char in text:
        if char == "`":
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    return "`" * max(3, longest + 1)


def _fmt_seconds(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def _fmt_usd(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _benchmark_section(result: Any, auto: Any) -> list[str]:
    race_seconds = _metric(result, "seconds")
    race_cost = _metric(result, "usd_total")
    lines = ["## Benchmark", ""]
    lines.append("| Mode | Seconds | Modeled USD |")
    lines.append("| --- | --- | --- |")
    lines.append(f"| Race | {_fmt_seconds(race_seconds)} | {_fmt_usd(race_cost)} |")
    if auto is None:
        lines.append("")
        lines.append("No comparison.")
        lines.append("")
        return lines
    auto_seconds = _metric(auto, "seconds")
    auto_cost = _metric(auto, "usd_total")
    lines.append(f"| Auto | {_fmt_seconds(auto_seconds)} | {_fmt_usd(auto_cost)} |")
    lines.append("")
    if _get(result, "fixed") is not True or _get(auto, "fixed") is not True:
        lines.append("Auto did not verify")
        lines.append("")
        return lines
    if (
        race_seconds is not None
        and auto_seconds is not None
        and race_seconds > 0
        and auto_seconds > 0
    ):
        if race_seconds == auto_seconds:
            lines.append("Tie: both modes took the same time")
        elif auto_seconds < race_seconds:
            lines.append(f"Auto faster: {race_seconds / auto_seconds:.2f}x")
        else:
            lines.append(f"{auto_seconds / race_seconds:.2f}× faster than Auto alone")
        lines.append("")
    return lines


def _verified_section(result: Any) -> list[str]:
    lines: list[str] = []
    passed = _get(result, "passed_tests")
    if isinstance(passed, int) and not isinstance(passed, bool):
        lines.append(f"Tests passed: {passed}")
    model = _get(result, "model_sent")
    if isinstance(model, str) and _MODEL_RE.fullmatch(model):
        lines.append(f"Model: {model}")
    if lines:
        lines.append("")
    return lines


def _patch_section(patch: str, sources: Any) -> list[str]:
    import difflib

    import sandbox

    lines = ["<details><summary>Verified patch</summary>", ""]
    try:
        blocks = sandbox.parse_blocks(patch, set(sources or ()))
    except ValueError:
        blocks = None
    if blocks:
        chunks: list[str] = []
        for block in blocks:
            search = _get(block, "search")
            replacement = _get(block, "replacement")
            path = _get(block, "path")
            diff = difflib.unified_diff(
                search,
                replacement,
                fromfile="a/" + path,
                tofile="b/" + path,
                lineterm="",
            )
            chunks.append("\n".join(diff))
        diff_text = "\n".join(chunks)
        fence = _fence_for(diff_text)
        lines.append("Hunk line numbers are relative to the displayed search blocks.")
        lines.append(f"{fence}diff")
        lines.append(diff_text)
        lines.append(fence)
        if len(blocks) == 1 and sum(
            1 for line in diff_text.splitlines() if line.startswith("@@")
        ) == 1:
            suggestion = "\n".join(_get(blocks[0], "replacement"))
            lines.append("")
            lines.append(
                "Note: GitHub applies suggestions only inline; this is informational and is not auto-applied."
            )
            sfence = _fence_for(suggestion)
            lines.append(f"{sfence}suggestion")
            lines.append(suggestion)
            lines.append(sfence)
        lines.append("")
        lines.append("</details>")
        return lines
    fence = _fence_for(patch)
    lines.append(f"{fence}text")
    lines.append(patch.rstrip("\n"))
    lines.append(fence)
    lines.append("")
    lines.append("</details>")
    return lines


def _compose(result: Any, patch: str, sha: str, *, auto: Any = None, sources: Any = None) -> str:
    patch = _sanitize(patch)
    lines = ["## 🏁 Photo Finish", "", "Automated repair verified a fix.", ""]
    meta = _meta(result)
    if meta:
        lines.append("; ".join(meta))
        lines.append("")
    lines.extend(_benchmark_section(result, auto))
    lines.extend(_verified_section(result))
    lines.append(f"Head commit: {sha}")
    lines.append("")
    lines.extend(_patch_section(patch, sources))
    return "\n".join(lines)


def _compose_oversize(result: Any, sha: str, *, auto: Any = None) -> str:
    lines = ["Automated repair verified a fix, but the patch is too large to include in a comment.", ""]
    meta = _meta(result)
    if meta:
        lines.append("; ".join(meta))
        lines.append("")
    lines.extend(_benchmark_section(result, auto))
    lines.extend(_verified_section(result))
    lines.append(f"Head commit: {sha}")
    return "\n".join(lines)


def _render_comment(result: Any, patch: str, sha: str, *, auto: Any = None, sources: Any = None) -> str:
    body = _compose(result, patch, sha, auto=auto, sources=sources)
    if len(body) <= _MAX_BODY:
        return body
    return _compose_oversize(result, sha, auto=auto)


def _post_comment(repository: str, number: int, body: str) -> None:
    payload = json.dumps({"body": body})
    argv = [
        "gh",
        "api",
        "--hostname",
        "github.com",
        f"repos/{repository}/issues/{number}/comments",
        "--method",
        "POST",
        "--input",
        "-",
    ]
    env = {k: v for k, v in os.environ.items() if k != "FIREWORKS_NEXUS_API_KEY"}
    try:
        completed = subprocess.run(
            argv,
            input=payload,
            text=True,
            capture_output=True,
            timeout=_GH_TIMEOUT,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        _fail("gh api could not run")
    if completed.returncode != 0:
        _fail(f"gh api exited with status {completed.returncode}")


def _load_dry_run(path: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        _fail("cannot read dry-run result")


async def _run_live(args: argparse.Namespace) -> Any:
    import photo_finish

    ns = argparse.Namespace(
        root=args.root,
        test=args.node,
        source=list(args.source),
        image=args.image,
        pythonpath=args.pythonpath,
        min_passed=args.min_passed,
        max_rounds=_MAX_ROUNDS,
        mode="race",
        edit_format="blocks",
    )
    return await photo_finish.run_repair(ns)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="pr_repair")
    parser.add_argument("--root", default=None)
    parser.add_argument("--node", default=None)
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--image", default=None)
    parser.add_argument("--pythonpath", default=None)
    parser.add_argument("--min-passed", type=int, default=None)
    parser.add_argument("--dry-run-result", default=None)
    parser.add_argument("--prepare-dir", type=Path, default=None)
    parser.add_argument("--post-dir", type=Path, default=None)
    parser.add_argument("--publish-camera", action="store_true")
    parser.add_argument("--artifact-url", default="")
    args = parser.parse_args(argv)

    if args.post_dir is not None and (
        args.prepare_dir is not None or args.dry_run_result is not None
    ):
        parser.error("--post-dir is exclusive of --prepare-dir and --dry-run-result")
    if args.publish_camera and args.prepare_dir is None:
        parser.error("--publish-camera requires --prepare-dir")
    if args.artifact_url and args.post_dir is None:
        parser.error("--artifact-url requires --post-dir")

    if args.post_dir is None:
        for name in ("root", "node", "image", "pythonpath", "min_passed"):
            if getattr(args, name) is None:
                parser.error(f"--{name.replace('_', '-')} is required")

    return args


def _valid_metrics(result: Any) -> bool:
    return _metric(result, "seconds") is not None and _metric(result, "usd_total") is not None


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    event = _load_event()
    number = _pr_number(event)
    repository, sha = _validate_repository(event)

    if args.post_dir is not None:
        from ci.prepared_comment import post

        post(args, repository, number)
        return 0

    if args.prepare_dir is not None:
        from ci.prepared_comment import prepare

        asyncio.run(prepare(args, event, repository, sha))
        return 0

    if args.dry_run_result:
        result = _load_dry_run(args.dry_run_result)
        patch = _verified_patch(result)
        if patch is None:
            print("pr_repair: dry-run result is not a verified fix", file=sys.stderr)
            return 0
        if not _valid_metrics(result):
            print("pr_repair: dry-run result has invalid metrics", file=sys.stderr)
            return 0
        print(_render_comment(result, patch, sha, sources=args.source))
        return 0

    result = asyncio.run(_run_live(args))
    patch = _verified_patch(result)
    if patch is None:
        return 0
    if not _valid_metrics(result):
        return 0
    _post_comment(repository, number, _render_comment(result, patch, sha, sources=args.source))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
