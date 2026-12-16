import asyncio
from types import SimpleNamespace

import pytest

import watch_apply

LT, EQ, GT = chr(60) * 7, chr(61) * 7, chr(62) * 7
PATCH = f"FILE: src.py\n{LT} SEARCH\nx = 1\n{EQ}\nx = 2\n{GT} REPLACE\n"


@pytest.mark.parametrize(
    "answer,current,expected",
    [
        ("y", True, "x = 2\n"),
        ("n", True, "x = 1\n"),
        ("", True, "x = 1\n"),
        ("y", False, "x = 1\n"),
    ],
    ids=["approve", "decline", "default", "stale"],
)
def test_apply(monkeypatch, tmp_path, answer, current, expected):
    live = tmp_path / "live"
    snapshot = tmp_path / "snapshot"
    live.mkdir()
    snapshot.mkdir()
    (live / "src.py").write_text("x = 1\n")
    (snapshot / "src.py").write_text("x = 1\n")
    tty = SimpleNamespace(isatty=lambda: True)
    monkeypatch.setattr(watch_apply, "sys", SimpleNamespace(stdin=tty, stdout=tty))

    async def prompt(_):
        return answer

    monkeypatch.setattr(watch_apply, "_prompt", prompt)
    asyncio.run(
        watch_apply.offer_apply(live, snapshot, PATCH, ["src.py"], lambda: current)
    )
    assert (live / "src.py").read_text() == expected
