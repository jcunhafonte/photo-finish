import asyncio
import json
import math

import httpx
import pytest

import models


def _sse(*chunks, done=True):
    lines = []
    for chunk in chunks:
        payload = chunk if isinstance(chunk, str) else json.dumps(chunk)
        lines.append(f"data: {payload}\n\n")
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


def _client(handler):
    return httpx.AsyncClient(
        base_url="https://example.invalid/v1/",
        transport=httpx.MockTransport(handler),
    )


def _run(handler, mode="race", **kwargs):
    record: dict = {}
    seen: dict = {}

    def wrapped(request):
        seen["request"] = request
        seen["body"] = json.loads(request.content)
        return handler(request)

    async def go():
        async with _client(wrapped) as client:
            return await models.suggest(client, mode, kwargs.pop("context", "ctx"), kwargs.pop("index", 0), record, **kwargs)

    text = asyncio.run(go())
    return text, record, seen


def _ok(body):
    return lambda request: httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


def _delta(text, model=None, finish=None):
    chunk = {"choices": [{"delta": {"content": text}, "finish_reason": finish}]}
    if model:
        chunk["model"] = model
    return chunk


# ---- pure helpers ---------------------------------------------------------


def test_truncate_handles_none_short_and_long():
    assert models._truncate(None) == ""
    assert models._truncate(123) == "123"
    long = "x" * (models.MAX_CONTEXT_CHARS + 10)
    assert len(models._truncate(long)) == models.MAX_CONTEXT_CHARS


@pytest.mark.parametrize(
    "model,expected",
    [
        (None, False),
        ("", False),
        ("glm-5p3", True),
        ("accounts/fireworks/models/glm-5p3", True),
        ("gpt-5", False),
        ("accounts/openai/models/gpt-5", False),
    ],
)
def test_known_auto_model(model, expected):
    assert models._is_known_auto_model(model) is expected


def test_rates_for_full_and_short_ids():
    assert models._rates_for(None) is None
    assert models._rates_for(models.RACE_MODEL) == models.RATES["deepseek-v4p1-flash-1017-ultrafast"]
    assert models._rates_for("glm-5p3") == models.RATES["glm-5p3"]
    assert models._rates_for("unknown/model") is None


def test_cached_tokens_prefers_details_and_rejects_bools():
    assert models._cached_tokens({"prompt_tokens_details": {"cached_tokens": 7}}) == 7.0
    assert models._cached_tokens({"cached_tokens": 3}) == 3.0
    assert models._cached_tokens({"cached_tokens": True}) == 0.0
    assert models._cached_tokens({"prompt_tokens_details": {"cached_tokens": False}, "cached_tokens": 2}) == 2.0
    assert models._cached_tokens({}) == 0.0


def test_estimate_usd_math_and_cache_clamping():
    usage = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}
    assert models._estimate_usd("glm-5p3", usage) == pytest.approx(1.40 + 4.40)
    cached = dict(usage, cached_tokens=2_000_000)  # more cached than prompt: clamp
    assert models._estimate_usd("glm-5p3", cached) == pytest.approx(0.26 + 4.40)
    negative = dict(usage, cached_tokens=-5)
    assert models._estimate_usd("glm-5p3", negative) == pytest.approx(1.40 + 4.40)


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": "1", "completion_tokens": 1},
        {"prompt_tokens": 1, "completion_tokens": None},
        {"prompt_tokens": True, "completion_tokens": 1},
        {"prompt_tokens": 1, "completion_tokens": False},
    ],
)
def test_estimate_usd_rejects_bad_usage(usage):
    assert models._estimate_usd("glm-5p3", usage) is None


def test_estimate_usd_unknown_model():
    assert models._estimate_usd("nope", {"prompt_tokens": 1, "completion_tokens": 1}) is None


def test_apply_usage_reported_cost_wins():
    record = {}
    models._apply_usage(record, "glm-5p3", {"cost": 0.5, "prompt_tokens": 1, "completion_tokens": 1}, "stop")
    assert record == {"usd": 0.5, "cost_source": "reported"}


@pytest.mark.parametrize("cost", [-1.0, math.inf, math.nan, True, "0.1"])
def test_apply_usage_invalid_cost_falls_back_to_estimate(cost):
    record = {}
    models._apply_usage(record, "glm-5p3", {"cost": cost, "prompt_tokens": 1_000_000, "completion_tokens": 0}, "stop")
    assert record["cost_source"] == "estimate"
    assert record["usd"] == pytest.approx(1.40)


def test_apply_usage_skips_cancelled_and_non_dict():
    for reason in ("cancelled", "canceled"):
        record = {}
        models._apply_usage(record, "glm-5p3", {"cost": 1.0}, reason)
        assert record == {}
    record = {}
    models._apply_usage(record, "glm-5p3", None, "stop")
    models._apply_usage(record, "glm-5p3", [1], "stop")
    assert record == {}


