"""Watch mode for photo-finish.

Polls a project for saved ``.py`` edits and races a sandboxed repair. The
working tree is never written to without approval: on a verified green
candidate the search/replace edit is printed for human review, and applying
it requires explicit approval.
"""

import argparse
import asyncio
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

import photo_finish
import sandbox
from watch_apply import offer_apply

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

ANSI = {
    "reset": "\x1b[0m", "bold": "\x1b[1m", "dim": "\x1b[2m",
    "red": "\x1b[31m", "green": "\x1b[32m", "yellow": "\x1b[33m",
    "blue": "\x1b[34m", "magenta": "\x1b[35m", "cyan": "\x1b[36m",
    "gray": "\x1b[90m",
}

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

STATUS_COLOR = {
    "running": "yellow", "target": "yellow", "suite": "yellow",
    "green": "green", "red": "red", "cancelled": "gray",
}

TOKEN = re.compile(
    r"(?P<comment>#.*$)"
    r"|(?P<string>\"[^\"]*\"|'[^']*')"
    r"|(?P<kw>\b(?:def|class|return|if|else|elif|for|while|import|from|as|"
    r"with|try|except|finally|raise|yield|lambda|pass|break|continue|and|or|"
    r"not|in|is|None|True|False)\b)"
    r"|(?P<num>\b\d+(?:\.\d+)?\b)"
)

TOKEN_COLOR = {"comment": "gray", "string": "yellow", "kw": "magenta", "num": "cyan"}


def visible_len(s):
    """Count printable characters, ignoring ANSI SGR sequences."""
    n = 0
    i = 0
    while i < len(s):
        if s[i] == "\x1b":
            j = s.find("m", i)
            if j == -1:
                break
            i = j + 1
            continue
        n += 1
        i += 1
    return n


def truncate_ansi(s, width):
    """Truncate to ``width`` visible chars, preserving SGR and adding ellipsis."""
    if visible_len(s) <= width:
        return s
    out = []
    seen = 0
    i = 0
    while i < len(s):
        if s[i] == "\x1b":
            j = s.find("m", i)
            if j == -1:
                break
            out.append(s[i:j + 1])
            i = j + 1
            continue
        if seen >= width - 1:
            break
        out.append(s[i])
        seen += 1
        i += 1
    out.append("…")
    out.append(ANSI["reset"])
    return "".join(out)


