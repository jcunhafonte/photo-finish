"""Round-1 reliability on the live Boltons mutations: uniform lanes vs per-lane approaches.

Usage: python eval/reliability.py --fixture ~/Projects/photo-finish-fixtures/boltons-clean --runs 5 --output out.json
"""
import argparse
import asyncio
import json
import statistics
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import models
from live_demo_fixture import BOLTONS_MUTATIONS, prepare_heat
from photo_finish import run_repair

DIVERSE = (models.LANE_STRATEGIES, models.LANE_TEMPERATURES)


def _variant(name):
    models.LANE_STRATEGIES, models.LANE_TEMPERATURES = DIVERSE if name == "diverse" else ((), ())


def _record(variant, label, run, result):
    lanes = [r for r in result["lanes"] if r.get("round") == 1]
    return {
        "variant": variant, "mutation": label, "run": run, "fixed": result["fixed"],
        "seconds": round(result["seconds"], 3), "usd_total": round(result["usd_total"], 6),
        "diagnostics": dict(Counter(r.get("diagnostic") or r.get("status") or r.get("reason") for r in lanes)),
    }


def summarize(records):
    out = {}
    for variant in ("uniform", "diverse"):
        rs = [r for r in records if r["variant"] == variant]
        if not rs:
            continue
        won = [r["seconds"] for r in rs if r["fixed"]]
        dup = sum(r["diagnostics"].get("duplicate_patch", 0) for r in rs)
        out[variant] = {
            "runs": len(rs), "fixed": sum(r["fixed"] for r in rs),
            "median_seconds_fixed": round(statistics.median(won), 3) if won else None,
            "duplicate_lanes": dup, "usd_total": round(sum(r["usd_total"] for r in rs), 4),
        }
    return out


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", required=True)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    settings = argparse.Namespace(boltons_fixture=a.fixture, image="photo-finish-pytest:local", max_rounds=1)
    records = []
    with tempfile.TemporaryDirectory() as td:
        for m_index, mutation in enumerate(BOLTONS_MUTATIONS):
            prepared = await prepare_heat(str(Path(td) / str(m_index)), mutation, settings)
            if prepared is None:
                print(f"skip {mutation.label}: did not reproduce", flush=True)
                continue
            heat, _ = prepared
            for run in range(a.runs):
                for variant in ("uniform", "diverse") if run % 2 == 0 else ("diverse", "uniform"):
                    _variant(variant)
                    args = argparse.Namespace(
                        root=heat.root, test=heat.test, source=list(heat.source), pythonpath=".",
                        image=heat.image, min_passed=heat.min_passed, mode="race", edit_format="blocks",
                        attempts=8, max_rounds=1,
                    )
                    rec = _record(variant, mutation.label, run, await run_repair(args))
                    records.append(rec)
                    print(json.dumps(rec), flush=True)
                    Path(a.output).write_text(json.dumps({"records": records, "summary": summarize(records)}, indent=1))
    _variant("diverse")
    print(json.dumps(summarize(records), indent=1))


if __name__ == "__main__":
    asyncio.run(main())
