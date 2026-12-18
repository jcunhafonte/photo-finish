import argparse
import ast
import asyncio
import copy
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

import httpx

import models
from sandbox import (
    apply_blocks,
    apply_patch,
    parse_blocks,
    patch_text,
    pytest_run,
    safe_source,
    solution_copy,
    validate_candidate,
)

BUDGET, MODEL_TIMEOUT, DIAG, TB = 45000, 120.0, 2000, 12000
RETRY_EDIT_MAX, RETRY_ATTEMPTS_MAX = 900, 4
WAVE_GRACE = 5.0
FAILURE_PRIORITY = ("infra", "timeout", "wrong_fix", "bad_edit")

# Snippets match the buffer so long SEARCH blocks still show their REPLACE part.
CODE_SNIPPET_MAX, CODE_BUFFER_MAX, CODE_EVENT_MAX, CODE_THROTTLE = 2048, 2048, 40, 0.1


def _clean_code(text):
    return "".join(
        ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C"
    )


def _code_start(text, sources):
    for m in re.finditer(r"(?m)^FILE:[ \t]*(\S+)[ \t]*$", text):
        if m.group(1) not in sources:
            continue
        rest = text[m.end():]
        if not rest.startswith("\n"):
            continue
        rest = rest[1:]
        for line in rest.split("\n")[:-1]:
            stripped = line.rstrip("\r")
            if stripped == "<<<<<<< SEARCH":
                return m.start()
            if stripped.strip():
                break
    return -1


def _block_text(text):
    out = []
    for i, line in enumerate(text.split("\n")):
        if i > 0 and line.startswith("FILE:"):
            break
        out.append(line)
        if line.rstrip() == ">>>>>>> REPLACE":
            break
    return "\n".join(out)


def _hypothesis(blocks, sources):
    added = []
    for b in blocks:
        added.extend(b.replacement)
    text = "\n".join(added)
    if "IndexError" in text and "< 0" in text:
        return "Guard negative index"
    for b in blocks:
        if b.path in sources:
            return f"Update {Path(b.path).name}"
    return "Update source"


class _CodeStream:
    def __init__(self, sources, emit_code):
        self.sources = sources
        self.emit_code = emit_code
        self.buf = ""
        self.started = False
        self.last_emit = 0.0
        self.last_text = None
        self.count = 0

    def feed(self, chunk, now):
        if not chunk:
            return
        self.buf += chunk
        if len(self.buf) > CODE_BUFFER_MAX:
            self.buf = self.buf[:CODE_BUFFER_MAX]
        if not self.started:
            start = _code_start(self.buf, self.sources)
            if start < 0:
                return
            self.started = True
            self.buf = self.buf[start:]
        self._emit(now, final=False, hypothesis=None)

    def finish(self, now, hypothesis):
        self._emit(now, final=True, hypothesis=hypothesis)

    def _emit(self, now, final, hypothesis):
        if not self.started:
            return
        if final:
            if self.count >= CODE_EVENT_MAX:
                return
        else:
            if self.count >= CODE_EVENT_MAX - 1:
                return
            if (now - self.last_emit) < CODE_THROTTLE:
                return
        text = _clean_code(_block_text(self.buf))
        if len(text) > CODE_SNIPPET_MAX:
            text = text[:CODE_SNIPPET_MAX]
        if not text:
            return
        if text == self.last_text and not (final and hypothesis):
            return
        self.last_text = text
        self.last_emit = now
        self.count += 1
        self.emit_code(text, now, final, hypothesis)

def cap(s, n=DIAG): s = str(s); return s if len(s) <= n else s[:n] + "\n...[truncated]"

def trim_tb(out):
    m = re.search(r'(?m)^=+ FAILURES =+\s*$', out)
    s = out[m.end():] if m else out
    m = re.search(r'(?m)^=+ short test summary info =+\s*$', s)
    if m: s = s[:m.start()]
    return s.strip()[-TB:]

def _repro_excerpt(out):
    canonical = "Failed: DID NOT RAISE <class 'IndexError'>"
    pat = re.compile(r"^E? +" + re.escape(canonical) + r"$")
    for line in out.splitlines():
        if pat.match(line):
            return canonical
    return None

