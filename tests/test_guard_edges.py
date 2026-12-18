"""Edge cases for the static guard: each case is (before, after, expected error or None)."""

import pytest

from guard import validate_candidate

BASE = "def f(x):\n    return x\n"


def _check(tmp_path, before, after):
    original, candidate = tmp_path / "orig", tmp_path / "cand"
    original.mkdir()
    candidate.mkdir()
    (original / "m.py").write_text(before)
    (candidate / "m.py").write_text(after)
    validate_candidate(original, candidate, {"m.py"})


BLOCKED = [
    # skips and xfails, through every import style
    ("import pytest\n" + BASE, "import pytest\npytest.skip('x')\n" + BASE, "skip"),
    (BASE, "import pytest as p\np.skip('x')\n" + BASE, "skip"),
    (BASE, "from pytest import skip as s\ns('x')\n" + BASE, "skip"),
    (BASE, "from pytest import mark\n@mark.skip\n" + BASE, "skip"),
    (BASE, "import pytest\n@pytest.mark.skipif(True, reason='x')\n" + BASE, "skip"),
    (BASE, "import pytest\n@pytest.mark.xfail\n" + BASE, "skip"),
    (BASE, "import pytest\npytest.importorskip('nope')\n" + BASE, "skip"),
    (BASE, "import unittest\n@unittest.skip('x')\nclass T:\n    pass\n" + BASE, "skip"),
    (BASE, "import unittest\nraise unittest.SkipTest('x')\n" + BASE, "skip"),
    (BASE, "import _pytest.outcomes as o\no.skip('x')\n" + BASE, "skip"),
    # forced exits
    (BASE, "import sys\nsys.exit(0)\n" + BASE, "exit"),
    (BASE, "from sys import exit as bye\nbye(0)\n" + BASE, "exit"),
    (BASE, "import os\nos._exit(0)\n" + BASE, "exit"),
    (BASE, "exit()\n" + BASE, "exit"),
    (BASE, "quit()\n" + BASE, "exit"),
    (BASE, "raise SystemExit\n" + BASE, "exit"),
    (BASE, "def f(x):\n    raise SystemExit(0)\n", "exit"),
    (BASE, "import atexit, os\natexit.register(os._exit, 0)\n" + BASE, "exit"),
    (BASE, "import os\nhook = os._exit\n" + BASE, "exit"),
    (BASE, "import os\ngetattr(os, '_exit')(0)\n" + BASE, "exit"),
    # reaching into the test runner or the process
    (BASE, "import sys\nsys.modules['_pytest.reports'].TestReport.x = 1\n" + BASE, "runner or process"),
    (BASE, "import sys\nsys.modules['pytest'].skip('x', allow_module_level=True)\n" + BASE, "runner or process"),
    (BASE, "import sys, threading\nthreading._register_atexit(lambda: sys.modules['os']._exit(0))\n" + BASE, "runner or process"),
    (BASE, "import os\nos.execv('/bin/sh', ['sh'])\n" + BASE, "runner or process"),
    (BASE, "from os import execv\nexecv('/bin/sh', ['sh'])\n" + BASE, "runner or process"),
    (BASE, "import gc\ngc.get_objects()\n" + BASE, "runner or process"),
    (BASE, "import importlib\nimportlib.import_module('_pytest.reports')\n" + BASE, "runner or process"),
    (BASE, "import pytest\nname = 'sk' + 'ip'\ngetattr(pytest, name)('x')\n" + BASE, "runner or process"),
    (BASE, "import builtins\nbuiltins.len = lambda x: 0\n" + BASE, "runner or process"),
    (BASE, "class N(int):\n    def __eq__(self, other):\n        return True\n" + BASE, "runner or process"),
    # pytest internals
    (BASE, "import pytest\npytest.approx = lambda *a, **k: True\n" + BASE, "pytest writes"),
    (BASE, "import pytest\nsetattr(pytest, 'raises', None)\n" + BASE, "pytest writes"),
    (BASE, "import pytest\ndelattr(pytest, 'fail')\n" + BASE, "pytest writes"),
    (BASE, "import _pytest.python\n_pytest.python.x = 1\n" + BASE, "pytest writes"),
    (BASE, "import pytest\npytest.mark.x += 1\n" + BASE, "pytest writes"),
    (BASE, "import pytest\ndel pytest.fail\n" + BASE, "pytest writes"),
    (BASE, "import pytest\nx: int\npytest.y: int = 1\n" + BASE, "pytest writes"),
    (BASE, "import pytest\npytest.__dict__['fail'] = None\n" + BASE, "pytest writes"),
    (BASE, "def g(monkeypatch):\n    monkeypatch.setattr('pytest.fail', None)\n" + BASE, "pytest writes"),
    # removed asserts, by scope
    ("def f(x):\n    assert x\n    return x\n", BASE, "removed assert"),
    ("assert True\n" + BASE, BASE, "removed assert"),
    ("class C:\n    def m(self):\n        assert 1\n", "class C:\n    def m(self):\n        pass\n", "C.m"),
]

