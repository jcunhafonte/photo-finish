"""Live demo fixture: prepare a heat by mutating a temporary copy of the stadium fixture.

The fixture sources are the repository's own ``demo/stadium_fixture.py`` and
``demo/test_stadium_fixture.py`` (resolved relative to this file).  They are
copied verbatim into a throw-away heat directory; the mutation is applied only
to that temporary copy.  Raw pytest output and temporary paths are never
exposed to callers.
"""

from __future__ import annotations

import argparse
import shutil
from dataclasses import dataclass
from pathlib import Path

import anyio

import photo_finish
import sandbox


@dataclass(frozen=True)
class Mutation:
    """A single source mutation that should turn a target test red."""

    label: str
    test: str
    before: str
    after: str
    fixture: str = "toy"
    source: str | None = None
    min_passed: int | None = None


_ALL_MUTATIONS: tuple[Mutation, ...] = (
    Mutation(
        label="points_for_place",
        test="test_points_for_place",
        before="    return max(0, 11 - place)",
        after="    return max(0, 10 - place)",
    ),
    Mutation(
        label="is_podium",
        test="test_is_podium",
        before="    return place <= 3",
        after="    return place < 3",
    ),
    Mutation(
        label="lap_count",
        test="test_lap_count",
        before="    return int(total_km // lap_km)",
        after="    return round(total_km / lap_km)",
    ),
    Mutation(
        label="is_disqualified",
        test="test_is_disqualified",
        before="def is_disqualified(penalties, limit=3):",
        after="def is_disqualified(penalties, limit=4):",
    ),
    Mutation(
        label="average_lap_time",
        test="test_average_lap_time",
        before="    if laps == 0:",
        after="    if laps < 0:",
    ),
    Mutation(
        label="iset_scalar_index_multiple_dead_intervals_add",
        test="test_iset_scalar_index_multiple_dead_intervals",
        before="            real_index += d_stop - d_start",
        after="            real_index += d_stop - d_start + 1",
        fixture="boltons",
        source="boltons/setutils.py",
        min_passed=441,
    ),
    Mutation(
        label="iset_scalar_index_multiple_dead_intervals_sub",
        test="test_iset_scalar_index_multiple_dead_intervals",
        before="            real_index += d_stop - d_start",
        after="            real_index -= d_stop - d_start",
        fixture="boltons",
        source="boltons/setutils.py",
        min_passed=441,
    ),
    Mutation(
        label="iset_scalar_index_multiple_dead_intervals_offset",
        test="test_iset_scalar_index_multiple_dead_intervals",
        before="        real_index = index",
        after="        real_index = index + 1",
        fixture="boltons",
        source="boltons/setutils.py",
        min_passed=441,
    ),
)

BOLTONS_MUTATIONS: tuple[Mutation, ...] = tuple(
    m for m in _ALL_MUTATIONS if m.fixture == "boltons"
)
MUTATIONS: tuple[Mutation, ...] = tuple(
    m for m in _ALL_MUTATIONS if m.fixture != "boltons"
)


_FIXTURE_DIR = Path(__file__).resolve().parent / "demo"
_FIXTURE_SOURCES: tuple[tuple[str, str], ...] = (
    ("stadium_fixture.py", "demo/stadium_fixture.py"),
    ("test_stadium_fixture.py", "tests/test_stadium_fixture.py"),
)

_TOY_SOURCE = "demo/stadium_fixture.py"
_TOY_TEST = "tests/test_stadium_fixture.py"
_BOLTONS_TEST = "tests/test_setutils.py"

_MAX_ASSERTION = 160
_CONTROL = dict.fromkeys([*range(32), 127])


async def prepare_heat(
    root: str,
    mutation: Mutation,
    settings: argparse.Namespace,
) -> tuple[argparse.Namespace, dict] | None:
    """Prepare a heat for ``mutation`` or return ``None`` if it cannot be reproduced."""

    if mutation.fixture == "boltons":
        return await _prepare_boltons_heat(root, mutation, settings)
    return await _prepare_toy_heat(root, mutation, settings)


def _apply_mutation(target: Path, mutation: Mutation) -> int | None:
    """Apply ``mutation`` to ``target`` in place, returning the 1-based line number."""

    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == mutation.before]
    if len(matches) != 1:
        return None
    line_no = matches[0] + 1
    lines[matches[0]] = mutation.after + "\n"
    target.write_text("".join(lines), encoding="utf-8")
    # same-size edit in the same second would reuse the clean run's bytecode
    for pyc in (target.parent / "__pycache__").glob(f"{target.stem}.*.pyc"):
        pyc.unlink()
    return line_no


