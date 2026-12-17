import asyncio
import io
import os
import time
from types import SimpleNamespace

import pytest

import photo_finish
import sandbox
import watch

LT, EQ, GT = chr(60) * 7, chr(61) * 7, chr(62) * 7
PATCH = f"FILE: src.py\n{LT} SEARCH\nx = 1  # note\n{EQ}\nreturn 'a' + 2\n{GT} REPLACE\n"


class TTY(io.StringIO):
    def isatty(self):
        return True


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


# ---- text helpers --------------------------------------------------------


def test_visible_len_ignores_sgr():
    assert watch.visible_len("abc") == 3
    assert watch.visible_len("\x1b[31mab\x1b[0mc") == 3
    assert watch.visible_len("ab\x1b[31") == 2  # unterminated escape stops counting


def test_truncate_ansi_short_and_long():
    assert watch.truncate_ansi("abc", 5) == "abc"
    out = watch.truncate_ansi("\x1b[31mabcdef\x1b[0m", 4)
    assert out.startswith("\x1b[31mabc")
    assert out.endswith("…\x1b[0m")
    assert watch.visible_len(out) == 4
    # unterminated escape halts the copy
    assert watch.truncate_ansi("abcd\x1b[3", 3).startswith("ab")


def test_split_blocks_parses_files_and_ignores_fences():
    patch = "```\n" + PATCH + "\nFILE: other.py\n" + f"{LT} SEARCH\na\n{EQ}\nb\n{GT} REPLACE\n```"
    blocks = watch.split_blocks(patch)
    assert blocks == [
        {"file": "FILE: src.py", "search": ["x = 1  # note"], "replace": ["return 'a' + 2"]},
        {"file": "FILE: other.py", "search": ["a"], "replace": ["b"]},
    ]


def test_split_blocks_ignores_unterminated():
    assert watch.split_blocks(f"{LT} SEARCH\na\n{EQ}\nb\n") == []


def test_sanitize_escapes_controls_but_keeps_newlines():
    assert watch.sanitize("a\tb\nc") == "a\tb\nc"
    assert watch.sanitize("\x1b[31m") == "\\u001b[31m"
    assert watch.sanitize("x\u202ey") == "x\\u202ey"  # bidi override
    assert watch.sanitize(5) == "5"


@pytest.mark.parametrize(
    "argv,expected",
    [
        (["--source", "a.py", "--", "pytest", "tests/t.py::x"], (["--source", "a.py"], "tests/t.py::x")),
        (["--", "python", "-m", "pytest", "tests/t.py::x"], ([], "tests/t.py::x")),
    ],
)
def test_parse_argv_ok(argv, expected):
    assert watch.parse_argv(argv) == expected


@pytest.mark.parametrize(
    "argv",
    [
        ["pytest", "x"],
        ["--", "pytest"],
        ["--", "pytest", "-k", "x"],
        ["--", "pytest", "-x"],
        ["--", "python", "pytest", "x"],
    ],
)
def test_parse_argv_errors(argv):
    with pytest.raises(SystemExit):
        watch.parse_argv(argv)


# ---- scanning ------------------------------------------------------------


def test_scan_only_py_and_skips_dirs(tmp_path):
    (tmp_path / "a.py").write_text("x")
    (tmp_path / "notes.txt").write_text("x")
    for d in ("node_modules", "build", ".hidden", "pkg"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "m.py").write_text("x")
    real = tmp_path / "real"
    real.mkdir()
    (real / "r.py").write_text("x")
    (tmp_path / "linkdir").symlink_to(real)
    names = sorted(os.path.relpath(p, tmp_path) for p in watch.scan(str(tmp_path)))
    assert names == ["a.py", os.path.join("pkg", "m.py"), os.path.join("real", "r.py")]


def test_scan_bounded(tmp_path, monkeypatch):
    for i in range(5):
        (tmp_path / f"f{i}.py").write_text("x")
    monkeypatch.setattr(watch, "MAX_FILES", 3)
    assert len(watch.scan(str(tmp_path))) == 3


def test_scan_skips_fifo_and_vanished(tmp_path, monkeypatch):
    os.mkfifo(tmp_path / "pipe.py")
    (tmp_path / "ok.py").write_text("x")
    real_stat = os.stat

    def flaky(p, *a, **k):
        if str(p).endswith("ok.py"):
            raise FileNotFoundError(p)
        return real_stat(p, *a, **k)

    monkeypatch.setattr(watch.os, "stat", flaky)
    assert watch.scan(str(tmp_path)) == {}


