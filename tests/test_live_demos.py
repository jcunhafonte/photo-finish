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


def test_live_breakit_races_auto_beside_the_race(monkeypatch):
    async def fake_prepare_heat(root, mutation, settings):
        return argparse.Namespace(), {"label": mutation.label}

    monkeypatch.setattr(live_demos, "prepare_heat", fake_prepare_heat)
    modes = []

    async def fake_run_mode(mode, settings, queue):
        modes.append(mode)
        if mode == "auto":
            await asyncio.sleep(0.01)
        await queue.put({"type": "result", "mode": mode, "fixed": mode == "race", "usd_total": 0.01})
        await queue.put(None)

    async def collect():
        return [e async for e in live_demos.stream("breakit", argparse.Namespace(), fake_run_mode)]

    events = asyncio.run(collect())
    assert sorted(modes) == ["auto", "race"]
    results = [e for e in events if e["type"] == "result"]
    assert {e["mode"] for e in results} == {"race", "auto"} and all(e["heat"] == 0 for e in results)
    end = events[-1]
    assert end["type"] == "demo_end" and end["verified"] == 1 and end["usd_total"] == pytest.approx(0.01)
    assert events.index(end) > max(events.index(e) for e in results)
