import asyncio
import os
import sys

import pytest

import photo_finish
import sandbox
import watch


def test_parse_argv_rejects_arbitrary_cmd():
    with pytest.raises(SystemExit):
        watch.parse_argv(["--", "bash", "x"])
    with pytest.raises(SystemExit):
        watch.parse_argv(["--", "pytest", "a::b", "extra"])


def test_scan_ignores_venv_and_symlinks(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    venv = tmp_path / ".venv"
    venv.mkdir()
    (venv / "b.py").write_text("y = 2\n")
    target = tmp_path / "real.py"
    target.write_text("z = 3\n")
    try:
        os.symlink(target, tmp_path / "link.py")
    except OSError:
        pytest.skip("symlinks unsupported")
    names = {os.path.basename(p) for p in watch.scan(str(tmp_path))}
    assert "a.py" in names
    assert "b.py" not in names
    assert "link.py" not in names


def test_run_once_uses_temp_root_and_prints_green(tmp_path, monkeypatch, capsys):
    src = tmp_path / "src.py"
    src.write_text("x = 1\n")
    seen = {}

    def fake_copy(root, scratch):
        seen["root"] = str(root)
        scratch.mkdir(parents=True, exist_ok=True)

    async def fake_repair(ns, emit):
        seen["ns_root"] = ns.root
        return {"fixed": True, "usd_total": 0.0, "patch": ""}

    monkeypatch.setattr(sandbox, "solution_copy", fake_copy)
    monkeypatch.setattr(photo_finish, "run_repair", fake_repair)

    base = type("B", (), {})()
    base.root = str(tmp_path)
    base.source = ["src.py"]
    base.image = "img"
    base.pythonpath = "."
    base.max_rounds = 1
    base.min_passed = 1

    renderer = watch.Renderer(sys.stdout, watch.LANES)
    asyncio.run(watch.run_once(base, "t.py::test_x", 0.0, renderer))

    assert "GREEN" in capsys.readouterr().out
    assert seen["ns_root"] != str(tmp_path)
    assert src.read_text() == "x = 1\n"


def test_run_once_missing_api_key_reaches_hint(tmp_path, monkeypatch, capsys):
    src = tmp_path / "src.py"
    src.write_text("x = 1\n")

    def fake_copy(root, scratch):
        scratch.mkdir(parents=True, exist_ok=True)

    async def fake_repair(ns, emit):
        return {
            "fixed": False,
            "usd_total": 0.0,
            "failure": "setup: FIREWORKS_NEXUS_API_KEY not set",
            "failure_class": "infra",
        }

    monkeypatch.setattr(sandbox, "solution_copy", fake_copy)
    monkeypatch.setattr(photo_finish, "run_repair", fake_repair)

    base = type("B", (), {})()
    base.root = str(tmp_path)
    base.source = ["src.py"]
    base.image = "img"
    base.pythonpath = "."
    base.max_rounds = 1
    base.min_passed = 1

    renderer = watch.Renderer(sys.stdout, watch.LANES)
    asyncio.run(watch.run_once(base, "t.py::test_x", 0.0, renderer))

    out = capsys.readouterr().out
    assert "FIREWORKS_NEXUS_API_KEY is not set" in out


def test_slit_scan_uses_observed_timeline():
    import io

    t = [0.0]

    def clock():
        t[0] += 1.0
        return t[0]

    stream = io.StringIO()
    r = watch.Renderer(stream, watch.LANES, clock=clock)
    r.reset()
    r.update({"type": "lane", "index": 1, "status": "red"})
    r.update({"type": "lane", "index": 0, "status": "target"})
    r.update({"type": "lane", "index": 0, "status": "suite"})
    r.update({"type": "lane", "index": 0, "status": "running"})
    r.update({"type": "lane", "index": 0, "status": "green"})
    r.tty = True
    r.slit_scan()
    out = stream.getvalue()
    assert out.count("\n") == watch.LANES
    assert "*" in out
    assert "x" in out
    assert "|" in out
