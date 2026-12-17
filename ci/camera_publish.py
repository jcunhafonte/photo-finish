"""Publish the finish-camera SVG to a PR head branch via GitHub GraphQL.

Creates a single-file commit on the PR head branch using the
``createCommitOnBranch`` mutation with ``expectedHeadOid`` for an atomic,
fast-forward-only update. No local git, no force, additions only.

The caller is trusted to invoke this only after a true opt-in; this module
performs no opt-in check of its own.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
from collections.abc import Mapping
from typing import Any

_SVG_PATH = ".photo-finish/finish-camera.svg"
_RAW_HOST = "raw.githubusercontent.com"
_GH_HOSTNAME = "github.com"
_TIMEOUT_SECONDS = 60

# Full 40-hex object id.
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
# owner/name repository shape.
# GitHub owners: letters, digits, hyphens. Repo names: no "." or "..".
_REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/(?!\.\.?$)[A-Za-z0-9_.-]{1,100}$")
# Conservative safe branch name: only these characters, no leading dash,
# no "..", no "//", no trailing "/", ".", or ".lock".
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")

# Environment variables that must never leak into the gh subprocess.
# The model API key matches ci/pr_repair.py; the rest are alternate GitHub
# hosts / targets that could redirect the mutation away from github.com.
_STRIPPED_ENV = frozenset(
    {
        "FIREWORKS_NEXUS_API_KEY",
        "GH_HOST",
        "GH_REPO",
        "GH_CONFIG_DIR",
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
    }
)

_MUTATION = """
mutation($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) {
    commit {
      oid
    }
  }
}
""".strip()


def _mapping(value: Any) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _validate_repository(repository: Any) -> str:
    if not isinstance(repository, str) or not _REPO_RE.fullmatch(repository):
        raise RuntimeError("invalid repository")
    return repository


def _validate_branch(ref: Any, base_ref: Any) -> str:
    if not isinstance(ref, str) or not ref:
        raise RuntimeError("invalid branch")
    if not _BRANCH_RE.fullmatch(ref):
        raise RuntimeError("invalid branch")
    if ref.startswith("-") or ref.endswith(("/", ".")):
        raise RuntimeError("invalid branch")
    if ".." in ref or "//" in ref:
        raise RuntimeError("invalid branch")
    for part in ref.split("/"):
        if not part or part.startswith(".") or part.endswith(".lock"):
            raise RuntimeError("invalid branch")
    if isinstance(base_ref, str) and ref == base_ref:
        raise RuntimeError("refusing to commit to base branch")
    return ref


def _extract_branch(event: Any, repository: str, head_sha: str) -> str:
    """Validate the PR event and return the head branch name."""
    pull_request = _mapping(_mapping(event).get("pull_request"))
    head = _mapping(pull_request.get("head"))
    base = _mapping(pull_request.get("base"))
    if not head or not base:
        raise RuntimeError("invalid event")

    head_repo = _mapping(head.get("repo"))
    if not head_repo:
        raise RuntimeError("invalid event")
    if head_repo.get("full_name") != repository:
        raise RuntimeError("head repository does not match")
    if head_repo.get("private") is not False:
        raise RuntimeError("head repository is not public")

    event_sha = head.get("sha")
    if not isinstance(event_sha, str) or not _SHA_RE.fullmatch(event_sha):
        raise RuntimeError("invalid head sha")
    if event_sha != head_sha:
        raise RuntimeError("head sha does not match event")

    base_ref = base.get("ref")
    if not isinstance(base_ref, str) or not base_ref:
        raise RuntimeError("invalid base ref")

    base_repo = _mapping(base.get("repo"))
    if base_repo:
        base_name = base_repo.get("full_name")
        if base_name is not None and base_name != repository:
            raise RuntimeError("base repository does not match")

    return _validate_branch(head.get("ref"), base_ref)


def _build_input(repository: str, branch: str, head_sha: str, svg: str) -> dict:
    if not isinstance(svg, str) or not svg:
        raise RuntimeError("invalid svg")
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return {
        "branch": {
            "repositoryNameWithOwner": repository,
            "branchName": branch,
        },
        "expectedHeadOid": head_sha,
        "message": {"headline": "Add finish-camera SVG"},
        "fileChanges": {
            "additions": [{"path": _SVG_PATH, "contents": encoded}],
        },
    }


def _subprocess_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV}


def _run_gh(payload: dict) -> Any:
    body = {"query": _MUTATION, "variables": {"input": payload}}
    try:
        completed = subprocess.run(
            ["gh", "api", "graphql", "--hostname", _GH_HOSTNAME, "--input", "-"],
            input=json.dumps(body),
            capture_output=True,
            text=True,
            timeout=_TIMEOUT_SECONDS,
            env=_subprocess_env(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("failed to run gh")
    if completed.returncode != 0:
        raise RuntimeError("gh command failed")
    try:
        return json.loads(completed.stdout)
    except (TypeError, ValueError):
        raise RuntimeError("invalid gh response")


def _parse_oid(response: Any) -> str:
    data = _mapping(_mapping(response).get("data"))
    commit = _mapping(data.get("createCommitOnBranch"))
    commit_obj = _mapping(commit.get("commit"))
    if not commit_obj:
        raise RuntimeError("invalid gh response")
    oid = commit_obj.get("oid")
    if not isinstance(oid, str) or not _SHA_RE.fullmatch(oid):
        raise RuntimeError("invalid commit oid")
    return oid


def publish_camera(event: Any, repository: Any, head_sha: Any, svg: Any) -> str:
    """Publish ``svg`` to the PR head branch and return its raw HTTPS URL.

    Raises ``RuntimeError`` with a static message on any validation or
    command failure. Never prints private CLI output.
    """
    repo = _validate_repository(repository)
    if not isinstance(head_sha, str) or not _SHA_RE.fullmatch(head_sha):
        raise RuntimeError("invalid head sha")
    branch = _extract_branch(event, repo, head_sha)
    payload = _build_input(repo, branch, head_sha, svg)
    response = _run_gh(payload)
    oid = _parse_oid(response)
    return f"https://{_RAW_HOST}/{repo}/{oid}/{_SVG_PATH}"
