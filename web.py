import argparse
import asyncio
import difflib
import json
import math
import os
import string
import unicodedata
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import anyio
import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

import models
import sandbox
from photo_finish import CODE_SNIPPET_MAX, run_repair
from web_preflight import _docker_ready, settings_from_request


class Config:
    def __init__(self) -> None:
        self.root: str = ""
        self.test: str = ""
        self.source: list[str] = []
        self.pythonpath: str = "."
        self.image: str = "photo-finish-pytest:local"
        self.min_passed: int = 1
        self.max_rounds: int = 2
        self.port: int = 8000
        self.workspace: Path | None = None
        self.live_demos: bool = False
        self.boltons_fixture: Path | None = None


config = Config()


_STAGES = {"reproduce", "repair", "verify", "ready", "done", "failed"}
_STATUSES = {
    "queued",
    "running",
    "green",
    "red",
    "passed",
    "failed",
    "timeout",
    "error",
    "cancelled",
    "target",
    "suite",
    "cancel",
}
_REASONS = {
    "queued": "queued",
    "running": "running",
    "green": "passed",
    "red": "failed",
    "passed": "passed",
    "failed": "failed",
    "timeout": "timeout",
    "error": "error",
    "cancelled": "cancelled",
    "target": "target",
    "suite": "suite",
    "cancel": "cancelled",
}
_DIAGNOSTICS = {
    "guard_rejected": "Candidate blocked by the edit guard",
    "target_failed": "Target test still failed",
    "suite_failed": "Full suite did not pass",
    "patch_not_applied": "Patch did not apply",
    "duplicate_patch": "Candidate duplicated an earlier patch",
}
_FAILURE_CLASSES = {"infra", "timeout", "wrong_fix", "bad_edit", "exhausted"}
_READY_EXCERPT = "Failed: DID NOT RAISE <class 'IndexError'>"
_REPRO_FAILURE_PREFIXES = (
    ("repro: expected rc=1, got 0", "Reproduction already passes"),
    ("repro: collection error", "Test collection failed"),
    ("repro: missing named failed", "Named test not found"),
    (
        "setup: fireworks_nexus_api_key not set",
        "Export FIREWORKS_NEXUS_API_KEY and retry",
    ),
)


def _safe_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _safe_index(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, value)


def _failure_diagnostic(result: dict[str, Any]) -> str | None:
    summary = result.get("failure")
    if not isinstance(summary, str):
        return None
    summary = summary.lower()
    for prefix, message in _REPRO_FAILURE_PREFIXES:
        if summary.startswith(prefix):
            return message
    if summary.startswith("setup:") and "docker" in summary:
        return "Docker unavailable"
    return None


def _winning_model(
    result: dict[str, Any], winner: int, winning_round: int
) -> str | None:
    entries = result.get("lanes")
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if type(entry.get("index")) is not int or entry.get("index") != winner:
            continue
        if (
            type(entry.get("round")) is not int
            or entry.get("round") != winning_round
        ):
            continue
        if entry.get("status") != "green":
            continue
        model_sent = entry.get("model_sent")
        if isinstance(model_sent, str) and (
            model_sent == models.RACE_MODEL or model_sent == models.KIMI_MODEL
        ):
            return model_sent.rsplit("/", 1)[-1]
    return None


def _result_event(result: Any, mode: str) -> dict[str, Any]:
    if not isinstance(result, dict):
        result = {}
    fixed = result.get("fixed") is True
    event: dict[str, Any] = {
        "type": "result",
        "mode": mode,
        "fixed": fixed,
        "seconds": _safe_number(result.get("seconds")),
        "usd_total": _safe_number(result.get("usd_total")),
        "failure": None if fixed else "Repair failed",
    }
    if fixed:
        winner = result.get("winner")
        winner_ok = type(winner) is int and 0 <= winner <= 7
        if winner_ok:
            event["winner"] = winner
        winning_round = result.get("winning_round")
        round_ok = type(winning_round) is int and 1 <= winning_round <= 3
        if round_ok:
            event["winning_round"] = winning_round
        if mode == "race" and winner_ok and round_ok:
            model_sent = _winning_model(result, winner, winning_round)
            if model_sent is not None:
                event["model_sent"] = model_sent
        passed_tests = result.get("passed_tests")
        if _valid_passed_tests(passed_tests):
            event["passed_tests"] = passed_tests
    else:
        diagnostic = _failure_diagnostic(result)
        if diagnostic is not None:
            event["diagnostic"] = diagnostic
    return event


