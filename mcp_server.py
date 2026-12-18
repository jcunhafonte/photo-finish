"""Photo Finish as an MCP tool, so a coding agent (for example `nexus claude`) can hand off a failing test.

Speaks MCP over stdio (newline-delimited JSON-RPC). One tool, race_fix: it races Ultra-fast lanes on
Fireworks Nexus and returns the verified patch. It never writes to the repo; the agent reviews and applies.
"""
import argparse
import asyncio
import json
import math
import os
import sys
from pathlib import Path

from photo_finish import run_repair

PROTOCOL = "2025-06-18"
SERVER = {"name": "photo-finish", "version": "1.0.0"}

TOOL = {
    "name": "race_fix",
    "title": "Race a fix for one failing pytest test",
    "description": (
        "Use when one pytest test fails and you want a verified fix fast. Races up to eight Fireworks "
        "Ultra-fast candidates through Nexus; each runs in a network-disabled Docker copy of the repo and "
        "only a candidate that turns the target test and the full suite green is returned. Returns the "
        "winning search/replace patch for you to review and apply. The repo itself is not modified."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "root": {"type": "string", "description": "Absolute path of the repository root."},
            "test": {"type": "string", "description": "Failing pytest node id, e.g. tests/test_x.py::test_y."},
            "source": {
                "type": "array", "items": {"type": "string"}, "minItems": 1,
                "description": "Repo-relative production source files the fix may change.",
            },
            "pythonpath": {"type": "string", "default": ".", "description": "PYTHONPATH inside the sandbox."},
            "min_passed": {"type": "integer", "minimum": 1, "default": 1,
                           "description": "Minimum passing tests required in the full suite."},
            "max_rounds": {"type": "integer", "enum": [1, 2, 3], "default": 2},
            "first_wave": {"type": "integer", "minimum": 1, "maximum": 8,
                           "description": "Start this many lanes first to save cost on easy bugs."},
            "max_usd": {"type": "number", "exclusiveMinimum": 0, "default": 0.25,
                        "description": "No retry round starts once modeled spend reaches this many USD."},
        },
        "required": ["root", "test", "source"],
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": False, "openWorldHint": True},
}


def _cap(value):
    cap = 0.25 if value is None else float(value)
    if not math.isfinite(cap) or cap <= 0:
        raise ValueError("max_usd must be a positive number")
    return cap


def _repair_args(params):
    if not isinstance(params, dict):
        raise TypeError("arguments must be an object")
    for name in ("root", "test", "source"):
        if name not in params:
            raise ValueError(f"missing required argument: {name}")
    root = Path(str(params["root"])).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("root must be an absolute path to an existing directory")
    sources = params.get("source")
    if not isinstance(sources, list) or not sources or not all(isinstance(s, str) and s for s in sources):
        raise ValueError("source must be a nonempty list of repo-relative paths")
    test = params.get("test")
    if not isinstance(test, str) or "::" not in test:
        raise ValueError("test must be a pytest node id like tests/test_x.py::test_y")
    return argparse.Namespace(
        root=str(root), test=test, source=sources, pythonpath=str(params.get("pythonpath") or "."),
        image=os.environ.get("PHOTO_FINISH_IMAGE", "photo-finish-pytest:local"),
        mode="race", edit_format="blocks", max_rounds=int(params.get("max_rounds") or 2),
        min_passed=int(params.get("min_passed") or 1), first_wave=params.get("first_wave"),
        max_usd=_cap(params.get("max_usd")),
    )


def summary(result):
    """What the agent needs: the verdict, the patch and the evidence; not per-lane internals."""
    lanes = result.get("lanes") or []
    out = {
        "fixed": result["fixed"],
        "seconds_to_green": round(result["seconds"], 3) if result["fixed"] else None,
        "winning_lane": result.get("winner"), "winning_round": result.get("winning_round"),
        "lanes_started": sum(1 for r in lanes if r.get("model_sent")),
        "usd_modeled": round(result.get("usd_total", 0.0), 5),
    }
    if result["fixed"]:
        out["passed_tests"] = result.get("passed_tests")
        out["patch"] = result.get("patch")
        out["next_step"] = "Review the patch, then apply each SEARCH/REPLACE block to the named file."
    else:
        out["failure"] = result.get("failure")
        out["failure_class"] = result.get("failure_class")
    return out


async def call_tool(name, params):
    if name != TOOL["name"]:
        return {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True}
    try:
        args = _repair_args(params or {})
    except (ValueError, TypeError, KeyError) as e:
        return {"content": [{"type": "text", "text": f"invalid arguments: {e}"}], "isError": True}
    data = summary(await run_repair(args))
    return {"content": [{"type": "text", "text": json.dumps(data, indent=1)}],
            "structuredContent": data, "isError": not data["fixed"]}


async def handle(message):
    method, mid = message.get("method"), message.get("id")
    if mid is None:
        return None  # notifications need no reply
    if method == "initialize":
        result = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}}, "serverInfo": SERVER}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [TOOL]}
    elif method == "tools/call":
        p = message.get("params")
        if not isinstance(p, dict):
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "params must be an object"}}
        result = await call_tool(p.get("name"), p.get("arguments"))
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


async def serve(reader=None, write=None):
    loop = asyncio.get_running_loop()
    readline = reader or (lambda: loop.run_in_executor(None, sys.stdin.readline))
    write = write or (lambda text: (sys.stdout.write(text + "\n"), sys.stdout.flush()))
    while True:
        line = await readline()
        if not line:
            return
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}))
            continue
        if not isinstance(message, dict):
            write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}))
            continue
        try:
            reply = await handle(message)
        except Exception as e:  # noqa: BLE001
            reply = {"jsonrpc": "2.0", "id": message.get("id"),
                     "error": {"code": -32603, "message": f"internal error: {type(e).__name__}"}}
        if reply is not None:
            write(json.dumps(reply))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    asyncio.run(serve())
