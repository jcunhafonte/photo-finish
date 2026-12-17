from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from typing import Any

import httpx

MAX_REQUEST_USD = 0.25
MAX_CONTEXT_CHARS = 45_000
RACE_MODEL = "accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast"
KIMI_MODEL = "accounts/fireworks/routers/kimi-k3p1-pro-ultrafast"
AUTO_MODEL = "auto"
STANDARD_MODEL = "accounts/fireworks/models/deepseek-v4p1-flash-1017"

HINTS = (
    "Keep the patch minimal and behavior-preserving.",
    "Fix the implementation, not the tests.",
    "Check boundary conditions and error handling.",
    "Preserve public interfaces and existing semantics.",
    "Avoid unrelated refactors and formatting churn.",
    "Ensure imports, types, and names are correct.",
    "Return a single applyable unified diff.",
    "Do not weaken, skip, or delete tests.",
)

SYSTEM = (
    "Return only a unified diff. Repair the actual source behavior; "
    "do not weaken tests. Use accurate line numbers and counts, and "
    "emit one or more clean git-compatible hunks with a/ and b/ "
    "headers and exactly 3 lines of surrounding context."
)

BLOCK_HINTS = HINTS[:6] + (
    "Return a single applicable search/replace block edit.",
) + HINTS[7:]

BLOCK_SYSTEM = (
    "Return only one or more search/replace blocks, without Markdown or commentary. "
    "Use this layout for each block:\n"
    "FILE: relative/path.py\n"
    "<<<<<<< SEARCH\n"
    "original source lines\n"
    "=======\n"
    "replacement source lines\n"
    ">>>>>>> REPLACE\n"
    "Use only paths labeled SOURCE in the request. Copy a nonempty, unique span "
    "of complete original lines into SEARCH. Preserve indentation in REPLACE. "
    "Blocks are applied in order. Repair the implementation; do not edit tests "
    "or create, delete, or rename files."
)

# One way of attacking the bug per race lane, so eight lanes do not make the same mistake.
LANE_STRATEGIES = (
    "Start from the failing assertion: work out the value the code returns and the value the test expects, then change the code that makes the difference.",
    "Trace the failing call step by step through the source and fix the first line whose behavior differs from what the test needs.",
    "Look for an off-by-one, a wrong comparison operator or a wrong constant, and fix only that.",
    "Check loop bounds, accumulators and the order of updates inside loops.",
    "Check every branch and early return on the failing path, including empty and boundary inputs.",
    "Compare the function with sibling functions in the same file that work, and make it consistent with them.",
    "Read the docstring and names to find the intended behavior, then fix the code to match it.",
    "Consider that the bug may be in a helper the function calls rather than in the function itself.",
)
# Lane 0 stays deterministic; the rest spread out so their candidates differ.
LANE_TEMPERATURES = (0.0, 0.6, 0.3, 0.9, 0.45, 0.75, 0.2, 1.0)

KNOWN_AUTO_MODELS = frozenset({
    "deepseek-v4p1-flash-1214",
    "deepseek-v4p1-flash-1017",
    "glm-5p3",
    "glm-5p3-fast",
    "kimi-k3",
    "kimi-k3p1-pro",
    "minimax-m3",
    "qwen3p8-max",
})

# USD per 1M tokens: (input, cache, output).
RATES = {
    "deepseek-v4p1-flash-1214": (0.15, 0.003, 0.60),
    "deepseek-v4p1-flash-1017": (0.30, 0.006, 1.20),
    "deepseek-v4p1-flash-1017-ultrafast": (1.20, 0.024, 4.80),
    "glm-5p3": (1.40, 0.26, 4.40),
    "glm-5p3-fast": (2.10, 0.39, 6.60),
    "kimi-k3": (3.00, 0.30, 15.00),
    "kimi-k3p1-pro": (5.00, 0.50, 25.00),
    "kimi-k3p1-pro-ultrafast": (5.00, 0.50, 25.00),
    "minimax-m3": (0.30, 0.06, 1.20),
    "qwen3p8-max": (2.00, 0.25, 6.00),
}


def _truncate(text: Any) -> str:
    text = "" if text is None else str(text)
    return text if len(text) <= MAX_CONTEXT_CHARS else text[:MAX_CONTEXT_CHARS]


def _is_known_auto_model(model: str | None) -> bool:
    if not model:
        return False
    return model in KNOWN_AUTO_MODELS or model.rsplit("/", 1)[-1] in KNOWN_AUTO_MODELS


def _rates_for(model: str | None) -> tuple[float, float, float] | None:
    if not model:
        return None
    rates = RATES.get(model)
    if rates is not None:
        return rates
    return RATES.get(model.rsplit("/", 1)[-1])


def _cached_tokens(usage: dict[str, Any]) -> float:
    details = usage.get("prompt_tokens_details")
    if isinstance(details, dict):
        cached = details.get("cached_tokens")
        if isinstance(cached, (int, float)) and not isinstance(cached, bool):
            return float(cached)
    cached = usage.get("cached_tokens")
    if isinstance(cached, (int, float)) and not isinstance(cached, bool):
        return float(cached)
    return 0.0


