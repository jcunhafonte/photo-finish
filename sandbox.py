import asyncio
import io
import os
import re
import shutil
import subprocess
import tokenize
import uuid
from dataclasses import dataclass
from pathlib import Path

from guard import validate_candidate as validate_candidate  # noqa: PLC0414


def _validate_rel_path(p: str) -> str:
    if p.startswith(("/", "\\")):
        raise ValueError("absolute path not allowed")
    if "\\" in p:
        raise ValueError("backslash not allowed")
    if "\x00" in p:
        raise ValueError("null byte not allowed")
    parts = p.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("invalid path component")
    if not p.endswith(".py"):
        raise ValueError("not a .py file")
    return p


def canonicalize_rel_path(p: str) -> str:
    if p.startswith(("a/", "b/")):
        p = p[2:]
    return _validate_rel_path(p)


def _is_test_path(p: str) -> bool:
    parts = p.split("/")
    for part in parts:
        if part in ("tests", "test"):
            return True
        if part.startswith(("test_", "pytest_")):
            return True
        if part.endswith(("_test.py", "_pytest.py")):
            return True
        if part in ("conftest.py", "pytest.py", "setup.py"):
            return True
    return False


_FORBIDDEN_DIR_NAMES = {
    "secrets", "secret", "config", "configs", ".config", ".git",
    "venv", ".venv", "env", "virtualenv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache", ".hypothesis",
}


def _is_forbidden_path(p: str) -> bool:
    if _is_test_path(p):
        return True
    for part in p.split("/"):
        if part in _FORBIDDEN_DIR_NAMES:
            return True
        if part.startswith(".env"):
            return True
        if part in ("config.py", "settings.py"):
            return True
    return False


def safe_source(root: Path, rel: str) -> Path:
    rel = _validate_rel_path(rel)
    if _is_forbidden_path(rel):
        raise ValueError("forbidden path")
    current = root
    for part in rel.split("/"):
        current = current / part
        if current.is_symlink():
            raise ValueError("symlink component not allowed")
    target = root / rel
    if not target.is_file():
        raise ValueError("source is not a regular file")
    return target


@dataclass(frozen=True)
class EditBlock:
    path: str
    search: tuple[str, ...]
    replacement: tuple[str, ...]


def parse_blocks(raw: str, sources: set[str]) -> list[EditBlock]:
    lines = raw.replace("\r\n", "\n").split("\n")
    search_marker, separator, replace_marker = "<<<<<<< SEARCH", "=======", ">>>>>>> REPLACE"
    markers = {search_marker, separator, replace_marker}
    blocks = []
    i = 0

    def read_body(end: str) -> tuple[str, ...]:
        nonlocal i
        start = i
        while i < len(lines) and lines[i] not in markers:
            i += 1
        if i == len(lines) or lines[i] != end:
            raise ValueError(f"expected {end}")
        body = tuple(lines[start:i])
        i += 1
        return body

    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        if not lines[i].startswith("FILE: "):
            raise ValueError("expected FILE: path")
        path = _validate_rel_path(lines[i][len("FILE: "):])
        if _is_forbidden_path(path):
            raise ValueError(f"forbidden path: {path}")
        if path not in sources:
            raise ValueError(f"path not allowed: {path}")
        i += 1
        if i == len(lines) or lines[i] != search_marker:
            raise ValueError(f"expected {search_marker}")
        i += 1
        search = read_body(separator)
        if not any(line.strip() for line in search):
            raise ValueError("empty search")
        replacement = read_body(replace_marker)
        blocks.append(EditBlock(path, search, replacement))
    if not blocks:
        raise ValueError("empty block edit")
    return blocks


def _replace_block(text: str, block: EditBlock) -> str:
    lines = text.split("\n")
    terminated = lines[:-1]
    endings = ["\r\n" if line.endswith("\r") else "\n" for line in terminated]
    body = [line[:-1] if end == "\r\n" else line for line, end in zip(terminated, endings)]
    if lines[-1]:
        body.append(lines[-1])
        endings.append("")
    width = len(block.search)

    def matches(haystack: list[str], needle: list[str]) -> list[int]:
        return [
            i for i in range(len(haystack) - width + 1)
            if haystack[i:i + width] == needle
        ]

    found = matches(body, list(block.search))
    if not found:
        found = matches(
            [" ".join(line.split()) for line in body],
            [" ".join(line.split()) for line in block.search],
        )
    if not found:
        raise ValueError(f"unmatched search: {block.path}")
    if len(found) != 1:
        raise ValueError(f"ambiguous search: {block.path}")
    start = found[0]
    end = start + width
    newline = next((e for e in endings[start:end] if e), None)
    if newline is None:
        newline = next((e for e in endings if e), "\n")
    replacement = [
        line + (endings[end - 1] if i == len(block.replacement) - 1 else newline)
        for i, line in enumerate(block.replacement)
    ]
    original = [line + ending for line, ending in zip(body, endings)]
    return "".join(original[:start] + replacement + original[end:])


