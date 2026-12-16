import argparse, ast, asyncio, json, os, re, sys, tempfile, time
from pathlib import Path
import httpx, models
from sandbox import safe_source, patch_text, solution_copy, apply_patch, apply_blocks, pytest_run

BUDGET, MODEL_TIMEOUT, DIAG, TB = 45000, 120.0, 2000, 12000
FAILURE_PRIORITY = ("infra", "timeout", "wrong_fix", "bad_edit")

def cap(s, n=DIAG): s = str(s); return s if len(s) <= n else s[:n] + "\n...[truncated]"

def trim_tb(out):
    m = re.search(r'(?m)^=+ FAILURES =+\s*$', out)
    s = out[m.end():] if m else out
    m = re.search(r'(?m)^=+ short test summary info =+\s*$', s)
    if m: s = s[:m.start()]
    return s.strip()[-TB:]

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
    except Exception:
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
        except Exception as e:
            parts.append(f"SOURCE {rel}: <unreadable: {e}>")
    return "\n\n".join(parts)[:BUDGET]

def repro_ok(rc, out, node):
    if rc != 1: return False, f"repro: expected rc=1, got {rc}"
    if re.search(r'(?m)^=+ ERRORS =+|^ERROR collecting|errors during collection', out): return False, "repro: collection error"
    if not any(line.startswith("FAILED ") and node in line for line in out.splitlines()): return False, "repro: missing named FAILED"
    return True, ""

def check_sources(root, sources):
    for rel in sorted(sources):
        try:
            p = safe_source(root, rel)
        except Exception as e:
            return f"setup: source {rel} rejected: {e}"
        if not p.is_file():
            return f"setup: source {rel} is not a regular file"
        try:
            if not p.read_text(errors="replace").strip():
                return f"setup: source {rel} is empty"
        except Exception as e:
            return f"setup: source {rel} unreadable: {e}"
    return None


def canonical(patch): return "\n".join(x.rstrip() for x in patch.splitlines() if not x.startswith("index "))

def passed_count(out): xs = re.findall(r'(\d+) passed', out); return int(xs[-1]) if xs else 0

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

async def lane(client, idx, root, args, ctx, sources, seen, lock, rec):
    rec.update(index=idx, reason="started", usd=0.0)
    blocks = getattr(args, "edit_format", "unified") == "blocks"
    try:
        if blocks:
            suggestion = models.suggest(client, args.mode, ctx, idx, rec, edit_format="blocks")
        else:
            suggestion = models.suggest(client, args.mode, ctx, idx, rec)
        raw = await asyncio.wait_for(suggestion, MODEL_TIMEOUT)
        if float(rec.get("usd", 0) or 0) > models.MAX_REQUEST_USD:
            return fail_lane(rec, "infra", "model cost exceeded MAX_REQUEST_USD")
        if not raw:
            reason = rec.get("reason")
            return fail_lane(
                rec, model_failure_class(reason),
                "model returned empty suggestion" if reason in (None, "", "started") else reason,
            )
        if not blocks:
            try:
                patch = patch_text(raw, sources)
            except ValueError as e:
                return fail_lane(rec, "bad_edit", f"error: {type(e).__name__}: {e}")
            key = canonical(patch)
            async with lock:
                if key in seen:
                    return fail_lane(rec, "bad_edit", "duplicate patch")
                seen.add(key)
        with tempfile.TemporaryDirectory() as td:
            cand = Path(td) / "candidate"
            solution_copy(root, cand)
            if blocks:
                try:
                    key = apply_blocks(cand, raw, sources)
                except ValueError as e:
                    return fail_lane(rec, "bad_edit", f"error: {type(e).__name__}: {e}")
                async with lock:
                    if key in seen:
                        return fail_lane(rec, "bad_edit", "duplicate patch")
                    seen.add(key)
                patch = raw if raw.endswith("\n") else raw + "\n"
            else:
                try:
                    apply_patch(cand, patch)
                except ValueError as e:
                    kind = "infra" if str(e) == "git apply timed out" else "bad_edit"
                    return fail_lane(rec, kind, f"error: {type(e).__name__}: {e}")
            rc, out = await pytest_run(cand, args.image, args.pythonpath, args.test)
            if rc != 0:
                return fail_lane(rec, test_failure_class(rc), f"target: rc={rc}\n{out}")
            rc, out = await pytest_run(cand, args.image, args.pythonpath, None)
            if rc != 0:
                return fail_lane(rec, test_failure_class(rc), f"full: rc={rc}\n{out}")
            n = passed_count(out)
            if n < args.min_passed:
                return fail_lane(rec, "wrong_fix", f"full: passed={n} < min={args.min_passed}\n{out}")
        rec["reason"] = "green"; rec["green_at"] = time.monotonic(); return idx, patch
    except asyncio.CancelledError:
        rec["reason"] = "cancelled"; raise
    except (asyncio.TimeoutError, httpx.TimeoutException):
        return fail_lane(rec, "timeout", "timeout")
    except Exception as e:
        return fail_lane(rec, "infra", f"error: {type(e).__name__}: {e}")