def _sanitize_detail(detail: str, known_paths: tuple[str, ...]) -> str | None:
    """Return ``detail`` with control chars stripped, or ``None`` if it leaks a path."""

    detail = detail.translate(_CONTROL)
    for token in detail.split():
        candidate = token.strip("'\"(),:[]")
        if "/" not in candidate:
            continue
        if candidate.startswith(("http://", "https://")):
            continue
        if any(
            candidate == path or candidate.startswith((path + "::", path + "/"))
            for path in known_paths
        ):
            continue
        return None
    return detail[:_MAX_ASSERTION]


def _short_failure(output: str, known_paths: tuple[str, ...]) -> str:
    """Return a short, sanitized failure detail from pytest output."""

    for raw in output.splitlines():
        line = raw.strip()
        if line.startswith("E "):
            detail = line[2:].strip()
        elif line.startswith("FAILED ") and " - " in line:
            node, detail = line[len("FAILED "):].split(" - ", 1)
            if not any(node.strip().startswith(path) for path in known_paths):
                continue
            detail = detail.strip()
        else:
            continue
        if not detail:
            continue
        sanitized = _sanitize_detail(detail, known_paths)
        if sanitized is None:
            continue
        return sanitized
    return ""


async def _prepare_toy_heat(
    root: str,
    mutation: Mutation,
    settings: argparse.Namespace,
) -> tuple[argparse.Namespace, dict] | None:
    if not all((_FIXTURE_DIR / src).is_file() for src, _ in _FIXTURE_SOURCES):
        return None

    heat_root = Path(root)
    for src, dest in _FIXTURE_SOURCES:
        target = heat_root / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_FIXTURE_DIR / src, target)

    node = _TOY_TEST + "::" + mutation.test

    clean_rc, _ = await sandbox.pytest_run(heat_root, settings.image, ".", node)
    if clean_rc != 0:
        return None

    line_no = _apply_mutation(heat_root / _TOY_SOURCE, mutation)
    if line_no is None:
        return None

    rc, out = await sandbox.pytest_run(heat_root, settings.image, ".", node)
    if not photo_finish.repro_ok(rc, out, node)[0]:
        return None

    heat = argparse.Namespace(**vars(settings))
    heat.root = str(root)
    heat.test = node
    heat.source = (_TOY_SOURCE,)
    heat.min_passed = 5
    heat.max_rounds = 1

    return heat, {
        "label": mutation.label,
        "file": _TOY_SOURCE,
        "line": line_no,
        "before": mutation.before,
        "after": mutation.after,
        "test": node,
        "assertion": _short_failure(out, (_TOY_SOURCE, _TOY_TEST)),
    }


async def _prepare_boltons_heat(
    root: str,
    mutation: Mutation,
    settings: argparse.Namespace,
) -> tuple[argparse.Namespace, dict] | None:
    source = getattr(settings, "boltons_fixture", None)
    if not source or mutation.source is None:
        return None
    source_path = Path(source)
    if not source_path.is_dir():
        return None

    heat_root = Path(root)
    await anyio.to_thread.run_sync(sandbox.solution_copy, source_path, heat_root)

    node = _BOLTONS_TEST + "::" + mutation.test

    clean_rc, _ = await sandbox.pytest_run(heat_root, settings.image, ".", node)
    if clean_rc != 0:
        return None

    line_no = _apply_mutation(heat_root / mutation.source, mutation)
    if line_no is None:
        return None

    rc, out = await sandbox.pytest_run(heat_root, settings.image, ".", node)
    if not photo_finish.repro_ok(rc, out, node)[0]:
        return None

    heat = argparse.Namespace(**vars(settings))
    heat.root = str(root)
    heat.test = node
    heat.source = (mutation.source,)
    heat.min_passed = mutation.min_passed or 441
    heat.max_rounds = max(1, int(getattr(settings, "max_rounds", 2)))

    return heat, {
        "label": mutation.label,
        "fixture": mutation.fixture,
        "file": mutation.source,
        "line": line_no,
        "before": mutation.before,
        "after": mutation.after,
        "test": node,
        "assertion": _short_failure(out, (mutation.source, _BOLTONS_TEST)),
    }
