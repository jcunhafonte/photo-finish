import asyncio
import os
import stat
import sys
import tempfile
from pathlib import Path

import sandbox


async def _prompt(text):
    loop = asyncio.get_running_loop()
    fut = loop.create_future()
    fd = sys.stdin.fileno()

    def _ready():
        if fut.done():
            return
        try:
            line = sys.stdin.readline()
        except (OSError, ValueError) as exc:
            fut.set_exception(exc)
            return
        fut.set_result(line)

    loop.add_reader(fd, _ready)
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
        return await fut
    finally:
        loop.remove_reader(fd)


async def offer_apply(root, snapshot, patch, sources, is_current):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    try:
        blocks = sandbox.parse_blocks(patch, set(sources))
        paths = {b.path for b in blocks}
        if len(paths) != 1:
            return "patch must target exactly one file; nothing applied"
        path = paths.pop()
        expected = sandbox.safe_source(Path(snapshot), path).read_bytes()
        sandbox.apply_blocks(Path(snapshot), patch, set(sources))
        new_bytes = sandbox.safe_source(Path(snapshot), path).read_bytes()
        if sandbox.safe_source(Path(root), path).read_bytes() != expected:
            return "file changed since snapshot; nothing applied"
        target = sandbox.safe_source(Path(root), path)
        before = os.stat(target)
        answer = await _prompt(f"Apply changes to {path}? [y/N] ")
        if sandbox.safe_source(Path(root), path).read_bytes() != expected:
            return "file changed during prompt; nothing applied"
        if not is_current():
            return "snapshot is no longer current; nothing applied"
        if answer.strip().lower() not in ("y", "yes"):
            return "changes not applied"
        after = os.stat(target)
        if (before.st_ino, before.st_mtime_ns, before.st_size) != (
            after.st_ino,
            after.st_mtime_ns,
            after.st_size,
        ):
            return "file changed during prompt; nothing applied"
        fd, tmp = tempfile.mkstemp(
            dir=os.path.dirname(target), prefix=".watch_apply-"
        )
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(new_bytes)
            os.chmod(tmp, stat.S_IMODE(before.st_mode))
            os.replace(tmp, target)
            tmp = None
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        return f"applied changes to {path}"
    except (OSError, ValueError):
        return "could not apply changes; nothing applied"