def apply_blocks(
    target: Path, raw: str, sources: set[str]
) -> tuple[tuple[str, bytes], ...]:
    """Apply blocks to a candidate copy and return a key for its final changes."""
    blocks = parse_blocks(raw, sources)
    paths: dict[str, Path] = {}
    originals: dict[str, bytes] = {}
    encodings: dict[str, str] = {}
    texts: dict[str, str] = {}
    for block in blocks:
        rel = block.path
        if rel not in paths:
            path = safe_source(target, rel)
            data = path.read_bytes()
            try:
                encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
                texts[rel] = data.decode(encoding)
            except (SyntaxError, UnicodeError, LookupError) as exc:
                raise ValueError(f"cannot decode source: {rel}") from exc
            paths[rel], originals[rel], encodings[rel] = path, data, encoding
        texts[rel] = _replace_block(texts[rel], block)

    changes = []
    for rel in sorted(paths):
        try:
            updated = texts[rel].encode(encodings[rel])
        except UnicodeError as exc:
            raise ValueError(f"replacement cannot be encoded: {rel}") from exc
        if updated != originals[rel]:
            changes.append((rel, updated))
    if not changes:
        raise ValueError("block edit makes no changes")
    for rel, updated in changes:
        paths[rel].write_bytes(updated)
    return tuple(changes)


def _parse_diff_git(line: str) -> tuple[str, str] | None:
    rest = line[len("diff --git "):]
    if rest.startswith('"'):
        m = re.match(r'^"a/(.+)" "b/(.+)"$', rest)
        if not m:
            return None
        p1, p2 = m.group(1), m.group(2)
    else:
        if not rest.startswith("a/"):
            return None
        rest = rest[2:]
        idx = 0
        found = None
        while True:
            idx = rest.find(" b/", idx)
            if idx == -1:
                break
            p1 = rest[:idx]
            p2 = rest[idx + 3:]
            if p1 == p2:
                found = (p1, p2)
                break
            idx += 1
        if found is None:
            return None
        p1, p2 = found
    if p1 != p2:
        return None
    try:
        c1 = canonicalize_rel_path("a/" + p1)
        c2 = canonicalize_rel_path("b/" + p2)
    except ValueError:
        return None
    if c1 != c2:
        return None
    if _is_forbidden_path(c1):
        return None
    return (c1, c2)


