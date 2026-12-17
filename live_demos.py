import asyncio
import random
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import anyio

from live_demo_fixture import MUTATIONS, prepare_heat


async def stream(mode, settings, run_mode, fixture="toy"):
    start = time.monotonic()
    count = 4 if mode == "stadium" else 1

    if fixture == "boltons":
        from live_demo_fixture import BOLTONS_MUTATIONS

        mutations = BOLTONS_MUTATIONS
    else:
        mutations = MUTATIONS
    candidates = random.sample(mutations, len(mutations))

    lane_limit = 32 if mode == "stadium" else 8

    yield {
        "type": "demo_start",
        "mode": mode,
        "count": count,
        "fixture": fixture,
        "lane_limit": lane_limit,
    }

    with TemporaryDirectory() as tempdir:
        lane_semaphore = asyncio.Semaphore(lane_limit)

        heats = []
        attempt = 0
        for mutation in candidates:
            if len(heats) >= count:
                break
            prepared = await prepare_heat(
                Path(tempdir) / str(attempt), mutation, settings
            )
            attempt += 1
            if prepared is None:
                continue
            namespace, red_event = prepared
            namespace.lane_semaphore = lane_semaphore
            heats.append((namespace, red_event))

        n = len(heats)

        for i, (_namespace, red_event) in enumerate(heats):
            yield {
                "type": "sabotage",
                "heat": i,
                **red_event,
                "timeline_ms": int((time.monotonic() - start) * 1000),
            }

        queue = asyncio.Queue()
        tasks = [
            asyncio.create_task(_run_heat(i, namespace, run_mode, queue, with_auto=mode == "breakit"))
            for i, (namespace, _red_event) in enumerate(heats)
        ]

        results = []
        try:
            remaining = len(tasks)
            while remaining > 0:
                event = await queue.get()
                if event.get("type") == "_heat_done":
                    remaining -= 1
                    results.append(event.get("result"))
                    continue
                event = dict(event)
                event["timeline_ms"] = int((time.monotonic() - start) * 1000)
                yield event

            verified = sum(
                1 for r in results if r is not None and r.get("fixed")
            )
            usd_total = sum((r or {}).get("usd_total", 0) for r in results)
            seconds = time.monotonic() - start
            yield {
                "type": "demo_end",
                "count": count,
                "prepared": n,
                "verified": verified,
                "seconds": seconds,
                "usd_total": usd_total,
            }
        finally:
            with anyio.CancelScope(shield=True):
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)


async def _run_heat(heat_index, namespace, run_mode, queue, with_auto=False):
    """Run one heat; Break it also races Nexus Auto beside it, like a normal run."""
    result = None
    local_queue = asyncio.Queue()
    modes = ("race", "auto") if with_auto else ("race",)
    tasks = [asyncio.create_task(run_mode(m, namespace, local_queue)) for m in modes]
    try:
        finished = 0
        while finished < len(tasks):
            event = await local_queue.get()
            if event is None:
                finished += 1
                continue
            event = dict(event)
            event["heat"] = heat_index
            await queue.put(event)
            if event.get("type") == "result" and event.get("mode", "race") == "race":
                result = event
    finally:
        with anyio.CancelScope(shield=True):
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        await queue.put({"type": "_heat_done", "result": result})