def test_changed_detects_edit_add_and_delete():
    old = {"a": (1, 1), "b": (1, 1)}
    new = {"a": (2, 1), "c": (1, 1)}
    assert watch.changed(old, new) == {"a", "b", "c"}
    assert watch.changed(old, dict(old)) == set()


# ---- renderer ------------------------------------------------------------


def test_renderer_non_tty_is_quiet_except_prints(capsys):
    stream = io.StringIO()
    r = watch.Renderer(stream)
    r.header("tests/t.py::x")
    r.update({"type": "lane", "index": 0, "status": "running"})
    r.tick()
    r.slit_scan()
    r.finish()
    assert stream.getvalue() == ""
    r.ready(3, "n\x1b")
    r.fixed(1.234, 0.01, 5, "n")
    r.passed(0.5, 0.0, "n")
    r.red(2.0, 0.02, "n", "exhausted")
    r.render_patch(PATCH)
    r.render_patch("")
    out = capsys.readouterr().out
    assert "watch: ready (3 files) n\\u001b" in out
    assert "GREEN 1.234s USD 0.0100 n" in out
    assert "PASS 0.500s USD 0.0000 n (already green)" in out
    assert "RED 2.000s USD 0.0200 n [exhausted]" in out
    assert "<<<<<<< SEARCH" in out


def test_renderer_tty_draws_and_redraws_in_place():
    stream = TTY()
    clock = Clock()
    r = watch.Renderer(stream, lanes=2, clock=clock)
    r.reset()
    r.update({"type": "lane", "index": 0, "status": "running", "stage": "repair", "seconds": 1.5})
    first = stream.getvalue()
    assert "\x1b[2K" in first
    assert "repair" in first and "1.50s" in first
    r.update({"type": "other"})
    assert "\x1b[2A" in stream.getvalue()[len(first):]
    r.tick()
    assert r.frame == 1
    r.finish()
    before = stream.getvalue()
    r.tick()
    r.update({"type": "lane", "index": 1, "status": "green"})
    assert stream.getvalue() == before  # inactive after finish


def test_renderer_compact_line_and_cells():
    r = watch.Renderer(io.StringIO(), lanes=3)
    r.state = {0: {"status": "green"}, 2: {"status": "weird"}}
    assert r._line() == "0● 1· 2·"
    assert [r._cell(s) for s in (None, "green", "red", "cancelled", "target", "suite", "running", "x")] == [
        " ", "*", "x", ".", "-", "=", "#", " ",
    ]


def test_renderer_width_fallback(monkeypatch):
    def boom(*_):
        raise OSError

    monkeypatch.setattr(watch.shutil, "get_terminal_size", boom)
    assert watch.Renderer(io.StringIO())._width() == 80


def test_slit_scan_none_cases():
    clock = Clock()
    r = watch.Renderer(TTY(), lanes=2, clock=clock)
    assert r._slit_scan() is None
    r.reset()
    r.update({"type": "lane", "index": 0, "status": "red"})
    assert r._slit_scan() is None  # no green
    r.update({"type": "lane", "index": 0, "status": "green"})
    assert r._slit_scan() is None  # zero span


def test_slit_scan_tty_writes_rows_and_marks_winner():
    clock = Clock()
    stream = TTY()
    r = watch.Renderer(stream, lanes=2, clock=clock)
    r.reset()
    clock.t = 1.0
    r.update({"type": "lane", "index": 0, "status": "running"})
    r.update({"type": "lane", "index": 1, "status": "running"})
    clock.t = 2.0
    r.update({"type": "lane", "index": 1, "status": "green"})
    r.finish()
    mark = len(stream.getvalue())
    r.slit_scan()
    rows = stream.getvalue()[mark:].splitlines()
    assert len(rows) == 2
    assert rows[1].endswith("*\x1b[0m") or rows[1].endswith("*")
    assert rows[0].startswith(" ")  # lane 0 idle at t0


def test_tty_result_lines_and_patch_rendering():
    stream = TTY()
    r = watch.Renderer(stream)
    r.header("node")
    r.ready(4, "node")
    r.fixed(1.0, 0.5, None, "node")
    r.fixed(1.0, 0.5, 7, "node")
    r.passed(1.0, 0.5, "node")
    r.red(1.0, 0.5, "node", None)
    r.render_patch(PATCH)
    out = stream.getvalue()
    for text in ("Photo Finish", "Ready", "watching 4 files", "verified", "7 tests passed", "already green", "no fix", "File FILE: src.py", "--- old", "+++ new"):
        assert text in out
    assert "\x1b[35mreturn\x1b[0m" in out  # keyword highlighted
    assert "\x1b[36m2\x1b[0m" in out  # number highlighted


def test_highlight_plain_when_not_tty():
    r = watch.Renderer(io.StringIO())
    assert r._highlight("return 1") == "return 1"


