import asyncio
import os
import shutil
from pathlib import Path

import pytest

import sandbox
from sandbox import EditBlock


def _block(path, search, replace):
    return (
        f"FILE: {path}\n<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"
    )


# ---- path rules ----------------------------------------------------------


@pytest.mark.parametrize(
    "path,error",
    [
        ("/abs.py", "absolute"),
        ("\\abs.py", "absolute"),
        ("pkg\\mod.py", "backslash"),
        ("pkg/mod\x00.py", "null byte"),
        ("pkg//mod.py", "invalid path component"),
        ("pkg/./mod.py", "invalid path component"),
        ("pkg/../mod.py", "invalid path component"),
        ("pkg/mod.txt", "not a .py file"),
    ],
)
def test_validate_rel_path_rejects(path, error):
    with pytest.raises(ValueError, match=error):
        sandbox._validate_rel_path(path)


def test_canonicalize_strips_one_diff_prefix():
    assert sandbox.canonicalize_rel_path("a/pkg/mod.py") == "pkg/mod.py"
    assert sandbox.canonicalize_rel_path("b/mod.py") == "mod.py"
    assert sandbox.canonicalize_rel_path("pkg/mod.py") == "pkg/mod.py"


@pytest.mark.parametrize(
    "path",
    [
        "tests/x.py", "test/x.py", "pkg/test_x.py", "pkg/pytest_plugin.py",
        "pkg/x_test.py", "pkg/x_pytest.py", "conftest.py", "pkg/conftest.py",
        "pytest.py", "setup.py",
    ],
)
def test_test_paths_detected(path):
    assert sandbox._is_test_path(path)
    assert sandbox._is_forbidden_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "secrets/x.py", "config/x.py", ".git/x.py", ".venv/x.py",
        "pkg/__pycache__/x.py", ".env.py", "pkg/.envrc.py", "config.py",
        "pkg/settings.py",
    ],
)
def test_forbidden_paths(path):
    assert sandbox._is_forbidden_path(path)


@pytest.mark.parametrize("path", ["pkg/mod.py", "contest.py", "pkg/testing_utils.py", "pkg/latest.py"])
def test_allowed_paths(path):
    assert not sandbox._is_forbidden_path(path)


