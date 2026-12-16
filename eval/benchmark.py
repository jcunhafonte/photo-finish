import argparse
import asyncio
import json
import math
import shutil
import statistics
import tempfile
from argparse import Namespace
from pathlib import Path

import models
from photo_finish import run_repair
from sandbox import apply_blocks, pytest_run, solution_copy, validate_candidate

ARMS = (
    ("auto-alone", "auto", 8, 1, None),
    ("auto-photo-finish", "race", 8, 2, None),
    ("ultrafast-one", "race", 1, 1, None),
    ("standard-eight", "race", 8, 1, models.STANDARD_MODEL),
)

RACE_EIGHT = ("race-eight", "race", 8, 2, None)

ARM_CHOICES = {arm[0]: arm for arm in ARMS + (RACE_EIGHT,)}


def _arm_args(fixture, mode, n, k, model):
    return Namespace(
        root=fixture["root"],
        test=fixture["node"],
        source=[fixture["source"]],
        pythonpath=fixture["pythonpath"],
        min_passed=fixture["min_passed"],
        image="photo-finish-pytest:local",
        edit_format="blocks",
        mode=mode,
        attempts=n,
        max_rounds=k,
        initial_model=model,
    )


def _base_record(name, fixture, result):
    return {
        "arm": name,
        "fixture": fixture["id"],
        "fixed": result["fixed"],
        "seconds": result["seconds"],
        "usd_total": result["usd_total"],
        "failure": result["failure"],
        "failure_class": result["failure_class"],
        "lanes": result["lanes"],
        "hidden": None,
        "infra": False,
        "winner_mode": None,
        "winner_model": None,
    }


async def _score_hidden(fixture, args, result, record):
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "scratch"
        solution_copy(Path(fixture["root"]), scratch)
        apply_blocks(scratch, result["patch"], {fixture["source"]})
        validate_candidate(Path(fixture["root"]), scratch, {fixture["source"]})
        shutil.copy(fixture["holdout"], scratch / "tests" / "test_holdout.py")
        node = "tests/test_holdout.py::test_holdout"
        rc, out = await pytest_run(
            scratch,
            args.image,
            args.pythonpath,
            node,
        )
        if rc == 0 and "1 passed" in out:
            record["hidden"] = True
        elif rc == 1 and f"FAILED {node}" in out:
            record["hidden"] = False
        else:
            record["hidden"] = None
            record["infra"] = True


async def _run_auto_photo_finish(fixture, arm):
    name, _, n, k, model = arm
    auto_args = _arm_args(fixture, "auto", n, 1, model)
    race_args = _arm_args(fixture, "race", n, k, model)

    completions = []

    async def run_one(mode, args):
        result = await run_repair(args)
        completions.append((mode, args, result))

    # Let both finish so cost accounting is complete; the first fixed
    # completion in completion order is the winner.
    await asyncio.gather(
        run_one("auto", auto_args),
        run_one("race", race_args),
    )

    lanes = []
    usd_total = 0.0
    for mode, _, result in completions:
        usd_total += result["usd_total"]
        for lane in result["lanes"] or []:
            lanes.append({**lane, "mode": mode})

    winner = next(
        (
            (mode, args, result)
            for mode, args, result in completions
            if result["fixed"]
        ),
        None,
    )
    if winner is None:
        record = _base_record(name, fixture, completions[0][2])
        record["usd_total"] = usd_total
        record["lanes"] = lanes
        return record

    winner_mode, winner_args, winner_result = winner
    record = _base_record(name, fixture, winner_result)
    record["usd_total"] = usd_total
    record["lanes"] = lanes
    record["winner_mode"] = winner_mode
    record["winner_model"] = winner_args.initial_model
    await _score_hidden(fixture, winner_args, winner_result, record)
    return record


async def run_arm(fixture, arm):
    """Run a single benchmark arm against a fixture.

    Returns a record with visible and hidden status. The patch is
    intentionally omitted from the output.
    """
    name, mode, n, k, model = arm
    if name == "auto-photo-finish":
        return await _run_auto_photo_finish(fixture, arm)

    args = _arm_args(fixture, mode, n, k, model)
    result = await run_repair(args)
    record = _base_record(name, fixture, result)
    if not result["fixed"]:
        return record

    await _score_hidden(fixture, args, result, record)
    return record