# ---- run_once / _show_result --------------------------------------------


def _base(tmp_path, **kw):
    (tmp_path / "src.py").write_text("x = 1\n")
    values = {"root": str(tmp_path), "source": ["src.py"], "image": "img", "pythonpath": ".", "max_rounds": 1, "min_passed": 1}
    values.update(kw)
    return SimpleNamespace(**values)


def _fake_copy(root, scratch):
    scratch.mkdir(parents=True, exist_ok=True)


def _run_once(tmp_path, monkeypatch, result=None, repair=None):
    base = _base(tmp_path)
    monkeypatch.setattr(sandbox, "solution_copy", _fake_copy)

    async def default_repair(ns, emit):
        emit({"type": "lane", "index": 0, "status": "green"})
        return result

    monkeypatch.setattr(photo_finish, "run_repair", repair or default_repair)
    renderer = watch.Renderer(io.StringIO())
    asyncio.run(watch.run_once(base, "tests/t.py::x", time.monotonic(), renderer))
    return base


def test_run_once_namespace(tmp_path, monkeypatch):
    seen = {}

    async def repair(ns, emit):
        seen.update(vars(ns))
        return {"fixed": False, "failure": "", "failure_class": "exhausted"}

    _run_once(tmp_path, monkeypatch, repair=repair)
    assert seen["mode"] == "race"
    assert seen["edit_format"] == "blocks"
    assert seen["attempts"] == watch.LANES
    assert seen["output"] == os.devnull
    assert seen["root"] != str(tmp_path)


def test_run_once_already_green(tmp_path, monkeypatch, capsys):
    _run_once(tmp_path, monkeypatch, {"fixed": False, "failure": "repro: expected rc=1, got 0"})
    assert "PASS" in capsys.readouterr().out


def test_run_once_red(tmp_path, monkeypatch, capsys):
    _run_once(tmp_path, monkeypatch, {"fixed": False, "failure": "lanes exhausted", "failure_class": "exhausted", "usd_total": 0.1})
    out = capsys.readouterr().out
    assert "RED" in out
    assert "[exhausted]" in out


def test_run_once_docker_hint(tmp_path, monkeypatch, capsys):
    _run_once(tmp_path, monkeypatch, {"fixed": False, "failure": "docker: not running", "failure_class": "infra"})
    assert "Docker is unavailable" in capsys.readouterr().out


def test_run_once_exhausted_with_docker_word_still_red(tmp_path, monkeypatch, capsys):
    _run_once(tmp_path, monkeypatch, {"fixed": False, "failure": "docker lane timeout", "failure_class": "exhausted"})
    out = capsys.readouterr().out
    assert "RED" in out and "Docker" not in out


def test_run_once_error_is_reported_without_crash(tmp_path, monkeypatch, capsys):
    async def repair(ns, emit):
        raise RuntimeError("secret detail")

    _run_once(tmp_path, monkeypatch, repair=repair)
    out = capsys.readouterr().out
    assert "ERROR tests/t.py::x: RuntimeError" in out
    assert "secret detail" not in out


def test_run_once_stale_result_is_dropped(tmp_path, monkeypatch, capsys):
    async def repair(ns, emit):
        (tmp_path / "src.py").write_text("x = 99\n")  # user saved again mid-race
        return {"fixed": True, "patch": PATCH, "seconds": 1}

    _run_once(tmp_path, monkeypatch, repair=repair)
    assert capsys.readouterr().out == ""


def test_run_once_green_non_tty_never_writes(tmp_path, monkeypatch, capsys):
    result = {"fixed": True, "seconds": 1.0, "usd_total": 0.05, "passed_tests": 3, "patch": f"FILE: src.py\n{LT} SEARCH\nx = 1\n{EQ}\nx = 2\n{GT} REPLACE\n"}
    _run_once(tmp_path, monkeypatch, result)
    out = capsys.readouterr().out
    assert "GREEN" in out and "x = 2" in out
    assert (tmp_path / "src.py").read_text() == "x = 1\n"


def test_run_once_prints_apply_status(tmp_path, monkeypatch, capsys):
    async def offer(*args):
        return "applied changes to src.py\x1b"

    monkeypatch.setattr(watch, "offer_apply", offer)
    _run_once(tmp_path, monkeypatch, {"fixed": True, "patch": PATCH, "seconds": 0.1})
    assert "applied changes to src.py\\u001b" in capsys.readouterr().out


