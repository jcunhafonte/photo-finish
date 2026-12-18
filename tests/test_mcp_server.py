import asyncio
import json

import mcp_server


def _rpc(messages, monkeypatch=None):
    lines = [json.dumps(m) + "\n" for m in messages]
    out = []

    async def reader():
        return lines.pop(0) if lines else ""

    asyncio.run(mcp_server.serve(reader, out.append))
    return [json.loads(x) for x in out]


def test_initialize_and_list_tools():
    replies = _rpc([
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "nope"},
    ])
    assert [r["id"] for r in replies] == [1, 2, 3]
    assert replies[0]["result"]["serverInfo"]["name"] == "photo-finish"
    tool = replies[1]["result"]["tools"][0]
    assert tool["name"] == "race_fix" and tool["inputSchema"]["required"] == ["root", "test", "source"]
    assert replies[2]["error"]["code"] == -32601


def test_race_fix_returns_patch_without_touching_repo(tmp_path, monkeypatch):
    seen = {}

    async def fake_run_repair(args):
        seen["args"] = args
        return {"fixed": True, "seconds": 3.21, "winner": 2, "winning_round": 1, "usd_total": 0.0123,
                "passed_tests": 441, "patch": "FILE: a.py\n<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE\n",
                "lanes": [{"model_sent": "m"}, {"model_sent": "m"}, {"reason": "cancelled"}]}

    monkeypatch.setattr(mcp_server, "run_repair", fake_run_repair)
    (reply,) = _rpc([{"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {
        "name": "race_fix", "arguments": {"root": str(tmp_path), "test": "tests/t.py::test_a", "source": ["a.py"], "first_wave": 4}}}])
    data = reply["result"]["structuredContent"]
    assert reply["result"]["isError"] is False
    assert data["fixed"] and data["patch"].startswith("FILE: a.py") and data["passed_tests"] == 441
    assert data["lanes_started"] == 2 and data["seconds_to_green"] == 3.21
    a = seen["args"]
    assert (a.mode, a.edit_format, a.first_wave, a.source) == ("race", "blocks", 4, ["a.py"])
    assert a.max_usd == 0.25  # default spend cap for agent calls


def test_race_fix_rejects_bad_arguments(tmp_path):
    (reply,) = _rpc([{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "race_fix", "arguments": {"root": "relative", "test": "t.py::a", "source": ["a.py"]}}}])
    assert reply["result"]["isError"] is True and "root" in reply["result"]["content"][0]["text"]
    (reply,) = _rpc([{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
        "name": "race_fix", "arguments": {"root": str(tmp_path), "test": "no-node", "source": ["a.py"]}}}])
    assert reply["result"]["isError"] is True and "node id" in reply["result"]["content"][0]["text"]


def test_bad_messages_get_errors_not_a_crash(tmp_path):
    replies = _rpc([
        [1],
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": "x"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "race_fix", "arguments": {
            "root": str(tmp_path), "test": "t.py::a", "source": ["a.py"], "max_usd": float("nan")}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "race_fix", "arguments": {"test": "t.py::a"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "ping"},
    ])
    assert replies[0]["error"]["code"] == -32600
    assert replies[1]["error"]["code"] == -32602
    assert "max_usd" in replies[2]["result"]["content"][0]["text"]
    assert "missing required argument: root" in replies[3]["result"]["content"][0]["text"]
    assert replies[4]["result"] == {}