def test_safe_source(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("x = 1\n")
    assert sandbox.safe_source(tmp_path, "pkg/mod.py") == tmp_path / "pkg" / "mod.py"
    with pytest.raises(ValueError, match="forbidden"):
        sandbox.safe_source(tmp_path, "tests/test_x.py")
    with pytest.raises(ValueError, match="regular file"):
        sandbox.safe_source(tmp_path, "pkg/missing.py")
    (tmp_path / "pkg" / "dir.py").mkdir()
    with pytest.raises(ValueError, match="regular file"):
        sandbox.safe_source(tmp_path, "pkg/dir.py")


def test_safe_source_rejects_symlinks(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "mod.py").write_text("x = 1\n")
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(ValueError, match="symlink"):
        sandbox.safe_source(tmp_path, "link/mod.py")
    (tmp_path / "file.py").symlink_to(real / "mod.py")
    with pytest.raises(ValueError, match="symlink"):
        sandbox.safe_source(tmp_path, "file.py")


# ---- parse_blocks --------------------------------------------------------


def test_parse_single_and_multiple_blocks():
    raw = _block("m.py", "a = 1", "a = 2") + "\n\n" + _block("m.py", "b = 1\nc = 1", "b = 2")
    blocks = sandbox.parse_blocks(raw, {"m.py"})
    assert blocks == [
        EditBlock("m.py", ("a = 1",), ("a = 2",)),
        EditBlock("m.py", ("b = 1", "c = 1"), ("b = 2",)),
    ]


def test_parse_handles_crlf_and_empty_replacement():
    raw = "FILE: m.py\r\n<<<<<<< SEARCH\r\nx = 1\r\n=======\r\n>>>>>>> REPLACE\r\n"
    assert sandbox.parse_blocks(raw, {"m.py"}) == [EditBlock("m.py", ("x = 1",), ())]


@pytest.mark.parametrize(
    "raw,error",
    [
        ("", "empty block edit"),
        ("   \n\n", "empty block edit"),
        ("```\n" + _block("m.py", "a", "b"), "expected FILE"),
        ("FILE: m.py\nnope\n", "expected <<<<<<< SEARCH"),
        ("FILE: m.py\n", "expected <<<<<<< SEARCH"),
        ("FILE: m.py\n<<<<<<< SEARCH\na\n", "expected ======="),
        ("FILE: m.py\n<<<<<<< SEARCH\na\n>>>>>>> REPLACE\n", "expected ======="),
        ("FILE: m.py\n<<<<<<< SEARCH\na\n=======\nb\n", "expected >>>>>>> REPLACE"),
        ("FILE: m.py\n<<<<<<< SEARCH\na\n=======\nb\n=======\n", "expected >>>>>>> REPLACE"),
        ("FILE: m.py\n<<<<<<< SEARCH\n  \n=======\nb\n>>>>>>> REPLACE\n", "empty search"),
        (_block("other.py", "a", "b"), "path not allowed"),
        (_block("tests/test_m.py", "a", "b"), "forbidden path"),
        (_block("../m.py", "a", "b"), "invalid path component"),
    ],
)
def test_parse_errors(raw, error):
    with pytest.raises(ValueError, match=error):
        sandbox.parse_blocks(raw, {"m.py", "tests/test_m.py"})


# ---- _replace_block ------------------------------------------------------


def _rb(text, search, replace, path="m.py"):
    return sandbox._replace_block(text, EditBlock(path, tuple(search), tuple(replace)))


def test_replace_exact_match():
    assert _rb("a\nb\nc\n", ["b"], ["B"]) == "a\nB\nc\n"


def test_replace_multiline_with_more_lines():
    assert _rb("a\nb\nc\n", ["a", "b"], ["x", "y", "z"]) == "x\ny\nz\nc\n"


def test_replace_with_nothing_deletes_lines():
    assert _rb("a\nb\nc\n", ["b"], []) == "a\nc\n"


def test_whitespace_tolerant_fallback():
    text = "def f():\n    return  x+1\n"
    assert _rb(text, ["  return x+1"], ["    return x + 1"]) == "def f():\n    return x + 1\n"


def test_exact_match_preferred_over_fuzzy_ambiguity():
    # fuzzy would match both lines, exact matches only the second
    text = "x  = 1\nx = 1\n"
    assert _rb(text, ["x = 1"], ["x = 2"]) == "x  = 1\nx = 2\n"


def test_unmatched_and_ambiguous():
    with pytest.raises(ValueError, match="unmatched"):
        _rb("a\n", ["zzz"], ["y"])
    with pytest.raises(ValueError, match="ambiguous"):
        _rb("a\nb\na\n", ["a"], ["y"])
    with pytest.raises(ValueError, match="ambiguous"):
        _rb("a  b\na b\n", ["a   b"], ["y"])


def test_replace_preserves_crlf():
    assert _rb("a\r\nb\r\nc\r\n", ["b"], ["B1", "B2"]) == "a\r\nB1\r\nB2\r\nc\r\n"


def test_replace_last_line_without_newline():
    assert _rb("a\nb", ["b"], ["B"]) == "a\nB"
    assert _rb("a\nb", ["b"], ["B", "C"]) == "a\nB\nC"


def test_replace_single_line_file_without_newline_uses_default():
    assert _rb("only", ["only"], ["one", "two"]) == "one\ntwo"


def test_search_longer_than_file():
    with pytest.raises(ValueError, match="unmatched"):
        _rb("a\n", ["a", "b", "c"], ["x"])


# ---- apply_blocks --------------------------------------------------------


def test_apply_blocks_writes_and_returns_key(tmp_path):
    (tmp_path / "m.py").write_text("a = 1\nb = 1\n")
    (tmp_path / "n.py").write_text("c = 1\n")
    raw = _block("n.py", "c = 1", "c = 2") + _block("m.py", "a = 1", "a = 2") + _block("m.py", "b = 1", "b = 2")
    key = sandbox.apply_blocks(tmp_path, raw, {"m.py", "n.py"})
    assert key == (("m.py", b"a = 2\nb = 2\n"), ("n.py", b"c = 2\n"))
    assert (tmp_path / "m.py").read_text() == "a = 2\nb = 2\n"


def test_apply_blocks_sequential_edits_see_previous_result(tmp_path):
    (tmp_path / "m.py").write_text("a = 1\n")
    raw = _block("m.py", "a = 1", "a = 2") + _block("m.py", "a = 2", "a = 3")
    sandbox.apply_blocks(tmp_path, raw, {"m.py"})
    assert (tmp_path / "m.py").read_text() == "a = 3\n"


def test_apply_blocks_same_edits_produce_same_key(tmp_path):
    for name in ("one", "two"):
        d = tmp_path / name
        d.mkdir()
        (d / "m.py").write_text("a = 1\n")
    k1 = sandbox.apply_blocks(tmp_path / "one", _block("m.py", "a = 1", "a = 2"), {"m.py"})
    k2 = sandbox.apply_blocks(tmp_path / "two", _block("m.py", "a  =  1", "a = 2"), {"m.py"})
    assert k1 == k2  # dedupe key is the final content, not the raw text


def test_apply_blocks_no_change(tmp_path):
    (tmp_path / "m.py").write_text("a = 1\n")
    with pytest.raises(ValueError, match="no changes"):
        sandbox.apply_blocks(tmp_path, _block("m.py", "a = 1", "a = 1"), {"m.py"})


def test_apply_blocks_atomic_on_failure(tmp_path):
    (tmp_path / "m.py").write_text("a = 1\n")
    raw = _block("m.py", "a = 1", "a = 2") + _block("m.py", "missing", "x")
    with pytest.raises(ValueError, match="unmatched"):
        sandbox.apply_blocks(tmp_path, raw, {"m.py"})
    assert (tmp_path / "m.py").read_text() == "a = 1\n"


def test_apply_blocks_respects_encoding_cookie(tmp_path):
    data = "# -*- coding: latin-1 -*-\ns = 'caf\xe9'\n".encode("latin-1")
    (tmp_path / "m.py").write_bytes(data)
    sandbox.apply_blocks(tmp_path, _block("m.py", "s = 'caf\xe9'", "s = 'th\xe9'"), {"m.py"})
    assert (tmp_path / "m.py").read_bytes() == "# -*- coding: latin-1 -*-\ns = 'th\xe9'\n".encode("latin-1")


def test_apply_blocks_unencodable_replacement(tmp_path):
    (tmp_path / "m.py").write_bytes(b"# -*- coding: ascii -*-\ns = 'a'\n")
    with pytest.raises(ValueError, match="cannot be encoded"):
        sandbox.apply_blocks(tmp_path, _block("m.py", "s = 'a'", "s = '☃'"), {"m.py"})


def test_apply_blocks_undecodable_source(tmp_path):
    (tmp_path / "m.py").write_bytes(b"s = '\xff\xfe'\n")
    with pytest.raises(ValueError, match="cannot decode"):
        sandbox.apply_blocks(tmp_path, _block("m.py", "s", "t"), {"m.py"})


# ---- unified diffs -------------------------------------------------------

GOOD = """--- a/m.py
+++ b/m.py
@@ -1,2 +1,2 @@
 a = 1
-b = 1
+b = 2
"""


def test_patch_text_accepts_valid_diff_and_adds_newline():
    assert sandbox.patch_text(GOOD.rstrip("\n"), {"m.py"}) == GOOD


def test_patch_text_strips_markdown_fence():
    assert sandbox.patch_text("```diff\n" + GOOD + "```", {"m.py"}) == GOOD


def test_patch_text_with_diff_git_and_index():
    raw = "diff --git a/m.py b/m.py\nindex 111..222 100644\n" + GOOD
    assert sandbox.patch_text(raw, {"m.py"}).startswith("diff --git")


def test_patch_text_quoted_diff_git():
    raw = 'diff --git "a/m.py" "b/m.py"\n' + GOOD
    sandbox.patch_text(raw, {"m.py"})


def test_patch_text_multiple_files():
    raw = GOOD + GOOD.replace("m.py", "n.py")
    sandbox.patch_text(raw, {"m.py", "n.py"})
    raw2 = "diff --git a/m.py b/m.py\n" + GOOD + "diff --git a/n.py b/n.py\n" + GOOD.replace("m.py", "n.py")
    sandbox.patch_text(raw2, {"m.py", "n.py"})


def test_patch_text_no_newline_marker_and_default_counts():
    raw = "--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-a\n\\ No newline at end of file\n+b\n\\ No newline at end of file\n"
    sandbox.patch_text(raw, {"m.py"})


@pytest.mark.parametrize(
    "raw,error",
    [
        ("", "empty patch"),
        ("--- /dev/null\n+++ b/m.py\n", "creation/deletion"),
        ("--- a/m.py\n+++ /dev/null\n", "creation/deletion"),
        ("--- m.py\n+++ b/m.py\n", "must start with a/"),
        ("--- a/m.py\n+++ m.py\n", "must start with b/"),
        ("+++ b/m.py\n", r"\+\+\+ without ---"),
        ("--- a/m.py\n+++ b/n.py\n", "old and new paths differ"),
        ("--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n", "path not allowed"),
        ("--- a/tests/t.py\n+++ b/tests/t.py\n", "forbidden path"),
        ("@@ -1 +1 @@\n-a\n+b\n", "hunk without file header"),
        ("--- a/m.py\n+++ b/m.py\n@@ bogus @@\n", "invalid hunk header"),
        ("--- a/m.py\n+++ b/m.py\n@@ -1,2 +1,2 @@\n a\n", "unterminated hunk"),
        ("--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-a\n-b\n", "exceeds declared counts"),
        ("--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-a\n+b\n+c\n", "unexpected line"),
        ("\\ No newline at end of file\n", "unexpected line"),
        ("--- a/m.py\n+++ b/m.py\n@@ -1,2 +1,2 @@\n a\n?b\n", "invalid hunk body line"),
        ("--- a/m.py\n+++ b/m.py\n", "file has no hunks"),
        ("--- a/m.py\n", "incomplete file header"),
        ("hello\n", "unexpected line"),
        ("diff --git a/m.py b/m.py\nnew file mode 100644\n", "unsupported diff feature"),
        ("diff --git a/m.py b/m.py\nrename from x.py\n", "unsupported diff feature"),
        ("diff --git a/m.py b/n.py\n", "invalid diff --git"),
        ("diff --git m.py m.py\n", "invalid diff --git"),
        ('diff --git "a/m.py" b/m.py\n', "invalid diff --git"),
        ("diff --git a/tests/t.py b/tests/t.py\n", "invalid diff --git"),
        ("diff --git a/../m.py b/../m.py\n", "invalid diff --git"),
        ("diff --git a/m.py b/m.py\n" + GOOD.replace("m.py", "n.py"), "path not allowed|mismatch"),
        ("diff --git a/m.py b/m.py\ndiff --git a/m.py b/m.py\n", "before ---"),
        ("diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\ndiff --git a/m.py b/m.py\n", "file has no hunks"),
        ("--- a/m.py\n+++ b/m.py\n--- a/m.py\n", "file has no hunks"),
    ],
)
def test_patch_text_errors(raw, error):
    with pytest.raises(ValueError, match=error):
        sandbox.patch_text(raw, {"m.py", "n.py"})


def test_patch_text_rejects_second_file_not_allowed():
    raw = GOOD + GOOD.replace("m.py", "x.py")
    with pytest.raises(ValueError, match="path not allowed"):
        sandbox.patch_text(raw, {"m.py", "n.py"})


def test_patch_text_rejects_diff_git_header_for_other_file():
    raw = "diff --git a/n.py b/n.py\n" + GOOD
    with pytest.raises(ValueError, match="mismatch"):
        sandbox.patch_text(raw, {"m.py", "n.py"})


def test_parse_diff_git_paths_with_spaces():
    assert sandbox._parse_diff_git("diff --git a/my dir/m.py b/my dir/m.py") == ("my dir/m.py", "my dir/m.py")


# ---- solution_copy -------------------------------------------------------


def test_solution_copy_skips_sensitive_and_cache(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "m.py").write_text("x")
    for name in (".git", "secrets", ".venv", "__pycache__", ".pytest_cache"):
        (root / name).mkdir()
        (root / name / "f").write_text("x")
    (root / ".env").write_text("SECRET=1")
    (root / ".aider.chat").write_text("x")
    (root / "link.py").symlink_to(root / "m.py")
    os.chmod(root / "m.py", 0o600)
    target = tmp_path / "out"
    sandbox.solution_copy(root, target)
    assert sorted(p.name for p in target.iterdir()) == ["m.py"]
    assert (target / "m.py").stat().st_mode & 0o777 == 0o644


def test_solution_copy_guards(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError, match="not a directory"):
        sandbox.solution_copy(tmp_path / "missing", tmp_path / "out")
    with pytest.raises(ValueError, match="inside root"):
        sandbox.solution_copy(root, root / "copy")
    (tmp_path / "exists").mkdir()
    with pytest.raises(ValueError, match="already exists"):
        sandbox.solution_copy(root, tmp_path / "exists")
    with pytest.raises(ValueError, match="filesystem root"):
        sandbox.solution_copy(Path("/"), tmp_path / "x")


def test_solution_copy_rejects_fifo(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    os.mkfifo(root / "pipe")
    with pytest.raises(ValueError, match="nonregular"):
        sandbox.solution_copy(root, tmp_path / "out")


# ---- apply_patch (real git, offline) -------------------------------------


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_apply_patch_applies_and_rejects(tmp_path):
    (tmp_path / "m.py").write_text("a = 1\nb = 1\n")
    sandbox.apply_patch(tmp_path, GOOD)
    assert (tmp_path / "m.py").read_text() == "a = 1\nb = 2\n"
    with pytest.raises(ValueError, match="git apply failed"):
        sandbox.apply_patch(tmp_path, GOOD)


def test_apply_patch_requires_directory(tmp_path):
    with pytest.raises(ValueError, match="not a directory"):
        sandbox.apply_patch(tmp_path / "missing", GOOD)


def test_apply_patch_timeout(tmp_path, monkeypatch):
    def slow(*args, **kwargs):
        raise sandbox.subprocess.TimeoutExpired("git", 10)

    monkeypatch.setattr(sandbox.subprocess, "run", slow)
    with pytest.raises(ValueError, match="timed out"):
        sandbox.apply_patch(tmp_path, GOOD)


# ---- pythonpath / node ---------------------------------------------------


@pytest.mark.parametrize("value", [".", "src", "src/pkg"])
def test_pythonpath_ok(value):
    assert sandbox._validate_pythonpath(value) == value


@pytest.mark.parametrize(
    "value,error",
    [
        ("/src", "relative"),
        ("src\\x", "POSIX"),
        ("src\x00", "null"),
        ("a:b", "single path"),
        ("../src", "invalid component"),
        ("src/", "invalid component"),
    ],
)
def test_pythonpath_errors(value, error):
    with pytest.raises(ValueError, match=error):
        sandbox._validate_pythonpath(value)


@pytest.mark.parametrize(
    "node,error",
    [
        ("test_x.py::t", "start with tests/"),
        ("tests/a\\b.py", "POSIX"),
        ("tests/a\x00.py", "null"),
        ("tests/../x.py", "traversal"),
        ("tests//x.py", "empty component"),
    ],
)
def test_node_errors(node, error):
    with pytest.raises(ValueError, match=error):
        sandbox._validate_node(node)


def test_node_ok():
    sandbox._validate_node("tests/test_x.py::test_y[param]")


# ---- bounded reads -------------------------------------------------------


class _Stream:
    def __init__(self, data: bytes, size: int = 4096, error: BaseException | None = None):
        self.chunks = [data[i:i + size] for i in range(0, len(data), size)]
        self.error = error

    async def read(self, n):
        if self.error is not None:
            raise self.error
        return self.chunks.pop(0) if self.chunks else b""


def test_read_bounded_short():
    assert asyncio.run(sandbox._read_bounded(_Stream(b"hello"), 100)) == "hello"


def test_read_bounded_keeps_head_and_tail():
    data = b"H" * 50 + b"m" * 1000 + b"T" * 75
    out = asyncio.run(sandbox._read_bounded(_Stream(data, size=7), 100))
    head, tail = out.split("\n... (truncated) ...\n")
    assert head == "H" * 25
    assert tail == "T" * 75


def test_read_bounded_replaces_bad_bytes():
    assert asyncio.run(sandbox._read_bounded(_Stream(b"ok\xff"), 100)) == "ok�"


# ---- pytest_run with a fake docker ---------------------------------------


class _Proc:
    def __init__(self, stream, returncode=0):
        self.stdout = stream
        self._final = returncode
        self.returncode = None
        self.killed = False

    async def wait(self):
        self.returncode = self._final if not self.killed else -9
        return self.returncode

    def kill(self):
        self.killed = True


def _fake_exec(monkeypatch, proc):
    calls = []

    async def fake(*cmd, **kwargs):
        calls.append(cmd)
        if cmd[:2] == ("docker", "rm"):
            return _Proc(_Stream(b""))
        return proc

    monkeypatch.setattr(sandbox.asyncio, "create_subprocess_exec", fake)
    return calls


def test_pytest_run_builds_locked_down_command(tmp_path, monkeypatch):
    proc = _Proc(_Stream(b"1 passed\n"), returncode=0)
    calls = _fake_exec(monkeypatch, proc)
    code, out = asyncio.run(sandbox.pytest_run(tmp_path, "img:tag", "src", "tests/test_x.py::t"))
    assert (code, out) == (0, "1 passed\n")
    cmd = calls[0]
    joined = " ".join(cmd)
    for flag in ("--network none", "--pull never", "--cap-drop ALL", "--read-only", "no-new-privileges"):
        assert flag in joined
    assert f"source={tmp_path.resolve()},target=/src,readonly" in joined
    assert "PYTHONPATH=src" in cmd
    assert cmd[-1] == "tests/test_x.py::t"
    assert cmd[cmd.index("img:tag") + 1:][:4] == ("python", "-m", "pytest", "-q")


def test_pytest_run_full_suite_has_no_node(tmp_path, monkeypatch):
    calls = _fake_exec(monkeypatch, _Proc(_Stream(b""), returncode=1))
    code, _ = asyncio.run(sandbox.pytest_run(tmp_path, "img", "."))
    assert code == 1
    assert calls[0][-1] == "no:cacheprovider"


def test_pytest_run_rejects_bad_inputs(tmp_path, monkeypatch):
    _fake_exec(monkeypatch, _Proc(_Stream(b"")))
    with pytest.raises(ValueError):
        asyncio.run(sandbox.pytest_run(tmp_path, "img", "/abs"))
    with pytest.raises(ValueError):
        asyncio.run(sandbox.pytest_run(tmp_path, "img", ".", "x.py"))
    comma = tmp_path / "a,b"
    comma.mkdir()
    with pytest.raises(ValueError, match="comma"):
        asyncio.run(sandbox.pytest_run(comma, "img", "."))


def test_pytest_run_timeout_kills_and_removes(tmp_path, monkeypatch):
    proc = _Proc(_Stream(b"", error=TimeoutError()))
    calls = _fake_exec(monkeypatch, proc)
    code, out = asyncio.run(sandbox.pytest_run(tmp_path, "img", "."))
    assert (code, out) == (124, "")
    assert proc.killed
    rm = [c for c in calls if c[:2] == ("docker", "rm")]
    assert rm and rm[0][3].startswith("pytest-")


def test_pytest_run_cancel_kills_and_reraises(tmp_path, monkeypatch):
    proc = _Proc(_Stream(b"", error=asyncio.CancelledError()))
    calls = _fake_exec(monkeypatch, proc)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(sandbox.pytest_run(tmp_path, "img", "."))
    assert proc.killed
    assert any(c[:2] == ("docker", "rm") for c in calls)


def test_docker_rm_force_swallows_errors(monkeypatch):
    async def boom(*a, **k):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(sandbox.asyncio, "create_subprocess_exec", boom)
    asyncio.run(sandbox._docker_rm_force("x"))


def test_pytest_run_root_user_mapping(tmp_path, monkeypatch):
    calls = _fake_exec(monkeypatch, _Proc(_Stream(b"")))
    monkeypatch.setattr(sandbox.os, "geteuid", lambda: 0)
    asyncio.run(sandbox.pytest_run(tmp_path, "img", "."))
    cmd = calls[0]
    assert cmd[cmd.index("--user") + 1] == "1000:1000"
