"""Offline fixture preparer for photo-finish evaluation cases."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import tarfile
import tempfile
import textwrap
from pathlib import Path

from sandbox import pytest_run

REPOS = {
    "boltons": {
        "revision": "d31d821d56c8f7756af9c30a864077f2e5855321",
        "package": "boltons",
    },
    "semver": {
        "revision": "75decc013a8aeeafef3bb0083aa692faef867845",
        "package": "src/semver",
    },
    "packaging": {
        "revision": "6d717f61c220a9369ecfeb03a18e9d05d88ef8d0",
        "package": "src/packaging",
    },
}

VISIBLE_REL = "tests/test_contract.py"
VISIBLE_NODE = "tests/test_contract.py::test_contract"
HOLDOUT_REL = "tests/test_holdout.py"
HOLDOUT_NODE = "tests/test_holdout.py::test_holdout"
MAX_WORKERS = 4


async def run_pytest(root: Path, pythonpath: str, node: str | None = None):
    return await pytest_run(root, "photo-finish-pytest:local", pythonpath, node)


def extract_repo(repos_dir: Path, name: str, dest: Path) -> None:
    repo = repos_dir / f"photo-finish-fixture-{name}"
    revision = REPOS[name]["revision"]
    archive = subprocess.run(
        ["git", "-C", str(repo), "archive", revision],
        check=True,
        capture_output=True,
    )
    with tempfile.NamedTemporaryFile(suffix=".tar") as handle:
        handle.write(archive.stdout)
        handle.flush()
        with tarfile.open(handle.name) as tar:
            tar.extractall(dest, filter="data")


def prepare_cache(repos_dir: Path, cache_dir: Path) -> dict[str, Path]:
    cache: dict[str, Path] = {}
    for name in REPOS:
        dest = cache_dir / name
        dest.mkdir(parents=True, exist_ok=True)
        try:
            extract_repo(repos_dir, name, dest)
        except (subprocess.CalledProcessError, OSError):
            continue
        cache[name] = dest
    return cache


def copy_package(src_root: Path, package_rel: str, dest_root: Path) -> Path:
    src = src_root / package_rel
    dest = dest_root / package_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)
    for license_file in src_root.glob("LICENSE*"):
        shutil.copy2(license_file, dest_root / license_file.name)
    return dest


def write_visible(root: Path, import_line: str, body: str) -> None:
    path = root / VISIBLE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    indented = textwrap.indent(body, "    ")
    pytest_import = "import pytest\n" if "pytest" in body else ""
    path.write_text(
        f"{pytest_import}{import_line}\n\n"
        "def test_import():\n"
        "    pass\n\n\n"
        "def test_contract():\n"
        f"{indented}\n"
    )


def write_holdout(root: Path, import_line: str, body: str) -> None:
    path = root / HOLDOUT_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    indented = textwrap.indent(body, "    ")
    pytest_import = "import pytest\n" if "pytest" in body else ""
    path.write_text(
        f"{pytest_import}{import_line}\n\n"
        "def test_holdout():\n"
        f"{indented}\n"
    )


def apply_replacement(source_file: Path, old: str, new: str) -> None:
    text = source_file.read_text()
    count = text.count(old)
    if count != 1:
        raise ValueError(f"expected exactly one match, found {count}")
    source_file.write_text(text.replace(old, new, 1))


async def process_case(
    case: dict,
    workspace: Path,
    cache: dict[str, Path],
    sem: asyncio.Semaphore,
) -> tuple[dict | None, dict | None]:
    async with sem:
        case_id = case["id"]
        project = case["project"]
        if project not in REPOS:
            return None, {"id": case_id, "reason": f"unknown project: {project}"}
        if project not in cache:
            return None, {"id": case_id, "reason": f"repo unavailable: {project}"}

        root = workspace / case_id
        root.mkdir(parents=True)

        package_rel = REPOS[project]["package"]
        copy_package(cache[project], package_rel, root)
        pythonpath = "." if project == "boltons" else "src"

        source_file = root / case["source"]
        if not source_file.exists():
            return None, {
                "id": case_id,
                "reason": f"missing source: {case['source']}",
            }

        write_visible(root, case["import"], case["visible"])

        private = workspace / "private" / case_id
        private.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(root, private)
        write_holdout(private, case["import"], case["hidden"])

        reference_rc, reference_out = await run_pytest(
            private, pythonpath, None
        )
        if reference_rc != 0 or "3 passed" not in reference_out:
            return None, {
                "id": case_id,
                "reason": "reference suite did not pass",
                "detail": reference_out,
            }

        try:
            apply_replacement(source_file, case["old"], case["new"])
        except ValueError as exc:
            return None, {"id": case_id, "reason": str(exc)}

        target_rc, target_out = await run_pytest(
            root, pythonpath, VISIBLE_NODE
        )
        if target_rc != 1 or f"FAILED {VISIBLE_NODE}" not in target_out:
            return None, {
                "id": case_id,
                "reason": "mutant target did not fail",
                "detail": target_out,
            }

        with tempfile.TemporaryDirectory() as tmp:
            mutant_private = Path(tmp) / "mutant_private"
            shutil.copytree(root, mutant_private)
            write_holdout(mutant_private, case["import"], case["hidden"])

            hidden_rc, hidden_out = await run_pytest(
                mutant_private, pythonpath, HOLDOUT_NODE
            )
            if hidden_rc != 1 or f"FAILED {HOLDOUT_NODE}" not in hidden_out:
                return None, {
                    "id": case_id,
                    "reason": "mutant hidden did not fail",
                    "detail": hidden_out,
                }

        fixture = {
            "id": case_id,
            "project": project,
            "root": str(root.resolve()),
            "source": case["source"],
            "pythonpath": pythonpath,
            "node": VISIBLE_NODE,
            "holdout": str((private / HOLDOUT_REL).resolve()),
            "min_passed": 2,
        }
        return fixture, None


def load_cases(paths: list[Path] | None = None) -> list[dict]:
    if paths is None:
        paths = sorted(Path(__file__).parent.glob("*-cases.json"))
    cases: list[dict] = []
    seen: set[str] = set()
    for path in paths:
        data = json.loads(path.read_text())
        if not isinstance(data, list):
            raise TypeError(f"expected a list in {path}")
        for case in data:
            case_id = case["id"]
            if case_id in seen:
                raise ValueError(f"duplicate case id: {case_id}")
            seen.add(case_id)
            cases.append(case)
    return cases


async def run_all(
    cases: list[dict],
    workspace: Path,
    cache: dict[str, Path],
    limit: int,
) -> tuple[list[dict], list[dict]]:
    sem = asyncio.Semaphore(MAX_WORKERS)
    results = await asyncio.gather(
        *(process_case(case, workspace, cache, sem) for case in cases)
    )

    fixtures: list[dict] = []
    preflight: list[dict] = []
    for fixture, rejection in results:
        if fixture is not None:
            fixtures.append(fixture)
        if rejection is not None:
            preflight.append(rejection)

    fixtures.sort(key=lambda item: item["id"])
    preflight.sort(key=lambda item: item["id"])
    return fixtures[:limit], preflight


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repos", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--cases", action="append", type=Path, default=None)
    args = parser.parse_args(argv)

    workspace: Path = args.workspace
    if workspace.exists():
        parser.error(f"workspace already exists: {workspace}")
    workspace.mkdir(parents=True)

    cases = load_cases(args.cases)

    with tempfile.TemporaryDirectory() as tmp:
        cache = prepare_cache(args.repos, Path(tmp))
        fixtures, preflight = asyncio.run(
            run_all(cases, workspace, cache, args.limit)
        )

    (workspace / "fixtures.json").write_text(
        json.dumps(fixtures, indent=2) + "\n"
    )
    (workspace / "preflight.json").write_text(
        json.dumps(preflight, indent=2) + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
