"""Watch mode for photo-finish.

Polls a project for saved ``.py`` edits and races a sandboxed repair. The
working tree is never written to: on a verified green candidate the
search/replace edit is printed for human review.
"""

import argparse
import asyncio
import os
import stat
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

import photo_finish
import sandbox

POLL = 0.1
DEBOUNCE = 0.15
MAX_FILES = 20000
LANES = 8

SKIP_DIRS = {
    "__pycache__", ".git", ".hg", ".svn", ".tox", ".nox", ".venv", "venv",
    "env", ".mypy_cache", ".pytest_cache", ".ruff_cache", "node_modules",
    "build", "dist", ".eggs",
}

GLYPHS = {
    "running": "◐", "target": "◑", "suite": "◒",
    "green": "●", "red": "○", "cancelled": "×",
}


def sanitize(text):
    """Escape control/format chars (incl ESC and bidi) except newline/tab."""
    out = []
    for ch in str(text):
        if ch in ("\n", "\t"):
            out.append(ch)
        elif unicodedata.category(ch).startswith("C"):
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    return "".join(out)


def parse_argv(argv):
    """Split argv into watch flags and an exact pytest node.

    Only ``-- pytest <node>`` or ``-- python -m pytest <node>`` is accepted.
    The command is never executed on the host; only the node is used.
    """
    if "--" not in argv:
        raise SystemExit("watch: expected '-- pytest <node>'")
    i = argv.index("--")
    head, tail = argv[:i], argv[i + 1:]
    if tail[:1] == ["pytest"]:
        rest = tail[1:]
    elif tail[:3] == ["python", "-m", "pytest"]:
        rest = tail[3:]
    else:
        raise SystemExit("watch: expected '-- pytest <node>' or '-- python -m pytest <node>'")
    if len(rest) != 1 or rest[0].startswith("-"):
        raise SystemExit("watch: expected exactly one test node and no extra flags")
    return head, rest[0]


def scan(root):
    """Snapshot tracked ``.py`` files as ``{path: (mtime_ns, size)}``.

    Skips dot directories, caches, and symlinks. Bounded by ``MAX_FILES``.
    """
    out = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith(".") and d not in SKIP_DIRS
            and not os.path.islink(os.path.join(dirpath, d))
        ]
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            p = os.path.join(dirpath, fn)
            if os.path.islink(p):
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            out[p] = (st.st_mtime_ns, st.st_size)
            if len(out) >= MAX_FILES:
                return out
    return out


def changed(old, new):
    diff = {k for k, v in new.items() if old.get(k) != v}
    diff.update(k for k in old if k not in new)
    return diff


class Renderer:
    """Eight live lane glyphs on a TTY, plain output otherwise."""

    def __init__(self, stream, lanes=LANES):
        self.stream = stream
        self.lanes = lanes
        self.tty = bool(getattr(stream, "isatty", lambda: False)())
        self.state = {}

    def reset(self):
        self.state = {}

    def update(self, ev):
        kind = ev.get("type")
        if kind == "lane":
            self.state[ev.get("index")] = ev
        self._draw()

    def _line(self):
        parts = []
        for i in range(self.lanes):
            ev = self.state.get(i)
            glyph = GLYPHS.get(ev.get("status") if ev else None, "·")
            parts.append(f"{i}{glyph}")
        return " ".join(parts)

    def _draw(self):
        if not self.tty:
            return
        self.stream.write("\r\x1b[2K" + self._line())
        self.stream.flush()

    def finish(self):
        if self.tty:
            self.stream.write("\n")
            self.stream.flush()