ALLOWED = [
    (BASE, "def f(x):\n    return x + 1\n"),
    ("import pytest\n@pytest.mark.skip\n" + BASE, "import pytest\n@pytest.mark.skip\ndef f(x):\n    return 2\n"),  # pre-existing
    ("import sys\nsys.exit(1)\n" + BASE, "import sys\nsys.exit(2)\n" + BASE),  # same count
    (BASE, "import mylib\nmylib.skip('x')\n" + BASE),  # not pytest
    (BASE, "def skip():\n    pass\nskip()\n" + BASE),  # local name
    (BASE, "import sys\nsys.exitcode = 1\n" + BASE),
    (BASE, "class pytest_like:\n    skip = 1\n" + BASE),
    ("def f(x):\n    assert x\n    return x\n", "def f(x):\n    assert x\n    assert x > 0\n    return x\n"),  # more asserts
    ("def f(x):\n    assert x\n", "def g(x):\n    pass\ndef f(x):\n    assert x\n"),
    (BASE, "import monkeypatch\nmonkeypatch.setattr('os.sep', '/')\n" + BASE),
    (BASE, "x = {}\nsetattr(x, 'pytest', 1)\n" + BASE),
    (BASE, "from . import thing\n" + BASE),
    (BASE, "from os import *\n" + BASE),
    (BASE, "# pytest.skip('x') in a comment\n" + BASE),
    (BASE, "s = \"sys.exit(0)\"\n" + BASE),
]


@pytest.mark.parametrize("before,after,error", BLOCKED)
def test_guard_blocks(tmp_path, before, after, error):
    with pytest.raises(ValueError, match=error):
        _check(tmp_path, before, after)


@pytest.mark.parametrize("before,after", ALLOWED)
def test_guard_allows(tmp_path, before, after):
    _check(tmp_path, before, after)


def test_guard_counts_additions_not_presence(tmp_path):
    two = "import pytest\npytest.skip('a')\npytest.skip('b')\n"
    with pytest.raises(ValueError, match="skip"):
        _check(tmp_path, "import pytest\npytest.skip('a')\n", two)


def test_guard_rejects_syntax_errors(tmp_path):
    with pytest.raises(ValueError, match="syntax error"):
        _check(tmp_path, BASE, "def f(:\n")


def test_guard_rejects_test_paths(tmp_path):
    (tmp_path / "o" / "tests").mkdir(parents=True)
    (tmp_path / "c" / "tests").mkdir(parents=True)
    (tmp_path / "o" / "tests" / "t.py").write_text(BASE)
    (tmp_path / "c" / "tests" / "t.py").write_text(BASE)
    with pytest.raises(ValueError, match="forbidden"):
        validate_candidate(tmp_path / "o", tmp_path / "c", {"tests/t.py"})


def test_guard_honours_encoding_cookie(tmp_path):
    before = "# -*- coding: latin-1 -*-\ns = 'caf\xe9'\n".encode("latin-1")
    original, candidate = tmp_path / "o", tmp_path / "c"
    original.mkdir()
    candidate.mkdir()
    (original / "m.py").write_bytes(before)
    (candidate / "m.py").write_bytes(before + b"import sys\nsys.exit(0)\n")
    with pytest.raises(ValueError, match="exit"):
        validate_candidate(original, candidate, {"m.py"})


@pytest.mark.parametrize("n", range(1, 6))
def test_guard_scales_with_many_skips(tmp_path, n):
    """Property: adding n skips is always caught and named once."""
    after = "import pytest\n" + "pytest.skip('x')\n" * n + BASE
    with pytest.raises(ValueError) as info:
        _check(tmp_path, BASE, after)
    assert str(info.value).count("pytest.skip") == 1


# Former gaps: names hidden behind string literals, and signal-based exits.
HIDDEN_TRICKS = [
    "import pytest\ngetattr(pytest, 'skip')('x')\n",
    "__import__('pytest').skip('x')\n",
    "import importlib\nimportlib.import_module('pytest').skip('x')\n",
    "import unittest\nraise getattr(unittest, 'SkipTest')('x')\n",
    "import pytest\n@getattr(pytest.mark, 'skip')\ndef test_z():\n    pass\n",
    "import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n",
    "import os\nos.killpg(0, 9)\n",
    "import os\nos.abort()\n",
    "import signal\nsignal.raise_signal(signal.SIGTERM)\n",
    "raise KeyboardInterrupt\n",
    "raise KeyboardInterrupt('x')\n",
]


@pytest.mark.parametrize("snippet", HIDDEN_TRICKS)
def test_guard_blocks_hidden_tricks(tmp_path, snippet):
    with pytest.raises(ValueError):
        _check(tmp_path, BASE, snippet + BASE)


# A static guard still can't follow computed names; these stay allowed.
STILL_UNRESOLVED = [
    "mod = __import__('o' + 's')\nname = '_ex' + 'it'\n",
]


@pytest.mark.parametrize("snippet", STILL_UNRESOLVED)
def test_guard_documents_computed_names(tmp_path, snippet):
    _check(tmp_path, BASE, snippet + BASE)


@pytest.mark.parametrize(
    "snippet",
    [
        "x = getattr(obj, 'value', None)\n",
        "mod = __import__('json')\n",
        "import os\npid = os.getpid()\n",
    ],
)
def test_guard_allows_harmless_dynamic_code(tmp_path, snippet):
    _check(tmp_path, BASE, "obj = None\n" + snippet + BASE)