def _estimate_usd(rate_key: str | None, usage: dict[str, Any]) -> float | None:
    rates = _rates_for(rate_key)
    if rates is None:
        return None
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if not isinstance(prompt, (int, float)) or isinstance(prompt, bool):
        return None
    if not isinstance(completion, (int, float)) or isinstance(completion, bool):
        return None
    cached = _cached_tokens(usage)
    if cached < 0:
        cached = 0.0
    cached = min(cached, float(prompt))
    uncached = float(prompt) - cached
    input_rate, cache_rate, output_rate = rates
    return (
        uncached * input_rate
        + cached * cache_rate
        + float(completion) * output_rate
    ) / 1_000_000


def _apply_usage(
    record: dict[str, Any],
    rate_key: str | None,
    usage: Any,
    finish_reason: str | None,
) -> None:
    if finish_reason in {"cancelled", "canceled"}:
        return
    if not isinstance(usage, dict):
        return
    cost = usage.get("cost")
    if isinstance(cost, (int, float)) and not isinstance(cost, bool):
        cost = float(cost)
        if math.isfinite(cost) and cost >= 0:
            record["usd"] = cost
            record["cost_source"] = "reported"
            return
    estimate = _estimate_usd(rate_key, usage)
    if estimate is not None and math.isfinite(estimate) and estimate >= 0:
        record["usd"] = estimate
        record["cost_source"] = "estimate"


async def suggest(
    client: httpx.AsyncClient,
    mode: str,
    context: str,
    index: int,
    record: dict,
    edit_format: str = "unified",
    model_override: str | None = None,
    on_content: Callable[[str], None] | None = None,
) -> str:
    start = time.monotonic()
    requested = (model_override or RACE_MODEL) if mode == "race" else AUTO_MODEL
    record.update(
        route=mode,
        model_sent=requested,
        model_used=None,
        usd=MAX_REQUEST_USD,
        cost_source="reserved",
        seconds=0.0,
        reason="",
    )

    system, hints = (
        (BLOCK_SYSTEM, BLOCK_HINTS) if edit_format == "blocks" else (SYSTEM, HINTS)
    )
    hint = hints[index % len(hints)]
    diverse = mode == "race" and edit_format == "blocks" and LANE_STRATEGIES
    if diverse:
        hint = f"{hint} Approach: {LANE_STRATEGIES[index % len(LANE_STRATEGIES)]}"
    payload = {
        "model": requested,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"{_truncate(context)}\n\nHint: {hint}"},
        ],
        "max_tokens": 1800,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if diverse and LANE_TEMPERATURES:
        payload["temperature"] = LANE_TEMPERATURES[index % len(LANE_TEMPERATURES)]
    if mode == "race":
        if requested == KIMI_MODEL:
            payload["max_tokens"] = 4200
            payload["reasoning_effort"] = "low"
        elif requested in (RACE_MODEL, STANDARD_MODEL):
            payload["reasoning_effort"] = "none"

    headers = {"Accept": "text/event-stream"}
    if mode == "auto":
        headers["x-nexus-providers"] = "fireworks"

    out: list[str] = []
    finish_reason: str | None = None
    usage: Any = None
    served: str | None = None
    violation = False
    done = False

    try:
        async with client.stream(
            "POST", "chat/completions", json=payload, headers=headers
        ) as response:
            if response.status_code >= 400:
                record["reason"] = f"http {response.status_code}"
                return ""

            async for line in response.aiter_lines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    done = True
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if not isinstance(chunk, dict):
                    continue

                if chunk.get("model"):
                    served = chunk["model"]
                    record["model_used"] = served
                    if mode == "auto" and not _is_known_auto_model(served):
                        violation = True
                if chunk.get("usage") is not None:
                    usage = chunk["usage"]

                choices = chunk.get("choices")
                if not isinstance(choices, list) or not choices:
                    continue
                choice = choices[0]
                if not isinstance(choice, dict):
                    continue
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                delta = choice.get("delta")
                if isinstance(delta, dict):
                    content = delta.get("content")
                    if (
                        isinstance(content, str)
                        and content
                        and (mode != "auto" or _is_known_auto_model(served))
                    ):
                        out.append(content)
                        if on_content is not None:
                            on_content(content)

        rate_key = requested if mode == "race" else served
        _apply_usage(record, rate_key, usage, finish_reason)

        if mode == "auto" and (
            violation
            or not _is_known_auto_model(served)
            or finish_reason == "closed"
        ):
            record["reason"] = "Auto routing violation"
            return ""

        if finish_reason == "length":
            record["reason"] = "length"
            return ""

        if not done and finish_reason is None:
            record["reason"] = "incomplete stream"
            return ""

        record["reason"] = finish_reason or ""
        return "".join(out)
    except httpx.TimeoutException:
        record["reason"] = "model timeout"
        return ""
    except Exception as exc:  # noqa: BLE001
        record["reason"] = type(exc).__name__
        return ""
    finally:
        record["seconds"] = round(time.monotonic() - start, 3)