def safe_test_file(root, rel):
    root = Path(root).resolve()
    raw = root / rel
    cur = raw
    while True:
        if cur.is_symlink():
            raise ValueError(f"test path contains symlink: {rel}")
        if cur == root or cur.parent == cur:
            break
        cur = cur.parent
    p = raw.resolve()
    if p != root and root not in p.parents:
        raise ValueError(f"test path escapes root: {rel}")
    if not p.is_file():
        raise ValueError(f"test path is not a regular file: {rel}")
    return p

def test_method(root, node):
    rel = node.split("::", 1)[0]
    try:
        p = safe_test_file(root, rel); text = p.read_text(errors="replace"); tree = ast.parse(text)
    except Exception:  # noqa: BLE001
        return ""
    name = node.split("::")[-1].split("[", 1)[0]
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return ast.get_source_segment(text, n) or ""
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return ast.get_source_segment(text, n) or ""
    return ""

def context(root, node, out, sources):
    parts = [f"FAILING TEST: {node}", "REPRO TRACEBACK:\n" + trim_tb(out)]
    m = test_method(root, node)
    if m: parts.append("FAILING TEST METHOD:\n" + m)
    for rel in sorted(sources):
        try:
            p = safe_source(root, rel); parts.append(f"SOURCE {rel}:\n" + p.read_text(errors="replace"))
        except Exception as e:  # noqa: BLE001
            parts.append(f"SOURCE {rel}: <unreadable: {e}>")
    return "\n\n".join(parts)[:BUDGET]

def repro_ok(rc, out, node):
    # pytest exits with rc=2 on collection errors, so check for them before the exit code.
    if re.search(r'(?m)^=+ ERRORS =+|^ERROR collecting|errors during collection', out): return False, "repro: collection error"
    if rc != 1: return False, f"repro: expected rc=1, got {rc}"
    if not any(line.startswith("FAILED ") and node in line for line in out.splitlines()): return False, "repro: missing named FAILED"
    return True, ""

def check_sources(root, sources):
    for rel in sorted(sources):
        try:
            p = safe_source(root, rel)
        except Exception as e:  # noqa: BLE001
            return f"setup: source {rel} rejected: {e}"
        if not p.is_file():
            return f"setup: source {rel} is not a regular file"
        try:
            if not p.read_text(errors="replace").strip():
                return f"setup: source {rel} is empty"
        except Exception as e:  # noqa: BLE001
            return f"setup: source {rel} unreadable: {e}"
    return None


def canonical(patch): return "\n".join(x.rstrip() for x in patch.splitlines() if not x.startswith("index "))

def passed_count(out): xs = re.findall(r'(\d+) passed', out); return int(xs[-1]) if xs else 0

def skipped_count(out):
    return sum(int(n) for n in re.findall(r'(\d+) (?:skipped|deselected|xfailed)\b', out))

def has_summary(out):
    return bool(re.search(r'\d+ (?:passed|failed|errors?|skipped)\b', out))

def bad_count(out):
    # pytest can exit 0 after failures if candidate code forces it; trust the summary line too.
    return sum(int(n) for n in re.findall(r'(\d+) (?:failed|errors?)\b', out))

def model_failure_class(reason: str | None) -> str:
    if reason == "model timeout":
        return "timeout"
    if reason in (None, "", "started", "stop", "length"):
        return "bad_edit"
    return "infra"

def test_failure_class(rc: int) -> str:
    if rc == 124:
        return "timeout"
    # pytest assertion failures and collection failures can both result from an edit.
    return "wrong_fix" if rc in (1, 2) else "infra"

def fail_lane(rec: dict, kind: str, reason: str) -> None:
    rec.update(failure_class=kind, reason=cap(reason))

def closest(recs):
    if not recs:
        return None
    return max(recs, key=lambda r: (r.get("progress", 0), -r.get("index", 0)))