def _safe_text(value: str) -> bool:
    for ch in value:
        if ch in "\n\r\t":
            continue
        if unicodedata.category(ch).startswith("C"):
            return False
    return True


_BIDI_CONTROLS = frozenset(
    "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e"
    "\u2066\u2067\u2068\u2069"
)


def _sanitize_code_text(value: str) -> str:
    out: list[str] = []
    for ch in value:
        if ch in "\n\t":
            out.append(ch)
            continue
        code = ord(ch)
        if code <= 0x1F or code == 0x7F:
            continue
        if 0x80 <= code <= 0x9F:
            continue
        if ch in _BIDI_CONTROLS:
            continue
        out.append(ch)
    return "".join(out)


def _valid_passed_tests(value: Any) -> bool:
    return type(value) is int and value >= 0


_PATH_CHARS = set(string.ascii_letters + string.digits + "_-.")
_TEST_CHARS = set(string.ascii_letters + string.digits + "_-.[]")


def _safe_test_node_id(test: str, root: str) -> str:
    fallback = "Configured pytest test"
    if not isinstance(test, str) or not test:
        return fallback
    parts = test.split("::")
    if not parts:
        return fallback
    path_part = parts[0]
    test_parts = parts[1:]
    path_part = path_part.replace("\\", "/")
    if os.path.isabs(path_part):
        try:
            rel = os.path.relpath(path_part, root)
        except ValueError:
            return fallback
        if os.path.isabs(rel):
            return fallback
        path_part = rel.replace("\\", "/")
    segments = path_part.split("/")
    safe_segments = []
    for seg in segments:
        if not seg:
            return fallback
        if seg in (".", ".."):
            return fallback
        if not all(c in _PATH_CHARS for c in seg):
            return fallback
        safe_segments.append(seg)
    if not safe_segments:
        return fallback
    safe_path = "/".join(safe_segments)
    safe_test_parts = []
    for tp in test_parts:
        if not tp:
            return fallback
        if not all(c in _TEST_CHARS for c in tp):
            return fallback
        safe_test_parts.append(tp)
    result = safe_path
    if safe_test_parts:
        result += "::" + "::".join(safe_test_parts)
    return result


