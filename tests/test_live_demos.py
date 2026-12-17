import argparse
import asyncio

import pytest

import live_demos


def test_live_demo_stadium(monkeypatch):
    settings = argparse.Namespace()

    async def fake_prepare_heat(root, mutation, settings):
        return argparse.Namespace(), {"label": mutation.label}

    monkeypatch.setattr(live_demos, "prepare_heat", fake_prepare_heat)

    seen_semaphores = []

    async def fake_run_mode(mode, settings, queue):
        seen_semaphores.append(settings.lane_semaphore)
        await queue.put({"type": "result", "fixed": True, "usd_total": 0.01})
        await queue.put(None)

    async def collect():
        events = []
        async for event in live_demos.stream("stadium", settings, fake_run_mode):
            events.append(event)
        sem = seen_semaphores[0]
        for _ in range(32):
            await asyncio.wait_for(sem.acquire(), timeout=1)
        assert sem.locked()
        for _ in range(32):
            sem.release()
        return events

    events = asyncio.run(collect())

    demo_start = next(e for e in events if e["type"] == "demo_start")
    assert demo_start["lane_limit"] == 32

    types = [e["type"] for e in events]
    sabotage_indices = [i for i, t in enumerate(types) if t == "sabotage"]
    result_indices = [i for i, t in enumerate(types) if t == "result"]

    assert len(sabotage_indices) == 4
    assert max(sabotage_indices) < min(result_indices)

    assert len(seen_semaphores) == 4
    assert all(s is seen_semaphores[0] for s in seen_semaphores)
    assert seen_semaphores[0] is not None

    demo_end = [e for e in events if e["type"] == "demo_end"][-1]
    assert demo_end["verified"] == 4
    assert demo_end["count"] == 4
    assert demo_end["usd_total"] == pytest.approx(0.04)