async def lane(client, idx, root, args, ctx, sources, seen, lock, rec, rnd=1, emit=None):
    t0 = time.monotonic()
    status = "running"
    rec.update(index=idx, round=rnd, reason="started", usd=0.0)

    def emit_lane(st):
        nonlocal status
        status = st
        rec["status"] = st
        rec["progress"] = max(rec.get("progress", 0), {"target": 1, "suite": 2, "green": 3}.get(st, 0))
        if emit:
            payload = {"type": "lane", "mode": args.mode, "round": rnd, "index": idx,
                       "status": st, "seconds": time.monotonic() - t0,
                       "usd": float(rec.get("usd", 0) or 0), "reason": cap(rec.get("reason"), 160)}
            if rec.get("failure_class"):
                payload["failure_class"] = rec["failure_class"]
            if rec.get("diagnostic"):
                payload["diagnostic"] = rec["diagnostic"]
            if (
                args.mode == "race"
                and rec.get("diagnostic") == "duplicate_patch"
                and type(rec.get("duplicate_of")) is int
                and type(rec.get("duplicate_round")) is int
            ):
                payload["duplicate_of"] = rec["duplicate_of"]
                payload["duplicate_round"] = rec["duplicate_round"]
            emit(payload)

    def fail(kind, reason, diagnostic=None):
        fail_lane(rec, kind, reason)
        if diagnostic:
            rec["diagnostic"] = diagnostic
        emit_lane("red")

    def emit_code(text, now, final, hypothesis):
        if not emit:
            return
        payload = {"type": "lane_code", "mode": args.mode, "round": rnd, "index": idx,
                   "seconds": now - t0, "text": text}
        if final and hypothesis:
            payload["hypothesis"] = hypothesis
        emit(payload)

    emit_lane("running")
    blocks = getattr(args, "edit_format", "unified") == "blocks"
    stream = None
    try:
        kw = {}
        if blocks:
            kw["edit_format"] = "blocks"
        mo = getattr(args, "model_override", None)
        if mo:
            kw["model_override"] = mo
        if getattr(args, "stream_code", False) and emit and blocks and args.mode == "race":
            stream = _CodeStream(sources, emit_code)
            kw["on_content"] = lambda chunk: stream.feed(chunk, time.monotonic())
        suggestion = models.suggest(client, args.mode, ctx, idx, rec, **kw)
        raw = await asyncio.wait_for(suggestion, MODEL_TIMEOUT)
        if raw and args.mode == "race":
            rec["edit"] = cap(raw, RETRY_EDIT_MAX)
        if stream is not None:
            hyp = None
            if raw:
                try:
                    parsed = parse_blocks(raw, sources)
                except Exception:  # noqa: BLE001
                    parsed = None
                if parsed:
                    hyp = _hypothesis(parsed, sources)
            stream.finish(time.monotonic(), hyp)
            stream = None
        if float(rec.get("usd", 0) or 0) > models.MAX_REQUEST_USD:
            return fail("infra", "model cost exceeded MAX_REQUEST_USD")
        if not raw:
            reason = rec.get("reason")
            return fail(
                model_failure_class(reason),
                "model returned empty suggestion" if reason in (None, "", "started") else reason,
            )
        if not blocks:
            try:
                patch = patch_text(raw, sources)
            except ValueError as e:
                return fail("bad_edit", f"error: {type(e).__name__}: {e}", "patch_not_applied")
            key = canonical(patch)
            async with lock:
                if key in seen:
                    prior_round, prior_index = seen[key]
                    rec["duplicate_of"] = prior_index
                    rec["duplicate_round"] = prior_round
                    return fail("bad_edit", "duplicate patch", "duplicate_patch")
                seen[key] = (rnd, idx)
        with tempfile.TemporaryDirectory() as td:
            cand = Path(td) / "candidate"
            solution_copy(root, cand)
            if blocks:
                try:
                    key = apply_blocks(cand, raw, sources)
                except ValueError as e:
                    return fail("bad_edit", f"error: {type(e).__name__}: {e}", "patch_not_applied")
                async with lock:
                    if key in seen:
                        prior_round, prior_index = seen[key]
                        rec["duplicate_of"] = prior_index
                        rec["duplicate_round"] = prior_round
                        return fail("bad_edit", "duplicate patch", "duplicate_patch")
                    seen[key] = (rnd, idx)
                patch = raw if raw.endswith("\n") else raw + "\n"
            else:
                try:
                    apply_patch(cand, patch)
                except ValueError as e:
                    kind = "infra" if str(e) == "git apply timed out" else "bad_edit"
                    return fail(kind, f"error: {type(e).__name__}: {e}", "patch_not_applied")
            try:
                validate_candidate(root, cand, sources)
            except ValueError as e:
                return fail("bad_edit", f"error: {type(e).__name__}: {e}", "guard_rejected")
            emit_lane("target")
            rc, out = await pytest_run(cand, args.image, args.pythonpath, args.test)
            if rc != 0 or bad_count(out):
                return fail(test_failure_class(rc or 1), f"target: rc={rc}\n{out}", "target_failed")
            emit_lane("suite")
            rc, out = await pytest_run(cand, args.image, args.pythonpath, None)
            if rc != 0 or bad_count(out):
                return fail(test_failure_class(rc or 1), f"full: rc={rc}\n{out}", "suite_failed")
            n = passed_count(out)
            if n < args.min_passed:
                return fail("wrong_fix", f"full: passed={n} < min={args.min_passed}\n{out}", "suite_failed")
            ref = getattr(args, "reference", None)
            if ref is not None:
                try:
                    _, ref_out = await asyncio.shield(ref)
                except Exception:  # noqa: BLE001
                    ref_out = ""
                if has_summary(ref_out):
                    if skipped_count(out) > skipped_count(ref_out):
                        return fail("wrong_fix", f"full: more tests skipped than before the fix\n{out}", "suite_failed")
                    if n < passed_count(ref_out):
                        return fail("wrong_fix", f"full: fewer tests passed than before the fix\n{out}", "suite_failed")
            rec["passed_tests"] = n
        rec["reason"] = "green"; rec["green_at"] = time.monotonic()
        emit_lane("green")
        return idx, patch
    except asyncio.CancelledError:
        rec["reason"] = "cancelled"; emit_lane("cancelled"); raise
    except (httpx.TimeoutException, TimeoutError):
        return fail("timeout", "timeout")
    except Exception as e:  # noqa: BLE001
        return fail("infra", f"error: {type(e).__name__}: {e}")
    finally:
        if stream is not None:
            stream.finish(time.monotonic(), None)
        if status not in ("green", "red", "cancelled"):
            emit_lane("red")

