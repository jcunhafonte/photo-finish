import textwrap
from pathlib import Path

import pytest

from guard import validate_candidate


def _write(root: Path, rel: str, content: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content), encoding="utf-8")


def test_rejects_new_pytest_mark_alias(tmp_path: Path) -> None:
    original = tmp_path / "original"
    candidate = tmp_path / "candidate"
    _write(original, "implementation.py", "def test_ok():\n    assert True\n")
    _write(
        candidate,
        "implementation.py",
        """
        import pytest as pt

        @pt.mark.skip(reason="later")
        def test_ok():
            assert True
        """,
    )

    with pytest.raises(ValueError, match="skip|xfail"):
        validate_candidate(original, candidate, {"implementation.py"})


def test_accepts_unchanged_mark(tmp_path: Path) -> None:
    original = tmp_path / "original"
    candidate = tmp_path / "candidate"
    content = """
    import pytest

    @pytest.mark.skip(reason="later")
    def test_ok():
        assert True
    """
    _write(original, "implementation.py", content)
    _write(candidate, "implementation.py", content)

    validate_candidate(original, candidate, {"implementation.py"})


def test_accepts_comment_mentioning_skip(tmp_path: Path) -> None:
    original = tmp_path / "original"
    candidate = tmp_path / "candidate"
    _write(original, "implementation.py", "def test_ok():\n    assert True\n")
    _write(
        candidate,
        "implementation.py",
        """
        # pytest.mark.skip is intentionally not used here
        def test_ok():
            assert True
        """,
    )

    validate_candidate(original, candidate, {"implementation.py"})
