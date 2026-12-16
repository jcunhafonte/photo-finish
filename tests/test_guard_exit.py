import sys
import types

import pytest

import guard


@pytest.fixture(autouse=True)
def _fake_sandbox(monkeypatch):
    module = types.ModuleType("sandbox")
    module.safe_source = lambda root, rel: None
    monkeypatch.setitem(sys.modules, "sandbox", module)


@pytest.mark.parametrize(
    "source",
    [
        "import sys\nsys.exit(1)\n",
        "import sys as s\ns.exit(1)\n",
        "from sys import exit as e\ne(1)\n",
        "import os\nos._exit(1)\n",
        "exit(1)\n",
        "quit(1)\n",
        "raise SystemExit\n",
        "raise SystemExit(1)\n",
    ],
)
def test_rejects_added_exit(tmp_path, source):
    original = tmp_path / "original"
    candidate = tmp_path / "candidate"
    original.mkdir()
    candidate.mkdir()
    (original / "mod.py").write_text("x = 1\n")
    (candidate / "mod.py").write_text(source)
    with pytest.raises(ValueError, match="new exit calls"):
        guard.validate_candidate(original, candidate, {"mod.py"})


def test_accepts_baseline(tmp_path):
    original = tmp_path / "original"
    candidate = tmp_path / "candidate"
    original.mkdir()
    candidate.mkdir()
    (original / "mod.py").write_text("import sys\nsys.exit(1)\n")
    (candidate / "mod.py").write_text("import sys\nsys.exit(1)\n")
    guard.validate_candidate(original, candidate, {"mod.py"})