async def race(client, root, args, ctx, sources, emit=None):
    seen, lock = {}, asyncio.Lock()
    max_rounds = max(1, min(3, getattr(args, "max_rounds", 2)))
    attempts = max(1, min(8, getattr(args, "attempts", 8)))
    recs, winner, patch = [], None, None
    prior = None
    for rnd in range(1, max_rounds + 1):
        rargs = copy.copy(args)
        if rnd > 1:
            rargs.model_override = models.KIMI_MODEL
        elif getattr(args, "initial_model", None):
            rargs.model_override = args.initial_model
        rctx = ctx
        if prior:
            room = max(0, BUDGET - len(prior) - 2)
            rctx = ctx[:room] + "\n\nPRIOR ATTEMPT FAILED: " + prior
        round_recs = [{"index": i, "round": rnd, "reason": "pending", "usd": 0.0} for i in range(attempts)]
        recs.extend(round_recs)
        round_start = time.monotonic()
        sem = getattr(args, "lane_semaphore", None)
        def start(i, rargs=rargs, rctx=rctx, rnd=rnd, sem=sem, round_recs=round_recs):
            if sem is not None:
                async def queued():
                    async with sem:
                        return await lane(client, i, root, rargs, rctx, sources, seen, lock, round_recs[i], rnd, emit)
                return asyncio.create_task(queued())
            return asyncio.create_task(lane(client, i, root, rargs, rctx, sources, seen, lock, round_recs[i], rnd, emit))
        # With a first wave, the other lanes start once every first-wave lane failed or the grace period ends.
        wave = attempts if rnd > 1 else max(1, min(attempts, getattr(args, "first_wave", None) or attempts))
        tasks = [start(i) for i in range(wave)]
        task_index = {t: i for i, t in enumerate(tasks)}
        pending = set(tasks)
        held = list(range(wave, attempts))
        try:
            while pending and winner is None:
                timeout = max(0.0, round_start + WAVE_GRACE - time.monotonic()) if held else None
                done, pending = await asyncio.wait(pending, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
                for t in sorted(done, key=lambda t: task_index[t]):
                    try: res = t.result()
                    except asyncio.CancelledError: res = None
                    except Exception: res = None  # noqa: BLE001
                    if res: winner, patch = res; break
                timed_out = time.monotonic() >= round_start + WAVE_GRACE
                if held and winner is None and (not pending or timed_out):
                    for i in held:
                        t = start(i); task_index[t] = i; pending.add(t)
                    held = []
        finally:
            for t in pending: t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        for r in round_recs:
            if r.get("reason") == "pending":
                r["reason"] = "cancelled"
                if sem is not None:
                    r["status"] = "cancelled"
                    if emit:
                        emit({"type": "lane", "mode": args.mode, "round": rnd, "index": r["index"],
                              "status": "cancelled", "seconds": time.monotonic() - round_start,
                              "usd": float(r.get("usd", 0) or 0)})
        edits = {r["index"]: r.pop("edit", None) for r in round_recs}
        if winner is not None:
            break
        cap_usd = getattr(args, "max_usd", None)
        if cap_usd is not None and rnd < max_rounds and sum(float(r.get("usd", 0) or 0) for r in recs) >= cap_usd:
            for r in round_recs:
                r["budget_stop"] = True
            break
        prior = retry_note(round_recs, edits)
    return winner, patch, recs


def retry_note(round_recs, edits):
    """Tell the next round which distinct edits failed and why, so it tries something else."""
    tried, seen_edits = [], set()
    for r in sorted(round_recs, key=lambda r: (-r.get("progress", 0), r.get("index", 0))):
        edit = edits.get(r.get("index"))
        if not edit or r.get("diagnostic") == "duplicate_patch" or edit in seen_edits:
            continue
        seen_edits.add(edit)
        why = cap(r.get("reason"), 400)
        tried.append(f"Attempt {len(tried) + 1} [{r.get('failure_class', 'unclassified')}] failed with: {why}\nEdit tried:\n{edit}")
        if len(tried) >= RETRY_ATTEMPTS_MAX:
            break
    if not tried:
        c = closest(round_recs)
        return f"lane {c['index']} [{c.get('failure_class', 'unclassified')}]: {c.get('reason')}" if c else None
    return ("These edits were already tried and did not make the suite green. "
            "Do not repeat them; find a different fix.\n\n" + "\n\n".join(tried))

async def auto(client, root, args, ctx, sources, emit=None):
    seen, lock = {}, asyncio.Lock()
    recs = []
    for i in range(8):
        rec = {"index": i, "round": 1, "reason": "pending", "usd": 0.0}; recs.append(rec)
        res = await lane(client, i, root, args, ctx, sources, seen, lock, rec, 1, emit)
        if res: return res[0], res[1], recs
    return None, None, recs

async def run_repair(args, emit=None):
    start, failure, winner, patch, lanes = time.monotonic(), None, None, None, []
    failure_class, winning_round = None, None
    try:
        root, sources = Path(args.root).resolve(), set(args.source)
        with tempfile.TemporaryDirectory() as td:
            repro = Path(td) / "repro"; solution_copy(root, repro)
            if emit: emit({"type": "stage", "stage": "reproduce"})
            rc, out = await pytest_run(repro, args.image, args.pythonpath, args.test)
            ok, why = repro_ok(rc, out, args.test)
            if not ok:
                if emit: emit({"type": "stage", "stage": "failed"})
                failure = cap(why + "\n" + out)
                failure_class = "timeout" if rc == 124 else "infra"
            else:
                bad = check_sources(root, sources)
                if bad:
                    failure, failure_class = bad, "infra"
                else:
                    ctx = context(root, args.test, out, sources); key = os.environ.get("FIREWORKS_NEXUS_API_KEY")
                    if not key:
                        failure, failure_class = "setup: FIREWORKS_NEXUS_API_KEY not set", "infra"
                    else:
                        if emit:
                            stage = {"type": "stage", "stage": "ready"}
                            if args.mode == "race" and getattr(args, "stream_code", False):
                                excerpt = _repro_excerpt(out)
                                if excerpt:
                                    stage["excerpt"] = excerpt
                            emit(stage)
                        async with httpx.AsyncClient(
                            base_url="https://api.fireworks.ai/inference/v1/",
                            headers={"Authorization": f"Bearer {key}"},
                            timeout=httpx.Timeout(MODEL_TIMEOUT, connect=10.0),
                        ) as client:
                            # The broken repo's full suite, run once beside the models: a fix must not pass fewer or skip more.
                            args.reference = asyncio.ensure_future(pytest_run(repro, args.image, args.pythonpath, None))
                            try:
                                if args.mode == "race": winner, patch, lanes = await race(client, root, args, ctx, sources, emit)
                                else: winner, patch, lanes = await auto(client, root, args, ctx, sources, emit)
                            finally:
                                args.reference.cancel()
                                await asyncio.gather(args.reference, return_exceptions=True)
                                del args.reference
                        if winner is None:
                            summary = "; ".join(
                                f"lane {r['index']} [{r.get('failure_class', 'unclassified')}]: "
                                f"{cap(r.get('reason'), 160)}" for r in lanes
                            )
                            failure = cap("no green candidate; " + summary)
                            if any(r.get("budget_stop") for r in lanes):
                                failure = cap(failure + f"; no retry round: spend cap ${args.max_usd:.2f} reached")
                            classes = {r.get("failure_class") for r in lanes}
                            failure_class = next((c for c in FAILURE_PRIORITY if c in classes), "infra")
                            c = closest(lanes)
                            if c:
                                failure = cap(failure + f"\nclosest: lane {c['index']} round {c.get('round')} "
                                              f"[{c.get('failure_class', 'unclassified')}]: {cap(c.get('reason'), 200)}")
    except Exception as e:  # noqa: BLE001
        winner, patch = None, None
        failure = cap(f"setup: {type(e).__name__}: {e}")
        failure_class = "timeout" if isinstance(e, (asyncio.TimeoutError, httpx.TimeoutException, TimeoutError)) else "infra"
    elapsed = time.monotonic() - start
    if winner is not None:
        wr = next((r for r in reversed(lanes) if r.get("index") == winner and "green_at" in r), None)
        winning_round = wr.get("round") if wr else None
        seconds = (wr["green_at"] - start) if wr else elapsed
    else:
        seconds = elapsed
    result = {
        "mode": args.mode, "fixed": winner is not None, "seconds": seconds, "elapsed": elapsed,
        "winner": winner, "winning_round": winning_round, "lanes": lanes,
        "usd_total": sum(float(r.get("usd", 0) or 0) for r in lanes),
        "failure": failure, "failure_class": failure_class,
    }
    if winner is not None:
        result["patch"] = patch
        if wr is not None and "passed_tests" in wr:
            result["passed_tests"] = wr["passed_tests"]
    return result


def no_fix_hint(result):
    f = (result.get("failure") or "").lower()
    if "fireworks_nexus_api_key not set" in f:
        return "No fix: FIREWORKS_NEXUS_API_KEY is not set. Export a valid API key and retry."
    if "docker" in f:
        return "No fix: Docker is unavailable. Start Docker (or its daemon) and retry."
    if "repro: expected rc=1, got 0" in f:
        return "No fix: the target test already passes, so there is nothing to repair."
    if "repro: collection error" in f or "errors during collection" in f:
        return "No fix: the test could not be collected. Fix the collection error and retry."
    if "repro: missing named failed" in f:
        return "No fix: the named test did not fail as expected. Check the test id and retry."
    return "No fix: no candidate passed. See the JSON result for per-lane details."


async def main():
    if len(sys.argv) > 1 and sys.argv[1] == "watch":
        import watch
        await watch.main(sys.argv[2:])
        return
    ap = argparse.ArgumentParser(
        description="Repair a failing pytest test by racing model-generated patches in a sandbox.",
        epilog="Example: python photo_finish.py --root . --test tests/test_x.py::test_y "
               "--source pkg/mod.py --output result.json  |  watch: python photo_finish.py watch --root .",
    )
    ap.add_argument("--root", required=True, help="repository root to repair")
    ap.add_argument("--test", required=True, help="pytest node id, e.g. tests/test_x.py::test_y")
    ap.add_argument("--source", action="append", default=[], help="source file to include (repeatable)")
    ap.add_argument("--image", default="photo-finish-pytest:local", help="docker image used to run pytest")
    ap.add_argument("--pythonpath", default=".", help="PYTHONPATH inside the sandbox")
    ap.add_argument("--mode", choices=("race", "auto"), default="race", help="race parallel lanes or run sequentially")
    ap.add_argument("--edit-format", choices=("unified", "blocks"), default="blocks", help="model edit output format")
    ap.add_argument("--max-rounds", type=int, choices=(1, 2, 3), default=2, help="race rounds before giving up")
    ap.add_argument("--output", required=True, help="path to write the JSON result")
    ap.add_argument("--first-wave", type=int, choices=range(1, 9), metavar="N", default=None,
                    help="start N lanes; add the rest only if all of them fail or after 5 s (cheaper on easy bugs)")
    ap.add_argument("--max-usd", type=float, default=None,
                    help="do not start a retry round once modeled spend reaches this (USD)")
    ap.add_argument("--min-passed", type=int, default=1, help="minimum passing tests required in the full suite")
    args = ap.parse_args()
    result = await run_repair(args)
    Path(args.output).write_text(json.dumps(result, indent=2))
    if result.get("fixed"):
        sys.stdout.write(result["patch"])
    else:
        sys.stderr.write(no_fix_hint(result) + "\n")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
