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
from typing import Any, NoReturn

_OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MAX_BODY = 60000
_GH_TIMEOUT = 60
_MAX_ROUNDS = 2
_DISALLOWED_ACTOR = "dependabot[bot]"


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


def _compose(result: Any, patch: str, sha: str) -> str:
    patch = _sanitize(patch)
    fence = _fence_for(patch)
    lines = ["Automated repair verified a fix.", ""]
    meta = _meta(result)
    if meta:
        lines.append("; ".join(meta))
        lines.append("")
    lines.append(f"Head commit: {sha}")
    lines.append("")
    lines.append(f"{fence}text")
    lines.append(patch.rstrip("\n"))
    lines.append(fence)
    return "\n".join(lines)


def _compose_oversize(result: Any, sha: str) -> str:
    lines = ["Automated repair verified a fix, but the patch is too large to include in a comment.", ""]
    meta = _meta(result)
    if meta:
        lines.append("; ".join(meta))
        lines.append("")
    lines.append(f"Head commit: {sha}")
    return "\n".join(lines)


def _render_comment(result: Any, patch: str, sha: str) -> str:
    body = _compose(result, patch, sha)
    if len(body) <= _MAX_BODY:
        return body
    return _compose_oversize(result, sha)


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
    parser.add_argument("--root", required=True)
    parser.add_argument("--node", required=True)
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--image", required=True)
    parser.add_argument("--pythonpath", required=True)
    parser.add_argument("--min-passed", type=int, required=True)
    parser.add_argument("--dry-run-result", default=None)
    return parser.parse_args(argv)


def _valid_metrics(result: Any) -> bool:
    return _metric(result, "seconds") is not None and _metric(result, "usd_total") is not None


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    event = _load_event()
    number = _pr_number(event)
    repository, sha = _validate_repository(event)

    if args.dry_run_result:
        result = _load_dry_run(args.dry_run_result)
        patch = _verified_patch(result)
        if patch is None:
            print("pr_repair: dry-run result is not a verified fix", file=sys.stderr)
            return 0
        if not _valid_metrics(result):
            print("pr_repair: dry-run result has invalid metrics", file=sys.stderr)
            return 0
        print(_render_comment(result, patch, sha))
        return 0

    result = asyncio.run(_run_live(args))
    patch = _verified_patch(result)
    if patch is None:
        return 0
    if not _valid_metrics(result):
        return 0
    _post_comment(repository, number, _render_comment(result, patch, sha))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
