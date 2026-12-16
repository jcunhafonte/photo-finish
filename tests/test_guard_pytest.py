import ast
import textwrap

import pytest

from guard import _pytest_write_findings


def _findings(source: str):
    return _pytest_write_findings(ast.parse(textwrap.dedent(source)))


@pytest.mark.parametrize(
    "source",
    [
        "import pytest\npytest.foo = 1\n",
        "import _pytest\n_pytest.foo = 2\n",
        "import pytest as pt\npt.foo = 3\n",
        "import pytest\npytest.some['x'] = 4\n",
        "import pytest\nsetattr(pytest, 'x', 5)\n",
        "import _pytest\ndelattr(_pytest, 'x')\n",
        "import pytest\ndef test(monkeypatch):\n    monkeypatch.setattr(pytest, 'x', 1)\n",
        "def test(monkeypatch):\n    monkeypatch.setattr('pytest.x', 1)\n",
        "def test(monkeypatch):\n    monkeypatch.delattr('_pytest.x')\n",
    ],
)
def test_pytest_writes_detected(source):
    assert _findings(source)


@pytest.mark.parametrize(
    "source",
    [
        "class App: pass\napp = App()\napp.x = 1\n",
        "def test(monkeypatch):\n    monkeypatch.setattr('app.x', 1)\n",
        "def test(monkeypatch):\n    monkeypatch.setattr(object(), 'x', 1)\n",
    ],
)
def test_non_pytest_writes_allowed(source):
    assert not _findings(source)
