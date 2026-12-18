"""Concurrency probe: N parallel tiny streaming requests to the Ultra-fast router.

Records HTTP status, time to first token and modeled cost per request. It does not
print or store the API key.

    python -m eval.probe --sizes 16 32 --output eval/probe.json
"""

import argparse
import asyncio
import json
import math
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

import models

PROMPT = "Reply with the single word: ready"


async def one(client: httpx.AsyncClient, model: str) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        "max_tokens": 8,
        "stream": True,
        "stream_options": {"include_usage": True},
        "reasoning_effort": "none",
    }
    start = time.monotonic()
    rec: dict = {"status": None, "ttft_s": None, "total_s": None, "usd": None}
    usage = None
    try:
        async with client.stream("POST", "chat/completions", json=payload) as resp:
            rec["status"] = resp.status_code
            async for line in resp.aiter_lines():
                if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                chunk = json.loads(line[5:])
                if chunk.get("usage"):
                    usage = chunk["usage"]
                choices = chunk.get("choices") or [{}]
                if rec["ttft_s"] is None and (choices[0].get("delta") or {}).get("content"):
                    rec["ttft_s"] = round(time.monotonic() - start, 3)
    except httpx.HTTPError as e:
        rec["error"] = type(e).__name__
    rec["total_s"] = round(time.monotonic() - start, 3)
    if usage:
        rec["usd"] = models._estimate_usd(model, usage)
    return rec


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[16, 32])
    ap.add_argument("--model", default=models.RACE_MODEL)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    key = os.environ["FIREWORKS_NEXUS_API_KEY"]
    result = {"date": datetime.now(UTC).isoformat(timespec="seconds"), "model": a.model, "bursts": []}
    async with httpx.AsyncClient(
        base_url="https://api.fireworks.ai/inference/v1/",
        headers={"Authorization": f"Bearer {key}"},
        timeout=30,
    ) as client:
        for n in a.sizes:
            recs = await asyncio.gather(*(one(client, a.model) for _ in range(n)))
            ttfts = [r["ttft_s"] for r in recs if r["ttft_s"] is not None]
            result["bursts"].append({
                "parallel": n,
                "http_200": sum(r["status"] == 200 for r in recs),
                "http_429": sum(r["status"] == 429 for r in recs),
                "p50_ttft_s": sorted(ttfts)[len(ttfts) // 2] if ttfts else None,
                "p95_ttft_s": p95(ttfts),
                "usd_modeled": round(sum(r["usd"] or 0 for r in recs), 6),
                "requests": recs,
            })
    Path(a.output).write_text(json.dumps(result, indent=1))
    for b in result["bursts"]:
        print({k: v for k, v in b.items() if k != "requests"})


if __name__ == "__main__":
    asyncio.run(main())