def patch_text(raw: str, sources: set[str]) -> str:
    text = raw.strip()
    lines = text.splitlines()
    if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].strip() == "```":
        text = "\n".join(lines[1:-1])
    sources_canon = {canonicalize_rel_path(s) for s in sources}
    lines = text.splitlines()
    old_path = None
    new_path = None
    in_hunk = False
    old_rem = 0
    new_rem = 0
    hunk_count = 0
    file_started = False
    diff_git_paths = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if in_hunk:
            if line.startswith(' '):
                old_rem -= 1
                new_rem -= 1
            elif line.startswith('-'):
                old_rem -= 1
            elif line.startswith('+'):
                new_rem -= 1
            elif line.rstrip() == "\\ No newline at end of file":
                pass
            else:
                raise ValueError(f"invalid hunk body line: {line!r}")
            if old_rem < 0 or new_rem < 0:
                raise ValueError("hunk body exceeds declared counts")
            if old_rem == 0 and new_rem == 0:
                in_hunk = False
            i += 1
            continue
        if line.startswith("diff --git "):
            if file_started:
                if old_path is None:
                    raise ValueError("unexpected diff --git before ---")
                if hunk_count == 0:
                    raise ValueError("file has no hunks")
                if old_path != new_path:
                    raise ValueError("old and new paths differ")
                if old_path not in sources_canon:
                    raise ValueError(f"path not allowed: {old_path}")
                if diff_git_paths and diff_git_paths != (old_path, new_path):
                    raise ValueError("diff --git paths mismatch")
            file_started = True
            hunk_count = 0
            old_path = None
            new_path = None
            diff_git_paths = _parse_diff_git(line)
            if diff_git_paths is None:
                raise ValueError("invalid diff --git line")
            i += 1
            continue
        if line.startswith("--- "):
            if file_started and old_path is not None:
                if hunk_count == 0:
                    raise ValueError("file has no hunks")
                if old_path != new_path:
                    raise ValueError("old and new paths differ")
                if old_path not in sources_canon:
                    raise ValueError(f"path not allowed: {old_path}")
                if diff_git_paths and diff_git_paths != (old_path, new_path):
                    raise ValueError("diff --git paths mismatch")
                file_started = True
                hunk_count = 0
                old_path = None
                new_path = None
                diff_git_paths = None
            elif not file_started:
                file_started = True
                hunk_count = 0
                old_path = None
                new_path = None
                diff_git_paths = None
            p = line[4:].strip()
            if p == "/dev/null":
                raise ValueError("file creation/deletion not allowed")
            if not p.startswith("a/"):
                raise ValueError("--- path must start with a/")
            old_path = canonicalize_rel_path(p)
            if _is_forbidden_path(old_path):
                raise ValueError(f"forbidden path: {old_path}")
            i += 1
            continue
        if line.startswith("+++ "):
            if not file_started or old_path is None:
                raise ValueError("+++ without ---")
            p = line[4:].strip()
            if p == "/dev/null":
                raise ValueError("file creation/deletion not allowed")
            if not p.startswith("b/"):
                raise ValueError("+++ path must start with b/")
            new_path = canonicalize_rel_path(p)
            if _is_forbidden_path(new_path):
                raise ValueError(f"forbidden path: {new_path}")
            if old_path != new_path:
                raise ValueError("old and new paths differ")
            if old_path not in sources_canon:
                raise ValueError(f"path not allowed: {old_path}")
            if diff_git_paths and diff_git_paths != (old_path, new_path):
                raise ValueError("diff --git paths mismatch")
            i += 1
            continue
        if line.startswith("@@"):
            if not file_started or old_path is None or new_path is None:
                raise ValueError("hunk without file header")
            if old_path != new_path:
                raise ValueError("old and new paths differ")
            if old_path not in sources_canon:
                raise ValueError(f"path not allowed: {old_path}")
            if diff_git_paths and diff_git_paths != (old_path, new_path):
                raise ValueError("diff --git paths mismatch")
            m = re.match(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', line)
            if not m:
                raise ValueError(f"invalid hunk header: {line!r}")
            old_count = int(m.group(2)) if m.group(2) is not None else 1
            new_count = int(m.group(4)) if m.group(4) is not None else 1
            if old_count < 0 or new_count < 0:
                raise ValueError("negative hunk count")
            old_rem = old_count
            new_rem = new_count
            in_hunk = True
            hunk_count += 1
            i += 1
            continue
        if line.startswith("index "):
            i += 1
            continue
        if hunk_count and line.rstrip() == "\\ No newline at end of file":
            # git puts this marker after the last line of a finished hunk
            i += 1
            continue
        if line.startswith(
            (
                "new file mode",
                "deleted file mode",
                "old mode",
                "new mode",
                "rename from",
                "rename to",
                "similarity index",
                "dissimilarity index",
                "Binary files",
                "GIT binary patch",
            )
        ):
            raise ValueError(f"unsupported diff feature: {line!r}")
        if line.strip() == "":
            i += 1
            continue
        raise ValueError(f"unexpected line: {line!r}")
    if in_hunk:
        raise ValueError("unterminated hunk")
    if file_started:
        if old_path is None or new_path is None:
            raise ValueError("incomplete file header")
        if hunk_count == 0:
            raise ValueError("file has no hunks")
        if old_path != new_path:
            raise ValueError("old and new paths differ")
        if old_path not in sources_canon:
            raise ValueError(f"path not allowed: {old_path}")
        if diff_git_paths and diff_git_paths != (old_path, new_path):
            raise ValueError("diff --git paths mismatch")
    else:
        raise ValueError("empty patch")
    if not text.endswith("\n"):
        text += "\n"
    return text


def solution_copy(root: Path, target: Path) -> None:
    root = root.resolve()
    target = target.resolve()
    if not root.is_dir():
        raise ValueError("root is not a directory")
    if root == Path(root.anchor):
        raise ValueError("root must not be filesystem root")
    try:
        target.relative_to(root)
    except ValueError:
        pass
    else:
        raise ValueError("target must not be inside root")
    if target.exists():
        raise ValueError("target already exists")

    def ignore(src, names):
        ignored = set()
        for name in names:
            full = Path(src) / name
            if name == ".git":
                ignored.add(name)
                continue
            if name.startswith((".env", ".aider")):
                ignored.add(name)
                continue
            if full.is_symlink():
                ignored.add(name)
                continue
            if full.is_dir():
                if name in ("secrets", "secret", "venv", ".venv", "env", "virtualenv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache", ".hypothesis"):
                    ignored.add(name)
                    continue
            elif not full.is_file():
                raise ValueError(f"nonregular file not allowed: {full}")
        return ignored

    shutil.copytree(root, target, ignore=ignore, symlinks=False)
    for dirpath, _dirnames, filenames in os.walk(target):
        os.chmod(dirpath, 0o755)
        for f in filenames:
            os.chmod(os.path.join(dirpath, f), 0o644)


def apply_patch(target: Path, patch: str) -> None:
    if not target.is_dir():
        raise ValueError("target is not a directory")
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": "/nonexistent",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    }

    def run_git(args):
        try:
            proc = subprocess.run(
                ["git"] + args,
                cwd=target,
                input=patch.encode(),
                env=env,
                timeout=10,
                capture_output=True,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ValueError("git apply timed out")
        if proc.returncode != 0:
            stderr = proc.stderr.decode(errors="replace")
            raise ValueError(f"git apply failed: {stderr}")

    run_git(["apply", "--check"])
    run_git(["apply"])


def _validate_pythonpath(p: str) -> str:
    if p == ".":
        return p
    if p.startswith(("/", "\\")):
        raise ValueError("PYTHONPATH must be relative")
    if "\\" in p:
        raise ValueError("PYTHONPATH must use POSIX separators")
    if "\x00" in p:
        raise ValueError("PYTHONPATH contains null byte")
    if ":" in p:
        raise ValueError("PYTHONPATH must be a single path")
    parts = p.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("PYTHONPATH contains invalid component")
    return p


def _validate_node(node: str) -> None:
    if not node.startswith("tests/"):
        raise ValueError("node must start with tests/")
    if node.startswith(("/", "\\")):
        raise ValueError("node must be relative")
    if "\\" in node:
        raise ValueError("node must use POSIX separators")
    if "\x00" in node:
        raise ValueError("node contains null byte")
    parts = node.split("/")
    if any(part == ".." for part in parts):
        raise ValueError("node contains traversal")
    if any(part == "" for part in parts):
        raise ValueError("node contains empty component")


async def _read_bounded(stream, limit: int = 10000) -> str:
    head_limit = limit // 4
    tail_limit = limit - head_limit
    head = bytearray()
    tail = bytearray()
    truncated = False
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        if len(head) < head_limit:
            take = min(head_limit - len(head), len(chunk))
            head.extend(chunk[:take])
            chunk = chunk[take:]
        if chunk:
            tail.extend(chunk)
            if len(tail) > tail_limit:
                truncated = True
                del tail[:len(tail) - tail_limit]
    text_head = head.decode(errors="replace")
    text_tail = tail.decode(errors="replace")
    if truncated:
        return text_head + "\n... (truncated) ...\n" + text_tail
    return text_head + text_tail


async def _docker_rm_force(name: str) -> None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "rm", "-f", name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=5)
    except Exception:  # noqa: BLE001, S110
        pass


async def pytest_run(
    root: Path, image: str, pythonpath: str, node: str | None = None
) -> tuple[int, str]:
    pythonpath = _validate_pythonpath(pythonpath)
    if node is not None:
        _validate_node(node)
    root = root.resolve()
    root_str = str(root)
    if "," in root_str:
        raise ValueError("root path must not contain comma")
    if os.geteuid() != 0:
        user = f"{os.geteuid()}:{os.getegid()}"
    else:
        user = "1000:1000"
    name = f"pytest-{uuid.uuid4().hex}"
    cmd = [
        "docker", "run",
        "--name", name,
        "--network", "none",
        "--pull", "never",
        "--rm",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "128",
        "--memory", "512m",
        "--cpus", "1",
        "--read-only",
        "--user", user,
        "--mount", f"type=bind,source={root_str},target=/src,readonly",
        "--tmpfs", "/tmp:mode=1777,size=64m,nosuid,nodev,noexec",
        "-e", f"PYTHONPATH={pythonpath}",
        "-e", "HYPOTHESIS_STORAGE_DIRECTORY=/tmp/hypothesis",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-e", "HOME=/tmp",
        "-w", "/src",
        image,
        "python", "-m", "pytest", "-q", "-p", "no:cacheprovider",
    ]
    if node is not None:
        cmd.append(node)
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output = await asyncio.wait_for(_read_bounded(proc.stdout, 10000), timeout=20)
        await asyncio.wait_for(proc.wait(), timeout=5)
        return proc.returncode, output
    except TimeoutError:
        await _docker_rm_force(name)
        if proc.returncode is None:
            proc.kill()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except TimeoutError:
                pass
        return 124, ""
    except asyncio.CancelledError:
        await _docker_rm_force(name)
        if proc.returncode is None:
            proc.kill()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except TimeoutError:
                pass
        raise