def test_run_once_cancel_propagates(tmp_path, monkeypatch):
    base = _base(tmp_path)
    monkeypatch.setattr(sandbox, "solution_copy", _fake_copy)

    async def repair(ns, emit):
        await asyncio.sleep(10)

    monkeypatch.setattr(photo_finish, "run_repair", repair)
    renderer = watch.Renderer(TTY())

    async def go():
        task = asyncio.create_task(watch.run_once(base, "tests/t.py::x", 0.0, renderer))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert renderer.active is False


# ---- watch loop ----------------------------------------------------------


def test_watch_loop_debounces_and_cancels_stale_run(tmp_path, monkeypatch):
    base = _base(tmp_path)
    monkeypatch.setattr(watch, "POLL", 0.005)
    monkeypatch.setattr(watch, "DEBOUNCE", 0.01)
    runs = []

    async def fake_run_once(b, node, saved_at, renderer):
        runs.append({"content": (tmp_path / "src.py").read_text(), "cancelled": False})
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            runs[-1]["cancelled"] = True
            raise

    monkeypatch.setattr(watch, "run_once", fake_run_once)
    renderer = watch.Renderer(io.StringIO())

    def bump(text):
        p = tmp_path / "src.py"
        p.write_text(text)
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    async def go():
        loop = asyncio.create_task(watch.watch_loop(base, "tests/t.py::x", renderer))
        await asyncio.sleep(0.05)
        assert runs == []  # nothing changed yet
        bump("x = 2\n")
        await asyncio.sleep(0.08)
        assert len(runs) == 1
        bump("x = 3\n")
        await asyncio.sleep(0.08)
        loop.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop

    asyncio.run(go())
    assert [r["content"] for r in runs] == ["x = 2\n", "x = 3\n"]
    assert runs[0]["cancelled"] is True
    assert runs[1]["cancelled"] is True  # torn down when the loop stops


def test_watch_loop_reaps_finished_run(tmp_path, monkeypatch):
    base = _base(tmp_path)
    monkeypatch.setattr(watch, "POLL", 0.005)
    monkeypatch.setattr(watch, "DEBOUNCE", 0.0)
    done = []

    async def fake_run_once(b, node, saved_at, renderer):
        done.append(True)

    monkeypatch.setattr(watch, "run_once", fake_run_once)

    async def go():
        loop = asyncio.create_task(watch.watch_loop(base, "tests/t.py::x", watch.Renderer(io.StringIO())))
        await asyncio.sleep(0.02)
        p = tmp_path / "src.py"
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        await asyncio.sleep(0.06)
        loop.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop

    asyncio.run(go())
    assert done == [True]


# ---- validation and main -------------------------------------------------


def _project(tmp_path):
    (tmp_path / "src.py").write_text("x = 1\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_src.py").write_text("def test_x():\n    pass\n")
    return tmp_path


def test_validate_ok_resolves_root(tmp_path):
    root = _project(tmp_path)
    base = SimpleNamespace(root=str(root / "."), source=["src.py"])
    watch._validate(base, "tests/test_src.py::test_x")
    assert base.root == str(root.resolve())


@pytest.mark.parametrize(
    "source,node,error",
    [
        ([], "tests/test_src.py::test_x", "at least one"),
        ([""], "tests/test_src.py::test_x", "empty --source"),
        (["tests/test_src.py"], "tests/test_src.py::test_x", "invalid source"),
        (["missing.py"], "tests/test_src.py::test_x", "invalid source"),
        (["src.py"], "tests/test_src.py", "path::test"),
        (["src.py"], "../x.py::t", "invalid test node"),
    ],
)
def test_validate_errors(tmp_path, source, node, error):
    root = _project(tmp_path)
    with pytest.raises(SystemExit, match=error):
        watch._validate(SimpleNamespace(root=str(root), source=source), node)


def test_validate_refuses_filesystem_root():
    with pytest.raises(SystemExit, match="filesystem root"):
        watch._validate(SimpleNamespace(root="/", source=["x.py"]), "tests/t.py::x")


def test_main_help(capsys):
    asyncio.run(watch.main(["--help", "--", "pytest", "x"]))
    assert "photo-finish watch" in capsys.readouterr().out


def test_main_wires_loop(tmp_path, monkeypatch):
    root = _project(tmp_path)
    seen = {}

    async def fake_loop(base, node, renderer):
        seen.update(base=base, node=node, renderer=renderer)

    monkeypatch.setattr(watch, "watch_loop", fake_loop)
    asyncio.run(watch.main(["--root", str(root), "--source", "src.py", "--max-rounds", "3", "--", "pytest", "tests/test_src.py::test_x"]))
    assert seen["node"] == "tests/test_src.py::test_x"
    assert seen["base"].max_rounds == 3
    assert seen["renderer"].lanes == watch.LANES