def split_blocks(patch):
    """Parse search/replace blocks into ``{file, search, replace}`` dicts."""
    blocks = []
    cur = None
    mode = None
    pending = None
    for raw in patch.splitlines():
        s = raw.strip()
        if s == "<<<<<<< SEARCH":
            cur = {"file": pending, "search": [], "replace": []}
            mode = "search"
            continue
        if s == "=======" and cur is not None and mode == "search":
            mode = "replace"
            continue
        if s == ">>>>>>> REPLACE" and cur is not None:
            blocks.append(cur)
            cur = None
            mode = None
            continue
        if cur is None:
            if s and not s.startswith("```"):
                pending = s
            continue
        if mode == "search":
            cur["search"].append(raw)
        elif mode == "replace":
            cur["replace"].append(raw)
    return blocks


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
    """Eight live lane lines on a TTY, plain output otherwise."""

    def __init__(self, stream, lanes=LANES, clock=time.monotonic):
        self.stream = stream
        self.lanes = lanes
        self.tty = bool(getattr(stream, "isatty", lambda: False)())
        self.state = {}
        self.frame = 0
        self._drawn = 0
        self.active = True
        self.clock = clock
        self.t0 = None
        self.obs = []

    def reset(self):
        self.state = {}
        self.frame = 0
        self.active = True
        self.t0 = self.clock()
        self.obs = []

    def update(self, ev):
        kind = ev.get("type")
        if kind == "lane":
            self.state[ev.get("index")] = ev
            self.obs.append((self.clock(), ev.get("index"), ev.get("status")))
        self._draw()

    def tick(self):
        """Advance the spinner frame and redraw."""
        if not self.active:
            return
        self.frame += 1
        self._draw()

    def _color(self, name, text):
        if not self.tty:
            return text
        return f"{ANSI.get(name, '')}{text}{ANSI['reset']}"

    def _line(self):
        parts = []
        for i in range(self.lanes):
            ev = self.state.get(i)
            glyph = GLYPHS.get(ev.get("status") if ev else None, "·")
            parts.append(f"{i}{glyph}")
        return " ".join(parts)

    def _lane_line(self, i):
        ev = self.state.get(i)
        status = ev.get("status") if ev else None
        color = STATUS_COLOR.get(status, "gray")
        if status in ("running", "target", "suite"):
            glyph = SPINNER[self.frame % len(SPINNER)]
        else:
            glyph = GLYPHS.get(status, "·")
        stage = (ev.get("stage") or status or "idle") if ev else "idle"
        secs = ev.get("seconds") if ev else None
        t = f"{secs:6.2f}s" if isinstance(secs, (int, float)) else "     -"
        head = self._color(color, f"  {glyph}")
        idx = self._color("dim", f"{i}")
        body = self._color("dim", f"{stage:<10}")
        tail = self._color("yellow", t)
        return f"{head} {idx} {body} {tail}"

    def _width(self):
        try:
            return shutil.get_terminal_size((80, 24)).columns
        except Exception:  # noqa: BLE001
            return 80

    def _cell(self, status):
        if status is None:
            return " "
        if status == "green":
            return "*"
        if status == "red":
            return "x"
        if status == "cancelled":
            return "."
        if status == "target":
            return "-"
        if status == "suite":
            return "="
        if status == "running":
            return "#"
        return " "

    def _slit_scan(self):
        """Build an 8-row ASCII slit scan from observed lane statuses."""
        if not self.obs:
            return None
        greens = [o for o in self.obs if o[2] == "green"]
        if not greens:
            return None
        last = max(greens, key=lambda o: o[0])
        winner = last[1]
        t_end = last[0]
        t_start = self.t0 if self.t0 is not None else self.obs[0][0]
        span = t_end - t_start
        if span <= 0:
            return None
        cols = min(52, max(1, self._width() - 8))
        lines = []
        for i in range(self.lanes):
            cells = []
            for c in range(cols):
                t = t_start + (c / max(1, cols - 1)) * span
                status = None
                for (ot, oi, os_) in self.obs:
                    if oi == i and ot <= t:
                        status = os_
                cells.append(self._cell(status))
            pipe = "*" if i == winner else "|"
            lines.append("".join(cells) + " " + self._color("yellow", pipe))
        return lines

    def slit_scan(self):
        """Draw the slit scan on a TTY when observations exist."""
        if not self.tty:
            return
        lines = self._slit_scan()
        if not lines:
            return
        for ln in lines:
            self.stream.write(ln + "\n")
        self.stream.flush()

    def _draw(self):
        if not self.tty or not self.active:
            return
        w = self._width()
        lines = [truncate_ansi(self._lane_line(i), w) for i in range(self.lanes)]
        buf = []
        if self._drawn:
            buf.append(f"\x1b[{self._drawn}A")
        for ln in lines:
            buf.append("\x1b[2K" + ln + "\n")
        self._drawn = len(lines)
        self.stream.write("".join(buf))
        self.stream.flush()

    def finish(self):
        if not self.tty:
            return
        self.active = False
        self._drawn = 0
        self.stream.flush()

    def header(self, node):
        if not self.tty:
            return
        self.stream.write(
            self._color("bold", "Photo Finish")
            + self._color("dim", " · ")
            + self._color("magenta", "Watch") + "\n"
        )
        self.stream.write(self._color("dim", sanitize(node)) + "\n")
        self.stream.flush()

    def ready(self, count, node):
        if self.tty:
            self.stream.write(
                self._color("green", "● Ready")
                + self._color("dim", f" · watching {count} files") + "\n"
            )
            self.stream.flush()
        else:
            print(f"watch: ready ({count} files) {sanitize(node)}", flush=True)

    def fixed(self, secs, usd, passed, node):
        if self.tty:
            verified = "verified" if passed is None else f"{passed} tests passed"
            line = (
                self._color("green", "● Verified")
                + self._color("dim", " · ")
                + f"{secs:.2f}s"
                + self._color("dim", " · ")
                + f"USD {usd:.4f} modeled"
                + self._color("dim", " · ")
                + verified
            )
            self.stream.write(line + "\n")
            self.stream.flush()
        else:
            print(f"GREEN {secs:.3f}s USD {usd:.4f} {sanitize(node)}", flush=True)

    def passed(self, secs, usd, node):
        if self.tty:
            line = (
                self._color("green", "● Pass")
                + self._color("dim", " · ")
                + f"{secs:.2f}s"
                + self._color("dim", " · ")
                + f"USD {usd:.4f} modeled"
                + self._color("dim", " · already green")
            )
            self.stream.write(line + "\n")
            self.stream.flush()
        else:
            print(f"PASS {secs:.3f}s USD {usd:.4f} {sanitize(node)} (already green)", flush=True)

    def red(self, secs, usd, node, cls):
        if self.tty:
            line = (
                self._color("red", "○ Red")
                + self._color("dim", " · ")
                + f"{secs:.2f}s"
                + self._color("dim", " · ")
                + f"USD {usd:.4f} modeled"
                + self._color("dim", " · ")
                + (cls or "no fix")
            )
            self.stream.write(line + "\n")
            self.stream.flush()
        else:
            print(f"RED {secs:.3f}s USD {usd:.4f} {sanitize(node)} [{cls}]", flush=True)

    def _highlight(self, line):
        if not self.tty:
            return line
        out = []
        pos = 0
        for m in TOKEN.finditer(line):
            out.append(line[pos:m.start()])
            color = TOKEN_COLOR.get(m.lastgroup, "reset")
            out.append(self._color(color, m.group(0)))
            pos = m.end()
        out.append(line[pos:])
        return "".join(out)

    def render_patch(self, patch):
        """Render a search/replace patch. Exposed for separate apply work."""
        if not patch:
            return
        if not self.tty:
            print(sanitize(patch), flush=True)
            return
        for block in split_blocks(patch):
            self.render_block(block)

    def render_block(self, block):
        """Render one parsed block with File, old, and new sections."""
        f = block.get("file")
        if f:
            self.stream.write(self._color("bold", f"File {sanitize(f)}") + "\n")
        self.stream.write(self._color("red", "--- old") + "\n")
        for ln in block.get("search", []):
            self.stream.write(self._color("red", "- ") + self._highlight(sanitize(ln)) + "\n")
        self.stream.write(self._color("green", "+++ new") + "\n")
        for ln in block.get("replace", []):
            self.stream.write(self._color("green", "+ ") + self._highlight(sanitize(ln)) + "\n")
        self.stream.write("\n")
        self.stream.flush()