def _changed_spans(old: str, new: str) -> tuple[list[list[int]], list[list[int]]]:
    if len(old) > 512 or len(new) > 512:
        return [], []
    matcher = difflib.SequenceMatcher(None, old, new)
    old_spans: list[list[int]] = []
    new_spans: list[list[int]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if i2 > i1:
            old_spans.append([i1, i2])
        if j2 > j1:
            new_spans.append([j1, j2])
    return old_spans, new_spans


def _block_bases(blocks: list[sandbox.EditBlock], root: str | None) -> list[tuple[int, int] | None]:
    """Return each block's 0-based (old, new) line offset in its file; None if it can't be placed."""
    if not root:
        return [(0, 0)] * len(blocks)
    files: dict[str, list[str] | None] = {}
    hits: list[list[int]] = []
    for block in blocks:
        if block.path not in files:
            try:
                files[block.path] = (Path(root) / block.path).read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                files[block.path] = None
        lines, search = files[block.path], list(block.search)
        n = len(search)
        hits.append([i for i in range(len(lines) - n + 1) if lines[i:i + n] == search] if lines and n else [])
    olds: list[int | None] = [h[0] if len(h) == 1 else None for h in hits]
    for i, (block, h) in enumerate(zip(blocks, hits)):
        anchors = [o for j, o in enumerate(olds) if o is not None and blocks[j].path == block.path]
        if olds[i] is None and len(h) > 1 and anchors:
            olds[i] = min(h, key=lambda x: min(abs(x - a) for a in anchors))
    bases: list[tuple[int, int] | None] = []
    for i, block in enumerate(blocks):
        if olds[i] is None:
            bases.append(None)
            continue
        shift = sum(
            len(b.replacement) - len(b.search)
            for j, b in enumerate(blocks)
            if j != i and b.path == block.path and olds[j] is not None and olds[j] < olds[i]
        )
        bases.append((olds[i], olds[i] + shift))
    return bases


def _diff_rows(blocks: list[sandbox.EditBlock], root: str | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for block, base in zip(blocks, _block_bases(blocks, root)):
        old_base, new_base = base or (0, 0)
        path = block.path
        old_lines, new_lines = block.search, block.replacement
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
        groups = [
            group
            for group in matcher.get_grouped_opcodes(2)
            if any(tag != "equal" for tag, *_ in group)
        ]
        if not groups:
            continue
        rows.append({"type": "file", "text": path})
        for group in groups:
            old_start = old_base + group[0][1] + 1
            old_count = group[-1][2] - group[0][1]
            new_start = new_base + group[0][3] + 1
            new_count = group[-1][4] - group[0][3]
            rows.append(
                {
                    "type": "meta",
                    "text": f"@@ -{old_start},{old_count} +{new_start},{new_count} @@" if base else "@@",
                }
            )
            for tag, i1, i2, j1, j2 in group:
                if tag == "equal":
                    for offset in range(i2 - i1):
                        rows.append(
                            {
                                "type": "context",
                                "text": old_lines[i1 + offset],
                                "oldNumber": old_base + i1 + offset + 1,
                                "newNumber": new_base + j1 + offset + 1,
                            }
                        )
                elif tag == "delete":
                    for offset in range(i2 - i1):
                        rows.append(
                            {
                                "type": "remove",
                                "text": old_lines[i1 + offset],
                                "oldNumber": old_base + i1 + offset + 1,
                            }
                        )
                elif tag == "insert":
                    for offset in range(j2 - j1):
                        rows.append(
                            {
                                "type": "add",
                                "text": new_lines[j1 + offset],
                                "newNumber": new_base + j1 + offset + 1,
                            }
                        )
                elif tag == "replace":
                    paired = (i2 - i1) == (j2 - j1)
                    spans: list[tuple[list[list[int]], list[list[int]]]] = []
                    if paired:
                        for offset in range(i2 - i1):
                            spans.append(
                                _changed_spans(
                                    old_lines[i1 + offset], new_lines[j1 + offset]
                                )
                            )
                    for offset in range(i2 - i1):
                        row: dict[str, Any] = {
                            "type": "remove",
                            "text": old_lines[i1 + offset],
                            "oldNumber": old_base + i1 + offset + 1,
                        }
                        if paired and spans[offset][0]:
                            row["changed"] = spans[offset][0]
                        rows.append(row)
                    for offset in range(j2 - j1):
                        row = {
                            "type": "add",
                            "text": new_lines[j1 + offset],
                            "newNumber": new_base + j1 + offset + 1,
                        }
                        if paired and spans[offset][1]:
                            row["changed"] = spans[offset][1]
                        rows.append(row)
    return rows


def _patch_event(result: Any, sources: list[str], root: str | None = None) -> dict[str, Any] | None:
    if not isinstance(result, dict):
        return None
    if result.get("fixed") is not True:
        return None
    patch = result.get("patch")
    if not isinstance(patch, str):
        return None
    if len(patch) > 32000:
        return None
    if not _safe_text(patch):
        return None
    try:
        blocks = sandbox.parse_blocks(patch, set(sources))
    except ValueError:
        return None
    if not blocks:
        return None
    event: dict[str, Any] = {"type": "patch", "mode": "race", "patch": patch}
    passed_tests = result.get("passed_tests")
    if _valid_passed_tests(passed_tests):
        event["passed_tests"] = passed_tests
    event["lines"] = _diff_rows(blocks, root)
    return event


def sanitize_event(
    event: dict[str, Any], mode: str, stream_code: bool = False
) -> dict[str, Any] | None:
    if not isinstance(event, dict):
        return None
    event_type = event.get("type")
    if event_type == "stage":
        stage = event.get("stage")
        safe_stage = (
            stage if isinstance(stage, str) and stage in _STAGES else "update"
        )
        stage_event: dict[str, Any] = {
            "type": "stage",
            "mode": mode,
            "stage": safe_stage,
        }
        if (
            mode == "race"
            and safe_stage == "ready"
            and stream_code
            and event.get("excerpt") == _READY_EXCERPT
        ):
            stage_event["excerpt"] = _READY_EXCERPT
        return stage_event
    if event_type == "lane":
        raw_status = event.get("status")
        status = (
            raw_status
            if isinstance(raw_status, str) and raw_status in _STATUSES
            else "unknown"
        )
        lane_event: dict[str, Any] = {
            "type": "lane",
            "mode": mode,
            "round": _safe_index(event.get("round")),
            "index": _safe_index(event.get("index")),
            "status": status,
            "seconds": _safe_number(event.get("seconds")),
            "usd": _safe_number(event.get("usd")),
            "reason": _REASONS.get(status, "update"),
        }
        diagnostic = event.get("diagnostic")
        if isinstance(diagnostic, str) and diagnostic in _DIAGNOSTICS:
            lane_event["diagnostic"] = _DIAGNOSTICS[diagnostic]
        if mode == "race" and diagnostic == "duplicate_patch":
            dup_of = event.get("duplicate_of")
            dup_round = event.get("duplicate_round")
            if (
                type(dup_of) is int
                and 0 <= dup_of <= 7
                and type(dup_round) is int
                and 1 <= dup_round <= 3
            ):
                lane_event["duplicate_of"] = dup_of
                lane_event["duplicate_round"] = dup_round
        failure_class = event.get("failure_class")
        if isinstance(failure_class, str) and failure_class in _FAILURE_CLASSES:
            lane_event["failure_class"] = failure_class
        return lane_event
    if event_type == "lane_code":
        if mode != "race":
            return None
        index = event.get("index")
        if type(index) is not int or not (0 <= index <= 7):
            return None
        rnd = event.get("round")
        if type(rnd) is not int or not (1 <= rnd <= 3):
            return None
        text = event.get("text")
        if not isinstance(text, str):
            return None
        text = _sanitize_code_text(text[:CODE_SNIPPET_MAX])
        if not text:
            return None
        code_event: dict[str, Any] = {
            "type": "lane_code",
            "mode": "race",
            "round": rnd,
            "index": index,
            "seconds": _safe_number(event.get("seconds")),
            "text": text,
        }
        hypothesis = event.get("hypothesis")
        if isinstance(hypothesis, str):
            hypothesis = hypothesis[:120]
            if hypothesis and _safe_text(hypothesis):
                code_event["hypothesis"] = hypothesis
        return code_event
    if event_type == "result":
        return _result_event(event, mode)
    if event_type == "error":
        return {"type": "error", "mode": mode, "message": "Run failed"}
    if event_type == "cancelled":
        return {"type": "cancelled", "mode": mode}
    return None


async def _run_mode(
    mode: str,
    settings: argparse.Namespace,
    queue: asyncio.Queue[dict[str, Any] | None],
) -> None:
    args = argparse.Namespace(
        root=settings.root,
        test=settings.test,
        source=list(settings.source),
        pythonpath=settings.pythonpath,
        image=settings.image,
        min_passed=settings.min_passed,
        max_rounds=settings.max_rounds,
        mode=mode,
        edit_format="blocks",
        stream_code=getattr(settings, "stream_code", False),
        lane_semaphore=getattr(settings, "lane_semaphore", None),
    )

    def emit(event: dict[str, Any]) -> None:
        safe_event = sanitize_event(event, mode, args.stream_code)
        if safe_event is not None:
            queue.put_nowait(safe_event)

    try:
        result = await run_repair(args, emit=emit)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        queue.put_nowait({"type": "error", "mode": mode, "message": "Run failed"})
    else:
        queue.put_nowait(_result_event(result, mode))
        if mode == "race":
            patch_event = _patch_event(result, list(settings.source), getattr(settings, "root", None))
            if patch_event is not None:
                queue.put_nowait(patch_event)
    finally:
        queue.put_nowait(None)



def create_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"]
    )
    static_dir = Path(__file__).parent / "static"
    sources = (
        [config.source] if isinstance(config.source, str) else list(config.source)
    )
    settings = argparse.Namespace(
        root=config.root,
        test=config.test,
        source=tuple(sources),
        pythonpath=config.pythonpath or ".",
        image=config.image or "photo-finish-pytest:local",
        min_passed=config.min_passed,
        max_rounds=config.max_rounds,
        stream_code=True,
        live_demos=getattr(config, "live_demos", False),
        boltons_fixture=config.boltons_fixture,
    )
    workspace = config.workspace
    active_run: asyncio.Task[Any] | None = None
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/standings")
    async def standings() -> FileResponse:
        return FileResponse(static_dir / "standings.html")

    safe_test = _safe_test_node_id(config.test, config.root)

    @app.get("/race-info")
    async def race_info() -> JSONResponse:
        payload: dict[str, Any] = {"test": safe_test}
        if workspace is not None:
            payload["workspace_enabled"] = True
        if getattr(config, "live_demos", False):
            payload["live_demos_enabled"] = True
            if config.boltons_fixture is not None:
                payload["boltons_breakit_enabled"] = True
        return JSONResponse(payload)

    @app.middleware("http")
    async def security_middleware(request: Request, call_next: Any) -> Any:
        if request.method == "OPTIONS":
            return JSONResponse(
                status_code=403, content={"detail": "OPTIONS not allowed"}
            )
        origin = request.headers.get("origin")
        if origin:
            host = request.headers.get("host", "")
            expected = f"http://{host}"
            if origin != expected:
                return JSONResponse(
                    status_code=403, content={"detail": "Cross-origin request rejected"}
                )
        return await call_next(request)

    @app.post("/run")
    async def run(
        request: Request,
        x_race_request: str | None = Header(None),
    ) -> StreamingResponse:
        nonlocal active_run
        if x_race_request != "1":
            raise HTTPException(
                status_code=403, detail="Missing X-Race-Request header"
            )
        if active_run is not None:
            raise HTTPException(
                status_code=409, detail="A comparison is already running"
            )
        request_task = asyncio.current_task()
        if request_task is None:
            raise HTTPException(status_code=500, detail="Run unavailable")
        active_run = request_task
        try:
            run_settings = await settings_from_request(
                request, workspace, settings
            )
            # New race requests run their own preflight. For the default race,
            # fail fast with a clear reason instead of streaming a generic
            # "Repair failed" when the run could never start.
            if run_settings is settings:
                if not os.environ.get("FIREWORKS_NEXUS_API_KEY"):
                    raise HTTPException(
                        status_code=400,
                        detail="Export FIREWORKS_NEXUS_API_KEY and retry",
                    )
                await _docker_ready()
        except BaseException:
            active_run = None
            raise
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        async def event_stream() -> AsyncGenerator[str, None]:
            nonlocal active_run
            workers: list[asyncio.Task[None]] = []
            try:
                workers.append(
                    asyncio.create_task(
                        _run_mode("race", run_settings, queue)
                    )
                )
                workers.append(
                    asyncio.create_task(
                        _run_mode("auto", run_settings, queue)
                    )
                )
                finished = 0
                while finished < len(workers):
                    event = await queue.get()
                    if event is None:
                        finished += 1
                        continue
                    yield f"data: {json.dumps(event)}\n\n"
            finally:
                with anyio.CancelScope(shield=True):
                    for worker in workers:
                        if not worker.done():
                            worker.cancel()
                    try:
                        if workers:
                            await asyncio.gather(*workers, return_exceptions=True)
                    finally:
                        if active_run is request_task:
                            active_run = None

        headers = {"Cache-Control": "no-store"}
        if run_settings is not settings:
            label = _safe_test_node_id(run_settings.test, run_settings.root)
            headers["X-Photo-Finish-Test"] = label.encode(
                "ascii", "replace"
            ).decode("ascii")
        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers=headers,
        )

    @app.post("/live-demo")
    async def live_demo(
        mode: str = "",
        fixture: str = "",
        x_race_request: str | None = Header(None),
    ) -> StreamingResponse:
        nonlocal active_run
        if not getattr(config, "live_demos", False):
            raise HTTPException(status_code=404, detail="Not found")
        if x_race_request != "1":
            raise HTTPException(
                status_code=403, detail="Missing X-Race-Request header"
            )
        if mode not in ("breakit", "stadium"):
            raise HTTPException(status_code=400, detail="Unknown mode")
        if fixture == "":
            fixture = "toy"
        if fixture not in ("toy", "boltons"):
            raise HTTPException(status_code=400, detail="Unknown fixture")
        if fixture == "boltons":
            if mode != "breakit":
                raise HTTPException(
                    status_code=400,
                    detail="Boltons fixture requires breakit mode",
                )
            if config.boltons_fixture is None:
                raise HTTPException(
                    status_code=400, detail="Boltons fixture not configured"
                )
        if not os.environ.get("FIREWORKS_NEXUS_API_KEY"):
            raise HTTPException(
                status_code=400,
                detail="Export FIREWORKS_NEXUS_API_KEY and retry",
            )
        if active_run is not None:
            raise HTTPException(
                status_code=409, detail="A comparison is already running"
            )
        request_task = asyncio.current_task()
        if request_task is None:
            raise HTTPException(status_code=500, detail="Run unavailable")
        active_run = request_task
        try:
            import live_demos
        except BaseException:
            active_run = None
            raise

        local_settings = argparse.Namespace(**vars(settings))
        local_settings.boltons_fixture = (
            config.boltons_fixture if fixture == "boltons" else None
        )

        async def event_stream() -> AsyncGenerator[str, None]:
            nonlocal active_run
            stream = live_demos.stream(
                mode, local_settings, _run_mode, fixture=fixture
            )
            try:
                async for event in stream:
                    yield f"data: {json.dumps(event)}\n\n"
            finally:
                try:
                    with anyio.CancelScope(shield=True):
                        await stream.aclose()
                finally:
                    if active_run is request_task:
                        active_run = None

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store"},
        )

    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--test", required=True)
    parser.add_argument("--source", required=True, action="append")
    parser.add_argument("--pythonpath", default=".")
    parser.add_argument("--image", default="photo-finish-pytest:local")
    parser.add_argument("--min-passed", type=int, default=1)
    parser.add_argument("--max-rounds", type=int, default=2, choices=[1, 2, 3])
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--boltons-fixture", default=None)
    parser.add_argument("--live-demos", action="store_true")
    args = parser.parse_args()
    workspace: Path | None = None
    if args.workspace is not None:
        candidate = Path(args.workspace).resolve()
        if not candidate.is_dir():
            parser.error("--workspace must be an existing directory")
        if candidate == Path(candidate.anchor):
            parser.error("--workspace must not be the filesystem root")
        workspace = candidate
    boltons_fixture: Path | None = None
    if args.boltons_fixture is not None:
        candidate = Path(args.boltons_fixture).resolve()
        if not candidate.is_dir():
            parser.error("--boltons-fixture must be an existing directory")
        boltons_fixture = candidate
    config.root = args.root
    config.test = args.test
    config.source = list(args.source)
    config.pythonpath = args.pythonpath
    config.image = args.image
    config.min_passed = args.min_passed
    config.max_rounds = args.max_rounds
    config.port = args.port
    config.workspace = workspace
    config.live_demos = args.live_demos
    config.boltons_fixture = boltons_fixture
    app = create_app()
    uvicorn.run(app, host="127.0.0.1", port=config.port)


if __name__ == "__main__":
    main()
