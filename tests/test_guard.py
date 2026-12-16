import pytest

from guard import validate_candidate


def test_validate_candidate_rejects_conftest(tmp_path):
    (tmp_path / "conftest.py").write_text("")

    with pytest.raises(ValueError, match="forbidden path"):
        validate_candidate(tmp_path, tmp_path, {"conftest.py"})