def test_apply_usage_no_estimate_leaves_record_untouched():
    record = {"usd": 0.25, "cost_source": "reserved"}
    models._apply_usage(record, "unknown", {"prompt_tokens": 1, "completion_tokens": 1}, "stop")
    assert record == {"usd": 0.25, "cost_source": "reserved"}


def test_block_hints_replace_diff_hint():
    assert len(models.BLOCK_HINTS) == len(models.HINTS)
    assert "unified diff" not in " ".join(models.BLOCK_HINTS)
    assert "search/replace" in models.BLOCK_HINTS[6]


# ---- suggest(): request building -----------------------------------------


def test_race_request_payload_and_headers():
    body = _sse(_delta("diff", model=models.RACE_MODEL, finish="stop"))
    text, record, seen = _run(_ok(body), index=3)
    assert text == "diff"
    payload = seen["body"]
    assert payload["model"] == models.RACE_MODEL
    assert payload["stream"] is True
    assert payload["stream_options"] == {"include_usage": True}
    assert payload["reasoning_effort"] == "none"
    assert payload["max_tokens"] == 1800
    assert payload["messages"][0]["content"] == models.SYSTEM
    assert payload["messages"][1]["content"].endswith(f"Hint: {models.HINTS[3]}")
    assert "x-nexus-providers" not in seen["request"].headers
    assert seen["request"].headers["accept"] == "text/event-stream"
    assert record["route"] == "race"
    assert record["model_sent"] == models.RACE_MODEL
    assert record["reason"] == "stop"
    assert record["seconds"] >= 0


def test_blocks_format_uses_block_system_and_hint_wraps():
    body = _sse(_delta("x", finish="stop"))
    _, _, seen = _run(_ok(body), index=len(models.BLOCK_HINTS) + 6, edit_format="blocks")
    messages = seen["body"]["messages"]
    assert messages[0]["content"] == models.BLOCK_SYSTEM
    assert f"Hint: {models.BLOCK_HINTS[6]} Approach: {models.LANE_STRATEGIES[6]}" in messages[1]["content"]
    assert seen["body"]["temperature"] == models.LANE_TEMPERATURES[6]


def test_race_lanes_get_distinct_approaches_and_temperatures():
    hints, temps = set(), set()
    for index in range(8):
        _, _, seen = _run(_ok(_sse(_delta("x", finish="stop"))), index=index, edit_format="blocks")
        hints.add(seen["body"]["messages"][1]["content"].split("Approach: ", 1)[1])
        temps.add(seen["body"]["temperature"])
    assert len(hints) == 8 and len(temps) == 8
    assert models.LANE_TEMPERATURES[0] == 0.0


def test_auto_and_unified_requests_keep_default_sampling():
    _, _, seen = _run(_ok(_sse(_delta("x", finish="stop"))), index=2)
    assert "temperature" not in seen["body"] and "Approach:" not in seen["body"]["messages"][1]["content"]


def test_kimi_override_gets_more_tokens_and_low_effort():
    body = _sse(_delta("x", finish="stop"))
    _, record, seen = _run(_ok(body), model_override=models.KIMI_MODEL)
    assert seen["body"]["max_tokens"] == 4200
    assert seen["body"]["reasoning_effort"] == "low"
    assert record["model_sent"] == models.KIMI_MODEL


def test_standard_model_gets_no_reasoning():
    body = _sse(_delta("x", finish="stop"))
    _, _, seen = _run(_ok(body), model_override=models.STANDARD_MODEL)
    assert seen["body"]["reasoning_effort"] == "none"


def test_unknown_override_sends_no_reasoning_effort():
    body = _sse(_delta("x", finish="stop"))
    _, _, seen = _run(_ok(body), model_override="accounts/x/models/other")
    assert "reasoning_effort" not in seen["body"]


def test_auto_request_sends_provider_header_and_ignores_override():
    body = _sse(_delta("ok", model="glm-5p3", finish="stop"))
    text, record, seen = _run(_ok(body), mode="auto", model_override=models.KIMI_MODEL)
    assert text == "ok"
    assert seen["body"]["model"] == "auto"
    assert "reasoning_effort" not in seen["body"]
    assert seen["request"].headers["x-nexus-providers"] == "fireworks"
    assert record["model_used"] == "glm-5p3"


def test_context_is_truncated_in_payload():
    body = _sse(_delta("x", finish="stop"))
    _, _, seen = _run(_ok(body), context="y" * (models.MAX_CONTEXT_CHARS + 500))
    user = seen["body"]["messages"][1]["content"]
    assert user.count("y") == models.MAX_CONTEXT_CHARS


# ---- suggest(): streaming parse ------------------------------------------


def test_stream_concatenates_and_calls_on_content():
    got = []
    body = _sse(_delta("a"), _delta("b"), _delta("", finish="stop"))
    text, _record, _ = _run(_ok(body), on_content=got.append)
    assert text == "ab"
    assert got == ["a", "b"]