async def race(client, root, args, ctx, sources):
    seen, lock = set(), asyncio.Lock()
    recs = [{"index": i, "reason": "pending", "usd": 0.0} for i in range(8)]
    tasks = [asyncio.create_task(lane(client, i, root, args, ctx, sources, seen, lock, recs[i])) for i in range(8)]
    task_index = {t: i for i, t in enumerate(tasks)}
    pending, winner, patch = set(tasks), None, None
    while pending and winner is None:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for t in sorted(done, key=lambda t: task_index[t]):
            try: res = t.result()
            except asyncio.CancelledError: res = None
            except Exception: res = None
            if res: winner, patch = res; break
    if winner is not None:
        for t in pending: t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    else:
        await asyncio.gather(*tasks, return_exceptions=True)
    for r in recs: r["reason"] = "cancelled" if r.get("reason") == "pending" else r.get("reason")
    return winner, patch, recs

async def auto(client, root, args, ctx, sources):
    seen, lock = set(), asyncio.Lock()
    recs = []
    for i in range(8):
        rec = {"index": i, "reason": "pending", "usd": 0.0}; recs.append(rec)
        res = await lane(client, i, root, args, ctx, sources, seen, lock, rec)
        if res: return res[0], res[1], recs
    return None, None, recs

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True); ap.add_argument("--test", required=True)
    ap.add_argument("--source", action="append", default=[]); ap.add_argument("--image", default="photo-finish-pytest:local")
    ap.add_argument("--pythonpath", default="."); ap.add_argument("--mode", choices=("race", "auto"), default="race")
    ap.add_argument("--edit-format", choices=("unified", "blocks"), default="unified")
    ap.add_argument("--output", required=True); ap.add_argument("--min-passed", type=int, default=1)
    args = ap.parse_args()
    start, failure, winner, patch, lanes = time.monotonic(), None, None, None, []
    failure_class = None
    try:
        root, sources = Path(args.root).resolve(), set(args.source)
        with tempfile.TemporaryDirectory() as td:
            repro = Path(td) / "repro"; solution_copy(root, repro)
            rc, out = await pytest_run(repro, args.image, args.pythonpath, args.test)
            ok, why = repro_ok(rc, out, args.test)
            if not ok:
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
                        async with httpx.AsyncClient(
                            base_url="https://api.fireworks.ai/inference/v1/",
                            headers={"Authorization": f"Bearer {key}"},
                            timeout=httpx.Timeout(MODEL_TIMEOUT, connect=10.0),
                        ) as client:
                            if args.mode == "race": winner, patch, lanes = await race(client, root, args, ctx, sources)
                            else: winner, patch, lanes = await auto(client, root, args, ctx, sources)
                        if winner is None:
                            summary = "; ".join(
                                f"lane {r['index']} [{r.get('failure_class', 'unclassified')}]: "
                                f"{cap(r.get('reason'), 160)}" for r in lanes
                            )
                            failure = cap("no green candidate; " + summary)
                            classes = {r.get("failure_class") for r in lanes}
                            failure_class = next((c for c in FAILURE_PRIORITY if c in classes), "infra")
    except Exception as e:
        winner, patch = None, None
        failure = cap(f"setup: {type(e).__name__}: {e}")
        failure_class = "timeout" if isinstance(e, (asyncio.TimeoutError, httpx.TimeoutException)) else "infra"
    elapsed = time.monotonic() - start
    if winner is not None:
        wr = next((r for r in lanes if r.get("index") == winner), None)
        seconds = (wr["green_at"] - start) if wr and "green_at" in wr else elapsed
    else:
        seconds = elapsed
    result = {
        "mode": args.mode, "fixed": winner is not None, "seconds": seconds, "elapsed": elapsed,
        "winner": winner, "lanes": lanes,
        "usd_total": sum(float(r.get("usd", 0) or 0) for r in lanes),
        "failure": failure, "failure_class": failure_class,
    }
    if winner is not None: result["patch"] = patch
    Path(args.output).write_text(json.dumps(result, indent=2))
    if winner is not None: sys.stdout.write(patch)

if __name__ == "__main__":
    asyncio.run(main())
