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

# GitHub owners: letters, digits, hyphens. Repo names: no "." or "..".
_OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/(?!\.\.?$)[A-Za-z0-9_.-]{1,100}$")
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


def _heading(result: Any, auto: Any) -> str:
    seconds = _metric(result, "seconds")
    if seconds is None:
        return "Verified fix"
    heading = f"Verified fix in {seconds:.2f} s"
    if auto is not None and _get(auto, "fixed") is True:
        auto_seconds = _metric(auto, "seconds")
        if (
            auto_seconds is not None
            and auto_seconds > 0
            and seconds > 0
            and seconds < auto_seconds
        ):
            ratio = auto_seconds / seconds
            if math.isfinite(ratio):
                heading += f" · {ratio:.2f}× faster than Auto alone"
    return heading


def _lane_stats(result: Any) -> tuple[int, int] | None:
    lanes = _get(result, "lanes")
    if not isinstance(lanes, list):
        return None
    real = [lane for lane in lanes if isinstance(lane, dict)]
    failed = sum(1 for lane in real if lane.get("status") == "red")
    return len(real), failed


def _stat_line(result: Any) -> str:
    parts: list[str] = []
    passed = _get(result, "passed_tests")
    if isinstance(passed, int) and not isinstance(passed, bool):
        parts.append(f"Tests passed: {passed}")
    cost = _metric(result, "usd_total")
    if cost is not None:
        parts.append(f"Modeled cost: ${cost:.4f}")
    model = _get(result, "model_sent")
    if isinstance(model, str) and _MODEL_RE.fullmatch(model):
        parts.append(f"Model: {model}")
    lanes = _lane_stats(result)
    if lanes is not None:
        tried, failed = lanes
        parts.append(f"Lanes: {tried} tried, {failed} failed")
    return " · ".join(parts)


def _fmt_time(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f} s"


def _fmt_cost(value: float | None) -> str:
    return "—" if value is None else f"${value:.4f}"


def _race_table(result: Any, auto: Any) -> list[str]:
    lines = [
        "### Race vs Auto",
        "",
        "| Approach | Time to green | Modeled cost |",
        "| --- | --- | --- |",
    ]
    race_seconds = _metric(result, "seconds")
    race_cost = _metric(result, "usd_total")
    lines.append(f"| Race | {_fmt_time(race_seconds)} | {_fmt_cost(race_cost)} |")
    if auto is not None:
        auto_cost = _metric(auto, "usd_total")
        if _get(auto, "fixed") is True:
            auto_time = _fmt_time(_metric(auto, "seconds"))
        else:
            auto_time = "Did not verify"
        lines.append(f"| Auto | {auto_time} | {_fmt_cost(auto_cost)} |")
    return lines


def _code_span(text: str) -> str:
    text = _sanitize(text)
    longest = 0
    run = 0
    for char in text:
        if char == "`":
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    ticks = "`" * (longest + 1)
    if text.startswith("`") or text.endswith("`"):
        return f"{ticks} {text} {ticks}"
    return f"{ticks}{text}{ticks}"


def _footer(sha: str) -> str:
    return f"Head commit: `{sha[:12]}` · Photo Finish never pushes code."


def _insert_before_footer(body: str, addition: str) -> str:
    marker = "Head commit: "
    lines = body.split("\n")
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].startswith(marker):
            before = "\n".join(lines[:index]).rstrip("\n")
            after = "\n".join(lines[index:])
            if before:
                return before + "\n\n" + addition + "\n\n" + after
            return addition + "\n\n" + after
    return body.rstrip("\n") + "\n\n" + addition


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



def _patch_section(patch: str, sources: Any) -> list[str]:
    import difflib

    import sandbox

    try:
        blocks = sandbox.parse_blocks(patch, set(sources or ()))
    except ValueError:
        blocks = None
    if not blocks:
        fence = _fence_for(patch)
        return [
            "<details><summary>Verified patch</summary>",
            "",
            f"{fence}text",
            patch.rstrip("\n"),
            fence,
            "",
            "</details>",
        ]

    chunks: list[str] = []
    counts: dict[str, list[int]] = {}
    for block in blocks:
        search = _get(block, "search")
        replacement = _get(block, "replacement")
        path = _get(block, "path")
        diff_lines = list(
            difflib.unified_diff(
                search,
                replacement,
                fromfile="a/" + path,
                tofile="b/" + path,
                lineterm="",
            )
        )
        added = 0
        removed = 0
        for line in diff_lines[2:]:
            if line.startswith("+"):
                added += 1
            elif line.startswith("-"):
                removed += 1
        entry = counts.setdefault(path, [0, 0])
        entry[0] += added
        entry[1] += removed
        chunks.append("\n".join(diff_lines))
    diff_text = "\n".join(chunks)
    fence = _fence_for(diff_text)

    lines: list[str] = []
    for path, (added, removed) in counts.items():
        lines.append(f"{_code_span(path)} +{added} −{removed}")
    lines.append("")
    lines.append("<details><summary>Verified patch</summary>")
    lines.append("")
    lines.append("Hunk line numbers are relative to the displayed search blocks.")
    lines.append("")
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


def _compose(result: Any, patch: str, sha: str, *, auto: Any = None, sources: Any = None) -> str:
    patch = _sanitize(patch)
    lines = [f"## {_heading(result, auto)}", ""]
    stat = _stat_line(result)
    if stat:
        lines.append(stat)
        lines.append("")
    lines.extend(_race_table(result, auto))
    lines.append("")
    lines.extend(_patch_section(patch, sources))
    lines.append("")
    lines.append(_footer(sha))
    return "\n".join(lines)


def _compose_oversize(result: Any, sha: str, *, auto: Any = None) -> str:
    lines = [f"## {_heading(result, auto)}", ""]
    stat = _stat_line(result)
    if stat:
        lines.append(stat)
        lines.append("")
    lines.extend(_race_table(result, auto))
    lines.append("")
    lines.append("The verified patch is too large to include in this comment.")
    lines.append("")
    lines.append(_footer(sha))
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