def test_stream_ignores_noise_lines_and_bad_chunks():
    raw = (
        b": keepalive\n\n"
        b"event: ping\n\n"
        b"data: not-json\n\n"
        b"data: [1, 2]\n\n"
        b'data: {"choices": []}\n\n'
        b'data: {"choices": "nope"}\n\n'
        b'data: {"choices": ["str"]}\n\n'
        b'data: {"choices": [{"delta": "str"}]}\n\n'
        b'data: {"choices": [{"delta": {"content": 5}}]}\n\n'
        + _sse(_delta("ok", finish="stop"))
    )
    text, record, _ = _run(_ok(raw))
    assert text == "ok"
    assert record["reason"] == "stop"


def test_usage_cost_from_final_chunk_is_reported():
    body = _sse(
        _delta("x", finish="stop"),
        {"choices": [], "usage": {"cost": 0.0123, "prompt_tokens": 10, "completion_tokens": 2}},
    )
    _, record, _ = _run(_ok(body))
    assert record["usd"] == pytest.approx(0.0123)
    assert record["cost_source"] == "reported"


def test_usage_estimate_uses_requested_model_in_race():
    body = _sse(
        _delta("x", model="deepseek-v4p1-flash-1017", finish="stop"),
        {"choices": [], "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}},
    )
    _, record, _ = _run(_ok(body))
    # race bills at the requested ultrafast router rate, not the served base model
    assert record["usd"] == pytest.approx(1.20)
    assert record["cost_source"] == "estimate"


def test_usage_estimate_uses_served_model_in_auto():
    body = _sse(
        _delta("x", model="minimax-m3", finish="stop"),
        {"choices": [], "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}},
    )
    _, record, _ = _run(_ok(body), mode="auto")
    assert record["usd"] == pytest.approx(0.30)


def test_reserved_cost_kept_without_usage():
    body = _sse(_delta("x", finish="stop"))
    _, record, _ = _run(_ok(body))
    assert record["usd"] == models.MAX_REQUEST_USD
    assert record["cost_source"] == "reserved"


def test_done_without_finish_reason_is_success():
    body = _sse(_delta("x"))
    text, record, _ = _run(_ok(body))
    assert text == "x"
    assert record["reason"] == ""


def test_incomplete_stream_returns_empty():
    body = _sse(_delta("x"), done=False)
    text, record, _ = _run(_ok(body))
    assert text == ""
    assert record["reason"] == "incomplete stream"


def test_length_finish_returns_empty():
    body = _sse(_delta("partial", finish="length"))
    text, record, _ = _run(_ok(body))
    assert text == ""
    assert record["reason"] == "length"


def test_cancelled_finish_keeps_reserved_cost():
    body = _sse(_delta("x", finish="cancelled"), {"choices": [], "usage": {"cost": 0.01}})
    text, record, _ = _run(_ok(body))
    assert text == "x"
    assert record["cost_source"] == "reserved"


# ---- auto routing allowlist ----------------------------------------------


def test_auto_violation_on_unknown_served_model():
    body = _sse(_delta("leak", model="gpt-5", finish="stop"))
    got = []
    text, record, _ = _run(_ok(body), mode="auto", on_content=got.append)
    assert text == ""
    assert got == []  # content from a non-allowlisted model never streams out
    assert record["reason"] == "Auto routing violation"
    assert record["model_used"] == "gpt-5"


def test_auto_violation_sticks_after_model_switch():
    body = _sse(
        _delta("a", model="gpt-5"),
        _delta("b", model="glm-5p3", finish="stop"),
    )
    text, record, _ = _run(_ok(body), mode="auto")
    assert text == ""
    assert record["reason"] == "Auto routing violation"


def test_auto_without_served_model_is_violation():
    body = _sse(_delta("a", finish="stop"))
    text, record, _ = _run(_ok(body), mode="auto")
    assert text == ""
    assert record["reason"] == "Auto routing violation"


def test_auto_closed_finish_is_violation():
    body = _sse(_delta("a", model="glm-5p3", finish="closed"))
    text, record, _ = _run(_ok(body), mode="auto")
    assert text == ""
    assert record["reason"] == "Auto routing violation"


def test_race_accepts_any_served_model():
    body = _sse(_delta("a", model="gpt-5", finish="stop"))
    text, _record, _ = _run(_ok(body))
    assert text == "a"


# ---- errors --------------------------------------------------------------


@pytest.mark.parametrize("status", [400, 401, 429, 500, 503])
def test_http_errors_return_empty(status):
    text, record, _ = _run(lambda request: httpx.Response(status, text="err"))
    assert text == ""
    assert record["reason"] == f"http {status}"
    assert record["cost_source"] == "reserved"


def test_timeout_is_reported():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    text, record, _ = _run(handler)
    assert text == ""
    assert record["reason"] == "model timeout"


def test_connect_error_reports_exception_name():
    def handler(request):
        raise httpx.ConnectError("down", request=request)

    text, record, _ = _run(handler)
    assert text == ""
    assert record["reason"] == "ConnectError"


def test_on_content_error_is_contained():
    def boom(_):
        raise ValueError("ui broke")

    body = _sse(_delta("x", finish="stop"))
    text, record, _ = _run(_ok(body), on_content=boom)
    assert text == ""
    assert record["reason"] == "ValueError"
