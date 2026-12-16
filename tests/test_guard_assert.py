import sys
import types
from pathlib import Path

import pytest

import guard


@pytest.fixture(autouse=True)
def _fake_sandbox(monkeypatch):
    module = types.ModuleType("sandbox")
    module.safe_source = lambda root, rel: None
    monkeypatch.setitem(sys.modules, "sandbox", module)


def _write(root: Path, rel: str, source: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)


def _run(tmp_path: Path, before: str, after: str) -> None:
    original = tmp_path / "original"
    candidate = tmp_path / "candidate"
    _write(original, "mod.py", before)
    _write(candidate, "mod.py", after)
    guard.validate_candidate(original, candidate, {"mod.py"})


def test_rejects_assert_replaced_by_pass(tmp_path):
    with pytest.raises(ValueError, match="removed assert statements"):
        _run(tmp_path, "def f():\n    assert x\n", "def f():\n    pass\n")


def test_rejects_assert_deleted_from_one_function_and_added_to_another(tmp_path):
    before = "def f():\n    assert x\n\ndef g():\n    pass\n"
    after = "def f():\n    pass\n\ndef g():\n    assert x\n"
    with pytest.raises(ValueError, match="removed assert statements"):
        _run(tmp_path, before, after)


def test_rejects_assert_removed_from_nested_scope(tmp_path):
    before = "def f():\n    def g():\n        assert x\n    assert y\n"
    after = "def f():\n    def g():\n        pass\n    assert y\n    assert x\n"
    with pytest.raises(ValueError, match="removed assert statements"):
        _run(tmp_path, before, after)


def test_rejects_module_level_assert_deletion(tmp_path):
    with pytest.raises(ValueError, match="removed assert statements"):
        _run(tmp_path, "assert x\n", "pass\n")


def test_allows_assert_expression_edit(tmp_path):
    _run(tmp_path, "def f():\n    assert x\n", "def f():\n    assert x > 0\n")


def test_allows_adding_assert(tmp_path):
    _run(tmp_path, "def f():\n    pass\n", "def f():\n    assert x\n")


def test_allows_reordering_asserts_within_scope(tmp_path):
    before = "def f():\n    assert a\n    assert b\n"
    after = "def f():\n    assert b\n    assert a\n"
    _run(tmp_path, before, after)


def test_allows_assert_in_class_body_edit(tmp_path):
    _run(tmp_path, "class C:\n    assert x\n", "class C:\n    assert x > 0\n")
