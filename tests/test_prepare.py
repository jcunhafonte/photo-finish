import json
from pathlib import Path

import pytest

from eval import prepare


def _write(path: Path, data) -> Path:
    path.write_text(json.dumps(data))
    return path


def test_load_cases_explicit(tmp_path):
    first = _write(tmp_path / "a.json", [{"id": "a"}])
    second = _write(tmp_path / "b.json", [{"id": "b"}])
    cases = prepare.load_cases([first, second])
    assert [case["id"] for case in cases] == ["a", "b"]


def test_load_cases_requires_list(tmp_path):
    path = _write(tmp_path / "bad.json", {"id": "a"})
    with pytest.raises(TypeError):
        prepare.load_cases([path])


def test_load_cases_rejects_duplicate_ids(tmp_path):
    first = _write(tmp_path / "a.json", [{"id": "dup"}])
    second = _write(tmp_path / "b.json", [{"id": "dup"}])
    with pytest.raises(ValueError):
        prepare.load_cases([first, second])