async def _tick(renderer):
    """Periodically advance the spinner while a race is running."""
    while True:
        await asyncio.sleep(0.1)
        renderer.tick()


async def _show_result(base, node, saved_at, renderer, scratch, before, started, ended, result):
    renderer.finish()
    if changed(before, scan(base.root)):
        return
    usd = float(result.get("usd_total", 0) or 0)
    failure = result.get("failure") or ""
    if result.get("fixed"):
        secs = (started - saved_at) + float(result.get("seconds", 0) or 0)
        renderer.fixed(secs, usd, result.get("passed_tests"), node)
        renderer.slit_scan()
        patch = result.get("patch", "")
        if patch:
            renderer.render_patch(patch)
            status = await offer_apply(
                Path(base.root), Path(scratch), patch, base.source,
                lambda: not changed(before, scan(base.root)),
            )
            if status:
                print(sanitize(status), flush=True)
    elif "expected rc=1, got 0" in failure:
        renderer.passed(ended - saved_at, usd, node)
    else:
        cls = result.get("failure_class")
        low = failure.lower()
        missing = cls != "exhausted" and (
            "docker" in low or "api key" in low or "api_key" in low
            or "missing key" in low or "no key" in low
        )
        hint = getattr(photo_finish, "no_fix_hint", None) if missing else None
        if callable(hint):
            hint = hint(result)
        if hint:
            print(sanitize(hint), flush=True)
        else:
            renderer.red(ended - saved_at, usd, node, cls)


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
        await _show_result(
            base, node, saved_at, renderer, scratch, before, started, ended, result
        )


async def watch_loop(base, node, renderer):
    snapshot = scan(base.root)
    renderer.header(node)
    renderer.ready(len(snapshot), node)
    saved_at = None
    task = None
    ticker = None
    try:
        while True:
            await asyncio.sleep(POLL)
            if task is not None and task.done():
                try:
                    task.result()
                except asyncio.CancelledError:
                    pass
                task = None
                if ticker is not None:
                    ticker.cancel()
                    await asyncio.gather(ticker, return_exceptions=True)
                    ticker = None
            cur = scan(base.root)
            if changed(snapshot, cur):
                snapshot = cur
                saved_at = time.monotonic()
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    task = None
                if ticker is not None:
                    ticker.cancel()
                    await asyncio.gather(ticker, return_exceptions=True)
                    ticker = None
            elif saved_at is not None and time.monotonic() - saved_at >= DEBOUNCE:
                at = saved_at
                saved_at = None
                task = asyncio.create_task(run_once(base, node, at, renderer))
                ticker = asyncio.create_task(_tick(renderer))
    except asyncio.CancelledError:
        pending = [t for t in (task, ticker) if t is not None and not t.done()]
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        raise


def _parser():
    ap = argparse.ArgumentParser(
        prog="photo-finish watch",
        description="Watch .py saves and race a sandboxed repair. Applies a verified single-file patch only after you confirm in a terminal.",
        epilog=(
            "example: photo-finish watch --source rates.py "
            "-- pytest tests/test_rates.py::test_discount"
        ),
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
