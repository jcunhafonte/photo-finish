import asyncio
import os
from types import SimpleNamespace

import pytest

import watch_apply

LT, EQ, GT = chr(60) * 7, chr(61) * 7, chr(62) * 7


def _patch(path="src.py", search="x = 1", replace="x = 2"):
    return f"FILE: {path}\n{LT} SEARCH\n{search}\n{EQ}\n{replace}\n{GT} REPLACE\n"


def _trees(tmp_path, live_text="x = 1\n", snap_text="x = 1\n", mode=0o640):
    live, snap = tmp_path / "live", tmp_path / "snap"
    live.mkdir()
    snap.mkdir()
    (live / "src.py").write_text(live_text)
    (snap / "src.py").write_text(snap_text)
    (live / "other.py").write_text("y = 1\n")
    (snap / "other.py").write_text("y = 1\n")
    os.chmod(live / "src.py", mode)
    return live, snap


def _tty(monkeypatch, stdin=True, stdout=True):
    monkeypatch.setattr(
        watch_apply,
        "sys",
        SimpleNamespace(stdin=SimpleNamespace(isatty=lambda: stdin), stdout=SimpleNamespace(isatty=lambda: stdout)),
    )


def _answer(monkeypatch, answer, during=None):
    async def prompt(_text):
        if during:
            during()
        return answer

    monkeypatch.setattr(watch_apply, "_prompt", prompt)


def _offer(live, snap, patch, current=True, sources=("src.py", "other.py")):
    return asyncio.run(watch_apply.offer_apply(live, snap, patch, list(sources), lambda: current))


@pytest.mark.parametrize("stdin,stdout", [(False, True), (True, False), (False, False)])
def test_non_tty_never_writes(tmp_path, monkeypatch, stdin, stdout):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch, stdin, stdout)
    _answer(monkeypatch, "y")
    assert _offer(live, snap, _patch()) is None
    assert (live / "src.py").read_text() == "x = 1\n"


@pytest.mark.parametrize("answer", ["y", "Y", "yes", " YES \n"])
def test_yes_variants_apply_and_keep_mode(tmp_path, monkeypatch, answer):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch)
    _answer(monkeypatch, answer)
    assert _offer(live, snap, _patch()) == "applied changes to src.py"
    assert (live / "src.py").read_text() == "x = 2\n"
    assert (live / "src.py").stat().st_mode & 0o777 == 0o640
    assert not [p for p in live.iterdir() if p.name.startswith(".watch_apply-")]


@pytest.mark.parametrize("answer", ["n", "", "yep", "no"])
def test_other_answers_decline(tmp_path, monkeypatch, answer):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch)
    _answer(monkeypatch, answer)
    assert _offer(live, snap, _patch()) == "changes not applied"
    assert (live / "src.py").read_text() == "x = 1\n"


def test_multi_file_patch_refused(tmp_path, monkeypatch):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch)
    _answer(monkeypatch, "y")
    patch = _patch() + _patch("other.py", "y = 1", "y = 2")
    assert "exactly one file" in _offer(live, snap, patch)
    assert (live / "src.py").read_text() == "x = 1\n"


def test_live_file_changed_before_prompt(tmp_path, monkeypatch):
    live, snap = _trees(tmp_path, live_text="x = 1  # edited\n")
    _tty(monkeypatch)
    _answer(monkeypatch, "y")
    assert _offer(live, snap, _patch()) == "file changed since snapshot; nothing applied"


def test_live_file_changed_during_prompt(tmp_path, monkeypatch):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch)
    _answer(monkeypatch, "y", during=lambda: (live / "src.py").write_text("x = 5\n"))
    assert _offer(live, snap, _patch()) == "file changed during prompt; nothing applied"
    assert (live / "src.py").read_text() == "x = 5\n"


def test_same_content_but_touched_during_prompt(tmp_path, monkeypatch):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch)

    def touch():
        st = (live / "src.py").stat()
        os.utime(live / "src.py", ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))

    _answer(monkeypatch, "y", during=touch)
    assert _offer(live, snap, _patch()) == "file changed during prompt; nothing applied"


def test_snapshot_not_current(tmp_path, monkeypatch):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch)
    _answer(monkeypatch, "y")
    assert _offer(live, snap, _patch(), current=False) == "snapshot is no longer current; nothing applied"


@pytest.mark.parametrize(
    "patch",
    [
        "garbage",
        _patch(search="not here"),
        _patch(path="tests/test_x.py"),
        _patch(path="missing.py"),
    ],
)
def test_bad_patches_apply_nothing(tmp_path, monkeypatch, patch):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch)
    _answer(monkeypatch, "y")
    assert _offer(live, snap, patch, sources=("src.py", "other.py", "missing.py")) == "could not apply changes; nothing applied"
    assert (live / "src.py").read_text() == "x = 1\n"


def test_write_failure_cleans_temp_file(tmp_path, monkeypatch):
    live, snap = _trees(tmp_path)
    _tty(monkeypatch)
    _answer(monkeypatch, "y")

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(watch_apply.os, "replace", broken_replace)
    assert _offer(live, snap, _patch()) == "could not apply changes; nothing applied"
    assert sorted(p.name for p in live.iterdir()) == ["other.py", "src.py"]
    assert (live / "src.py").read_text() == "x = 1\n"


def test_prompt_reads_a_line_from_stdin(monkeypatch):
    r, w = os.pipe()
    os.write(w, b"yes\n")
    reader = os.fdopen(r)
    written = []
    fake_sys = SimpleNamespace(
        stdin=reader,
        stdout=SimpleNamespace(write=written.append, flush=lambda: None),
    )
    monkeypatch.setattr(watch_apply, "sys", fake_sys)
    try:
        assert asyncio.run(watch_apply._prompt("Apply? ")) == "yes\n"
    finally:
        reader.close()
        os.close(w)
    assert written == ["Apply? "]


def test_prompt_propagates_read_errors(monkeypatch):
    r, w = os.pipe()
    os.write(w, b"x")

    class Broken:
        def fileno(self):
            return r

        def readline(self):
            raise OSError("tty gone")

    monkeypatch.setattr(
        watch_apply,
        "sys",
        SimpleNamespace(stdin=Broken(), stdout=SimpleNamespace(write=lambda s: None, flush=lambda: None)),
    )
    try:
        with pytest.raises(OSError, match="tty gone"):
            asyncio.run(watch_apply._prompt("?"))
    finally:
        os.close(r)
        os.close(w)
