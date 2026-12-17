from __future__ import annotations

import argparse
import asyncio
import json
import os
import shlex
import tempfile
from pathlib import Path

import anyio
from fastapi import HTTPException, Request

import sandbox
from photo_finish import check_sources, repro_ok


async def settings_from_request(
    request: Request, workspace: Path | None, defaults: argparse.Namespace
) -> argparse.Namespace:
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        return defaults
    if workspace is None:
        raise HTTPException(403, "Open Photo Finish with --workspace to use local fixtures.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            raise HTTPException(413, "The race setup is too long.")
        body.extend(chunk)
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Could not read the race setup.") from None
    if not isinstance(data, dict) or data.get("public_fixture") is not True:
        raise HTTPException(400, "Confirm this is a vetted public fixture.")
    return await prepare(data, workspace, defaults)


async def _docker_ready() -> None:
    try:
        process = await asyncio.create_subprocess_exec(
            "docker", "info", "--format", "{{.ServerVersion}}",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        raise HTTPException(503, "Install Docker and start its daemon, then try again.") from None
    try:
        code = await asyncio.wait_for(process.wait(), 5)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    if code:
        raise HTTPException(503, "Start Docker and check daemon access, then try again.")


async def prepare(data: dict, workspace: Path, defaults: argparse.Namespace) -> argparse.Namespace:
    raw_root, command, sources = (data.get(key) for key in ("root", "command", "source"))
    if not isinstance(raw_root, str) or not isinstance(command, str):
        raise HTTPException(400, "Enter a repository path and a pytest command.")
    try:
        root_path = Path(raw_root)
        root = root_path.resolve(strict=True)
        if not root_path.is_absolute() or root == Path(root.anchor) or not root.is_dir() or not root.is_relative_to(workspace):
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(400, "Choose an existing repository within the configured workspace.") from None
    try:
        argv = shlex.split(command)
        if len(argv) == 2 and argv[0] == "pytest" or len(argv) == 4 and argv[:3] == ["python", "-m", "pytest"]:
            node = argv[-1]
        else:
            raise ValueError
        sandbox._validate_node(node)
        file, separator, test = node.partition("::")
        if not separator or not test or not file.endswith(".py") or not (root / file).is_file() or not (root / file).resolve().is_relative_to(root):
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(400, "Use one existing pytest node, e.g. pytest tests/test_sample.py::test_case, without flags.") from None
    if not isinstance(sources, list) or not 1 <= len(sources) <= 8 or any(not isinstance(source, str) or not source.endswith(".py") for source in sources):
        raise HTTPException(400, "List one to eight repo-relative Python source files.")
    if check_sources(root, set(sources)):
        raise HTTPException(400, "Check that each editable source is an existing, non-test Python file in this repository.")
    if not os.environ.get("FIREWORKS_NEXUS_API_KEY"):
        raise HTTPException(503, "Export FIREWORKS_NEXUS_API_KEY in the server terminal and restart Photo Finish.")
    try:
        await _docker_ready()
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "repo"
            await anyio.to_thread.run_sync(sandbox.solution_copy, root, copy)
            rc, output = await sandbox.pytest_run(copy, defaults.image, defaults.pythonpath, node)
    except TimeoutError:
        raise HTTPException(503, "Docker did not respond. Start or restart Docker, then retry.") from None
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(400, "Could not prepare this fixture. Check the repository and local pytest image.") from None
    ok, reason = repro_ok(rc, output, node)
    if not ok:
        if rc == 0:
            message = "This test already passes. Pick a failing test."
        elif rc == 124:
            message = "The test timed out. Try a smaller test or check your local pytest image."
        elif rc == 125:
            message = "Docker could not run the pytest image. Build or select the fixture image first."
        elif "collection error" in reason:
            message = "Pytest could not collect this test. Check the node and dependencies in the image."
        else:
            message = "No ordinary failure was reproduced. Check the test node and image, then retry."
        raise HTTPException(400, message)
    return argparse.Namespace(**(vars(defaults) | {"root": str(root), "test": node, "source": tuple(sources)}))