CAP_USD = 80.0
RESERVE_USD = 41 * models.MAX_REQUEST_USD + 1
ARM_RESERVE_USD = 24 * models.MAX_REQUEST_USD + 1


def _p90(values):
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil(0.9 * len(ordered))
    return ordered[max(0, rank - 1)]


def _cost_sums(recs):
    sums = {"reported": 0.0, "estimated": 0.0, "reserved": 0.0}
    for rec in recs:
        for lane in rec.get("lanes") or []:
            source = lane.get("cost_source")
            if source == "estimate":
                source = "estimated"
            if source in sums:
                sums[source] += lane.get("usd", 0.0)
    return sums


def _aggregate(records):
    by_arm = {}
    for rec in records:
        by_arm.setdefault(rec["arm"], []).append(rec)
    summary = {}
    for name, recs in by_arm.items():
        fixed = [r for r in recs if r["fixed"]]
        confirmed = [r for r in fixed if r["hidden"] is True]
        hidden_fail = [r for r in fixed if r["hidden"] is False]
        secs = [r["seconds"] for r in confirmed]
        usd = sum(r["usd_total"] for r in recs)
        costs = _cost_sums(recs)
        summary[name] = {
            "cases": len(recs),
            "fixed_visible": len(fixed),
            "confirmed_hidden": len(confirmed),
            "hidden_failures": len(hidden_fail),
            "median_seconds": statistics.median(secs) if secs else None,
            "p90_seconds": _p90(secs),
            "usd_total": usd,
            "usd_reported": costs["reported"],
            "usd_estimated": costs["estimated"],
            "usd_reserved": costs["reserved"],
            "usd_per_confirmed_fix": (usd / len(confirmed)) if confirmed else None,
        }
    return summary


async def _run(args, out):
    workspace = Path(args.workspace)
    fixtures = json.loads((workspace / "fixtures.json").read_text())
    if not fixtures:
        raise SystemExit(
            f"no fixtures found in {workspace / 'fixtures.json'}; "
            "add at least one fixture before running the benchmark"
        )
    selected = getattr(args, "arms", None)
    arms = [ARM_CHOICES[name] for name in selected] if selected else list(ARMS)
    ledger = args.ledger_start
    records = []
    stopped = False
    for idx, fixture in enumerate(fixtures):
        if ledger + RESERVE_USD >= CAP_USD:
            print(f"cap reached before {fixture['id']}; stopping", flush=True)
            break
        offset = idx % len(arms)
        for arm in (arms[offset:] + arms[:offset]):
            if ledger + ARM_RESERVE_USD >= CAP_USD:
                print(
                    f"cap reached before {fixture['id']} {arm[0]}; stopping",
                    flush=True,
                )
                stopped = True
                break
            rec = await run_arm(fixture, arm)
            ledger += rec["usd_total"]
            records.append(rec)
            out.write(json.dumps(rec) + "\n")
            out.flush()
            status = "fixed" if rec["fixed"] else "unfixed"
            print(
                f"[{idx + 1}/{len(fixtures)}] {fixture['id']} {arm[0]} "
                f"{status} hidden={rec['hidden']} ${rec['usd_total']:.2f} "
                f"ledger=${ledger:.2f}",
                flush=True,
            )
        if stopped:
            break
    summary = _aggregate(records)
    results_path = Path(args.output).parent / "results.json"
    results_path.write_text(json.dumps(summary, indent=2))
    for name, s in summary.items():
        print(
            f"{name}: fixed={s['fixed_visible']} "
            f"confirmed={s['confirmed_hidden']} "
            f"hidden_fail={s['hidden_failures']} usd=${s['usd_total']:.2f}",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--ledger-start", type=float, required=True)
    parser.add_argument(
        "--arms",
        nargs="+",
        choices=list(ARM_CHOICES),
        default=None,
    )
    args = parser.parse_args()
    if not 0 <= args.ledger_start < CAP_USD:
        parser.error("--ledger-start must be >= 0 and < 80")
    with open(args.output, "x", encoding="utf-8") as out:
        asyncio.run(_run(args, out))


if __name__ == "__main__":
    main()