async def run_once(base, node, saved_at, renderer):
    renderer.reset()
    with tempfile.TemporaryDirectory() as td:
        scratch = os.path.join(td, "tree")
        ns = argparse.Namespace(
            root=scratch,
            test=node,
            source=list(base.source),
            image=base.image,
            pythonpath=base.pythonpath,
            mode="race",
            edit_format="blocks",
            max_rounds=base.max_rounds,
            min_passed=base.min_passed,
            attempts=LANES,
            output=os.devnull,
        )
        try:
            before = scan(base.root)
            sandbox.solution_copy(Path(base.root), Path(scratch))
            started = time.monotonic()
            result = await photo_finish.run_repair(ns, renderer.update)
            ended = time.monotonic()
        except asyncio.CancelledError:
            renderer.finish()
            raise
        except Exception as e:  # noqa: BLE001
            renderer.finish()
            print(f"ERROR {sanitize(node)}: {type(e).__name__}", flush=True)
            return
    renderer.finish()
    if changed(before, scan(base.root)):
        return
    usd = float(result.get("usd_total", 0) or 0)
    failure = result.get("failure") or ""
    if result.get("fixed"):
        secs = (started - saved_at) + float(result.get("seconds", 0) or 0)
        print(f"GREEN {secs:.3f}s ${usd:.4f} {sanitize(node)}", flush=True)
        patch = result.get("patch", "")
        if patch:
            print(sanitize(patch), flush=True)
    elif "expected rc=1, got 0" in failure:
        print(f"PASS {ended - saved_at:.3f}s ${usd:.4f} {sanitize(node)} (already green)", flush=True)
    else:
        print(f"RED {ended - saved_at:.3f}s ${usd:.4f} {sanitize(node)} [{result.get('failure_class')}]", flush=True)


async def watch_loop(base, node, renderer):
    snapshot = scan(base.root)
    print(f"watch: ready ({len(snapshot)} files) {sanitize(node)}", flush=True)
    saved_at = None
    task = None
    try:
        while True:
            await asyncio.sleep(POLL)
            if task is not None and task.done():
                try:
                    task.result()
                except asyncio.CancelledError:
                    pass
                task = None
            cur = scan(base.root)
            if changed(snapshot, cur):
                snapshot = cur
                saved_at = time.monotonic()
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    task = None
            elif saved_at is not None and time.monotonic() - saved_at >= DEBOUNCE:
                at = saved_at
                saved_at = None
                task = asyncio.create_task(run_once(base, node, at, renderer))
    except asyncio.CancelledError:
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        raise


def _parser():
    ap = argparse.ArgumentParser(
        prog="photo-finish watch",
        description="Watch .py saves and race a sandboxed repair. Never writes to the working tree.",
        allow_abbrev=False,
    )
    ap.add_argument("--root", default=os.getcwd(), help="project root to watch (default: cwd)")
    ap.add_argument("--source", action="append", required=True, help="source file to repair (repeatable)")
    ap.add_argument("--image", default="photo-finish-pytest:local", help="pytest sandbox image")
    ap.add_argument("--pythonpath", default=".", help="PYTHONPATH inside the sandbox")
    ap.add_argument("--min-passed", type=int, default=1, help="minimum passing tests for a green run")
    ap.add_argument("--max-rounds", type=int, choices=(1, 2, 3), default=2, help="race rounds")
    return ap


def _validate(base, node):
    root = Path(base.root).resolve()
    if root == Path("/"):
        raise SystemExit("watch: refusing to watch filesystem root")
    if not base.source:
        raise SystemExit("watch: at least one --source is required")
    for s in base.source:
        if not s:
            raise SystemExit("watch: empty --source")
        try:
            p = sandbox.safe_source(root, s)
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"watch: invalid source {s!r}: {e}")
        if not p.is_file():
            raise SystemExit(f"watch: source is not a file: {s!r}")
    if "::" not in node:
        raise SystemExit("watch: test node must be 'path::test'")
    try:
        photo_finish.safe_test_file(root, node.split("::", 1)[0])
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"watch: invalid test node: {e}")
    base.root = str(root)


async def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = _parser()
    head_argv = argv[:argv.index("--")] if "--" in argv else argv
    if any(a in ("-h", "--help") for a in head_argv):
        ap.print_help()
        return
    head, node = parse_argv(argv)
    base = ap.parse_args(head)
    _validate(base, node)
    renderer = Renderer(sys.stdout, LANES)
    await watch_loop(base, node, renderer)
