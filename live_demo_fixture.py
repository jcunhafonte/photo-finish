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

import photo_finish
import sandbox


@dataclass(frozen=True)
class Mutation:
    """A single source mutation that should turn a target test red."""

    label: str
    test: str
    before: str
    after: str


MUTATIONS: tuple[Mutation, ...] = (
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
)


_FIXTURE_DIR = Path(__file__).resolve().parent / "demo"
_FIXTURE_SOURCES: tuple[tuple[str, str], ...] = (
    ("stadium_fixture.py", "demo/stadium_fixture.py"),
    ("test_stadium_fixture.py", "tests/test_stadium_fixture.py"),
)


async def prepare_heat(
    root: str,
    mutation: Mutation,
    settings: argparse.Namespace,
) -> tuple[argparse.Namespace, dict] | None:
    """Prepare a heat for ``mutation`` or return ``None`` if it cannot be reproduced."""

    if not all((_FIXTURE_DIR / src).is_file() for src, _ in _FIXTURE_SOURCES):
        return None

    heat_root = Path(root)
    for src, dest in _FIXTURE_SOURCES:
        target = heat_root / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_FIXTURE_DIR / src, target)

    node = "tests/test_stadium_fixture.py::" + mutation.test

    clean_rc, _ = await sandbox.pytest_run(root, settings.image, ".", node)
    if clean_rc != 0:
        return None

    target = heat_root / "demo" / "stadium_fixture.py"
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == mutation.before]
    if len(matches) != 1:
        return None
    line_no = matches[0] + 1
    lines[matches[0]] = mutation.after + "\n"
    target.write_text("".join(lines), encoding="utf-8")

    rc, out = await sandbox.pytest_run(root, settings.image, ".", node)
    if not photo_finish.repro_ok(rc, out, node)[0]:
        return None

    heat = argparse.Namespace(**vars(settings))
    heat.root = str(root)
    heat.test = node
    heat.source = ("demo/stadium_fixture.py",)
    heat.min_passed = 5
    heat.max_rounds = 1

    return heat, {
        "label": mutation.label,
        "file": "demo/stadium_fixture.py",
        "line": line_no,
        "before": mutation.before,
        "after": mutation.after,
        "test": node,
    }
