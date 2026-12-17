# Photo Finish

CI goes red. Eight fixes race. Your tests pick the winner.

![Recorded Photo Finish broadcast: eight repair lanes and their finish-camera proof](docs/replay-hero.gif)

Photo Finish reproduces a failing pytest node on a temporary copy of a repository, asks Fireworks for candidate patches, and keeps the first candidate that makes the target pass and the full suite pass at least `--min-passed` tests. It is a local repair harness for vetted fixtures, not a general-purpose patcher.

## Quickstart

1. Export your existing Nexus key locally (do not print it):

        export FIREWORKS_NEXUS_API_KEY

2. With Docker running and `uv` available (or Python 3.12 with `httpx` installed), run the demo:

        bash quickstart.sh

3. In the disposable sample, change the line marked `-` to the line marked `+` and save. The watcher reproduces the target and prints a candidate patch; it watches only the copy, so your own tree is untouched.

Prefer no model calls? Use the offline replay in the [Web UI](#web-ui-optional) with `?broadcast=1` to play a recorded run for free.

## Evidence

| Source | Result |
| --- | --- |
| [Benchmark, 30 planted bugs](eval/benchmark-30.md) | Auto alone and Auto+Photo Finish each confirmed 29/30 hidden fixes; visible-green medians 7.01s vs 3.58s on confirmed runs; modeled $0.00529 vs $0.04578 per confirmed fix. |
| [Ten live demo replays](docs/demo-replays.md) | 8 paired fixes, 1.82× median paired speedup; featured 13.15× and best 16.12× across all paired runs. |

These are single-run, narrow-fixture results and do not support broad generalization.

The local Web UI also serves a [standings board](static/standings.html) at `/standings` in the running local Web UI that ranks the ten live runs and two separate benchmarks; it is illustrative, not a benchmark.

![Broadcast camera view of a recorded race](docs/broadcast-camera.jpg)

![PR comment screenshot](docs/pr-comment.jpg)

The PR screenshot is a local Markdown preview, not a posted comment.

## Intended use

Only point Photo Finish at **vetted public or otherwise non-sensitive fixtures**. Use only trusted public fixtures, and never copy private material into a fixture. Do not run it against private repositories, internal code, or anything that might embed secrets, credentials, or production data. The harness copies the tree and runs it in a local container, but it does not sanitize your source.

## Scope and data

Photo Finish is for **public, non-sensitive fixtures only**. It must not be pointed at private Cloudbeds data, internal repositories, or any production integration. The harness copies the tree and runs it in a local container, but it does not sanitize your source, so treat every fixture as public.

## Requirements

- Ubuntu or a comparable Linux VM.
- Python 3.12, managed with [uv](https://docs.astral.sh/uv/).
- A local Docker daemon.
- A Fireworks Nexus API key already present in your environment.

## Setup

Create the environment, activate it, and install the app dependencies (`httpx`, `fastapi`, `uvicorn`) plus the development/test tools `pytest` and `ruff`:

    uv venv --python 3.12
    source .venv/bin/activate
    uv pip install httpx fastapi uvicorn pytest ruff

Build a local pytest image. The `python:3.12-slim` tag is not an immutable pin, but pytest itself is pinned; add any extra packages your fixtures need:

    printf 'FROM python:3.12-slim\nRUN pip install --no-cache-dir pytest==8.4.2\n' | docker build -t photo-finish-pytest:local -

The minimal image only includes pytest. Fixtures that need more must add it to the image.

Export your existing key from the environment. Do not paste a full key into a file, a shell history line, or this README:

    export FIREWORKS_NEXUS_API_KEY

## CLI

Run against a failing node, allowlisting the source files the model may edit:

    python photo_finish.py --root /path/to/repo --test tests/test_mod.py::test_case --source pkg/mod.py --output /path/outside/fixture/result.json

Flags:

- `--root` repository to copy and repair.
- `--test` the pytest node to reproduce and fix.
- `--source` an allowlisted file the model may edit; repeat for multiple files.
- `--output` where to write the JSON result; use a path outside the fixture.
- `--mode race` (default) runs eight lanes concurrently and keeps the first green patch; `--mode auto` runs up to eight attempts sequentially.
- `--min-passed N` requires the full suite to report at least N passed tests.
- `--max-rounds` 1–3, default 2. Round 1 uses `accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast` with eight concurrent lanes; rounds 2 and 3 add `accounts/fireworks/routers/kimi-k3p1-pro-ultrafast` as needed.
- `--image` selects the pytest Docker image (default `photo-finish-pytest:local`).
- `--pythonpath` sets `PYTHONPATH` inside the container (default `.`).

### Models

- Round 1 (and the default for `race`): `accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast`.
- Rounds 2 and 3: `accounts/fireworks/routers/kimi-k3p1-pro-ultrafast`.
- Auto mode: `auto` (provider-selected, subject to the served-model allowlist).
- Benchmark standard arm: `accounts/fireworks/models/deepseek-v4p1-flash-1017`.

### Verification

Candidates are verified with `python -m pytest`: the harness runs the target node first, then the full suite, inside the sandboxed copy. Both runs happen in the container, not in your working tree. `ruff check` is the lint command for the codebase; run it to catch style and import issues.

### Candidates and application

Candidates use a verified search/replace format: an exact match is tried first, then a whitespace-tolerant fallback. Photo Finish does **not** apply patches to your working tree automatically. It only reports the first candidate that passes the gates; applying it is a manual step.

### Auto mode and the provider header

Auto attempts send the `x-nexus-providers` header and keep a served-model allowlist, disqualifying observed non-allowlisted model IDs. This is a client-side check: it is **not** proof that the raw API enforces the header.

### Cost

Each lane issues a Fireworks request, so `race` can spend up to eight requests per round: 16 by default and 24 with `--max-rounds 3`. Auto mode makes at most eight requests. Budgets are conservative reserves, not hard caps: accounting uses `usage.cost` when the provider returns it, and falls back to estimates or the reserve otherwise. `usd_total` in the result reports the aggregate.

### Cancellation and sandbox

Runs can be cancelled; in-flight lanes are torn down. Verification runs in a local, network-disabled Docker container.

### Static guard

Before a candidate is accepted, a heuristic static guard inspects the proposed edits. It flags suspicious changes such as path manipulation, test skips, forced exits, pytest manipulation, and deleted assertions. The guard is a heuristic, not a proof of safety.

## Watch

`photo-finish watch` polls regular Python files in the fixture for saved changes and, on each save, reproduces the target node and asks for a candidate patch. Models are called only when the target reproducibly fails, so a save that leaves the target passing does not spend a request. It is intended for allowlisted public fixtures only, the same scope as the rest of the harness; do not point it at private or sensitive code.

    ./photo-finish watch --root /path --source rates.py --min-passed 2 -- pytest tests/test_rates.py::test_discount

`demo/watch-demo.sh` copies a pristine sample to a fresh directory and hands control to `watch` so you can try the flow without editing your own tree. A single VM experiment on the packaged demo reached 10/10 green (p50 3.552s, p90 4.033s save-to-terminal GREEN); see [`eval/watch-demo.md`](eval/watch-demo.md). It is a demo, not a measure of general performance.

The watcher polls for saves rather than relying on filesystem events. A save that arrives while a run is in flight cancels the stale run and starts a new one, so only the latest content is evaluated.

`watch` prints the candidate as a search/replace diff. On an interactive terminal it offers an optional single-file apply behind a `y/N` prompt, re-checking that the file is unchanged (stale check) before writing; the default answer is no, and non-interactive runs never write. Plain CLI output only prints the diff. Multi-file candidates are never applied automatically and stay manual. The reported GREEN time starts when the save is observed and ends when the winning candidate passes the full suite; the patch is shown to you after cancellation cleanup completes.

The watch implementation was authored by Aider on Nexus and measured by Devin.

## Web UI (optional)

`web.py` serves a local SSE interface that runs the race and auto modes side by side:

    python web.py --root /path/to/repo --test tests/test_mod.py::test_case --source pkg/mod.py

It binds to `127.0.0.1` and streams sanitized events; open `http://127.0.0.1:8000/` (or the port uvicorn reports). The race UI was newly written for Photo Finish and is not copied from Instant Help.

Pass `--workspace /absolute/path/to/public-fixtures` to opt in to a workspace of vetted public fixtures alongside the existing server preset flags. The New race sheet takes an example pytest node such as `tests/test_sample.py::test_case` and an explicit source allowlist; before a run it preflights the local key, Docker, and the copied fixture. The browser never runs shell commands or applies patches, and only vetted public data should be used.

- `?broadcast=1` (or press `B`, or click the visible **Present** button) toggles broadcast mode; `Space` and the arrow keys control playback.

The board shows each lane as a phase track (reproduce, repair, verify) rather than a percent-complete bar, and a verified photo marks the winning candidate. The verified photo shows a contextual unified diff of the search/replace with block-relative line numbers; Copy patch still copies the original usable blocks. Auto runs the sequential mode alongside the race. History is local and tab-only, Ctrl+K opens the command palette, and a light/dark theme toggle is available; the shutter is muted so it does not distract. The browser never writes: it only copies the patch, and applying stays a manual step in the terminal behind the explicit `y/N` prompt.

The Replay button, `?demo=`, and Present with no explicit demo now play a new Boltons capture recorded 2026-12-17 UTC: L1 first verified at 6.843s vs Auto 32.976s (4.82×), +4/-0, 441 passed, three failed and four cancelled, with 22 timestamped snapshots across all eight lanes and a genuine exception excerpt. No held-out checks were run on it. Explicit `?demo=featured` still plays the 13.15× boltons-d0a284f recording; `?demo=boltons` still plays the original Boltons Pearson zero-denominator capture; `?demo=streaming` plays a separate streaming capture of the same fixture, recorded as real bounded SSE snapshots with no synthetic tokens. The streaming capture does not store exception text, so its trace excerpt reads "Exception not recorded."; the featured replay keeps its real captured excerpt. Captions are optional in normal mode and always shown in Present. All preserve recorded event timing, are free (no model or Docker requests), and are illustrative, not benchmarks. See [`docs/demo-replays.md`](docs/demo-replays.md) for the complete selection run distribution and [`docs/design.md`](docs/design.md) for the design.

### Live demos

Add `--live-demos` to the existing server command to enable one-click **Break it** and **Stadium** runs in normal and Present modes. Both use the included public race scoring fixture by default, copied to a throwaway sandbox, and reproduce clean before going real red. Pass `--boltons-fixture /path/to/clean/d0a284f` to point Break it at the clean public Boltons d0a284f fixture as prepared for the benchmark; it applies three curated Boltons mutations, each confirmed to be caught by its named test in Docker. Stadium runs four isolated tests on four copies (32 lanes) with up to 32 active lanes across four concurrent heats. Each heat runs one round, with no Auto and no hidden tests.

The `?demo=breakit`, `?demo=breakit-toy`, and `?demo=stadium` replay paths are GET-only recordings from 2026-12-17 UTC, separate from the ten-live comparisons. Recorded results: Break it on Boltons (441 tests) 1/1 at 10.691 s including preflight (6.205 s repair), $0.058218 modeled, 7 failed lanes; `?demo=breakit-toy` preserves the earlier toy-fixture recording. Stadium 4/4 in 13.607 s including preflight, $0.019419 modeled, 26 failed lanes and 2 cancelled, 32 peak active, no failed heats, 5 tests passed per heat. Short probes returned 16/16 and 32/32 HTTP 200 with zero 429s; p95 first token was 0.500 s and 0.677 s, $0.000979 total. These are single-run probes, not a production SLA.

For background on the coding approach, see the local [Photo Finish skill](skills/photo-finish/SKILL.md). To load it in Aider, use `/read skills/photo-finish/SKILL.md`. For Claude Code, place the skill at `.claude/skills/photo-finish/SKILL.md`.

## GitHub Action (optional)

`examples/photo-finish-ci.yml` is an optional workflow. Copy it to `.github/workflows/` only after the action is merged to a trusted base. All collaborators with branch push access must be trusted, since they can change the workflow. It targets GitHub-hosted Linux and public same-repo trusted contributors only; forks, private repos, and Dependabot are not run by the repair, and it never uses `pull_request_target`. The action runs from the trusted base, executes only the PR in Docker, requires a configured failing node, reads the `FIREWORKS_NEXUS_API_KEY` secret, and uses a token with read contents and write PR scope. It runs both Race and Auto, so both incur model spend. The comment shows timing, modeled cost, and a collapsible diff; any suggestion block is for reference. The SVG is a workflow artifact by default, with no repository writes. To commit only the SVG to the unchanged PR head, explicitly set `publish-camera: "true"` and grant `contents: write`. The action never writes the repair. See the [sample comment](docs/pr-comment-example.md). There has been no real GitHub validation yet.

## Fixtures and evaluation

The evaluation harness builds fixtures from three pinned upstream repositories. Clone them into a `fixtures` directory using the exact names the preparer expects:

    mkdir -p fixtures
    git clone https://github.com/mahmoud/boltons fixtures/photo-finish-fixture-boltons
    git clone https://github.com/python-semver/python-semver fixtures/photo-finish-fixture-semver
    git clone https://github.com/pypa/packaging fixtures/photo-finish-fixture-packaging

Upstream licenses: [Boltons](https://github.com/mahmoud/boltons) is BSD-3-Clause; [python-semver](https://github.com/python-semver/python-semver) is BSD-3-Clause; [Packaging](https://github.com/pypa/packaging) is Apache-2.0 OR BSD-2-Clause.

The preparer uses `git archive` of the pinned revisions, copies each package, writes the visible contract test, and keeps the holdout test in a separate `private/` tree. It selects up to 30 preflight mutants (default `--limit 30`) and writes `fixtures.json` and `preflight.json` into a new workspace:

    python -m eval.prepare --repos fixtures --workspace eval-workspace

Then run the benchmark against the same workspace, writing per-arm records to `runs.jsonl` and the aggregate summary to `results.json`. The output must go to a new directory; the runner has no resume option, so each run starts fresh:

    mkdir -p eval-results
    python -m eval.benchmark --workspace eval-workspace --output eval-results/runs.jsonl --ledger-start 0

`--ledger-start` is the dollars already spent before launch; it is counted against the modeled cap from the start of the run. The example uses `0` only if there has been no prior spend.

### Hard benchmark

The hard benchmark reproduces with explicit case files and the `race-eight` arm alongside the original four. Pass the case files to the preparer:

    python -m eval.prepare --repos fixtures --workspace eval-hard-workspace --cases eval/hard-boltons.json --cases eval/hard-semver.json

Then run the benchmark against that workspace, listing the four default arms plus the optional `race-eight` arm:

    mkdir -p eval-hard-results
    LEDGER_START=0
    python -m eval.benchmark --workspace eval-hard-workspace --output eval-hard-results/runs.jsonl --ledger-start "$LEDGER_START" --arms auto-alone auto-photo-finish ultrafast-one standard-eight race-eight

Set `LEDGER_START` to the dollars already spent before launch. Actual results: [`eval/benchmark-hard.md`](eval/benchmark-hard.md).

### Benchmark arms

The runner defines four arms:

- `auto-alone` — auto mode, 8 attempts, 1 round, default model.
- `auto-photo-finish` — race mode, 8 attempts, 2 rounds, default model; runs auto and race concurrently and keeps the first fixed completion. The hybrid arm lets both workflows finish so cost accounting is conservative and full; timing is the winner's visible time, not end-to-end arm completion.
- `ultrafast-one` — race mode, 1 attempt, 1 round, default model.
- `standard-eight` — race mode, 8 attempts, 1 round, standard model.

### Hidden separation

Each fixture ships a visible contract test (`tests/test_contract.py::test_contract`). The holdout test (`tests/test_holdout.py::test_holdout`) is kept out of the fixture tree and copied in only for hidden scoring, so a visible fix is not automatically a hidden fix. The benchmark records `hidden` as `true`, `false`, or `null`; `null` means unscored, either an infra error or no visible fix to score. Only confirmed hidden passes are counted.

### Modeled cost and reports

Costs are modeled, not hard caps. The runner reserves budget per arm and stops before exceeding the cap; accounting uses `usage.cost` when reported, otherwise an estimate or the reserve. `runs.jsonl` holds one record per arm with `fixed`, `hidden`, `seconds`, `usd_total`, and lane details. `results.json` aggregates per arm: `fixed_visible`, `confirmed_hidden`, `hidden_failures`, `median_seconds`, `p90_seconds`, `usd_total`, `usd_reported`, `usd_estimated`, `usd_reserved`, and `usd_per_confirmed_fix`. `median_seconds` and `p90_seconds` count confirmed-fix times only.

Benchmark results: [`eval/benchmark-30.md`](eval/benchmark-30.md), with the machine-readable summary in `eval/benchmark-30-summary.json`.

## Evaluation history

Historical evaluations are kept as separate documents and are not part of the current release claims:

- [`eval/go-no-go.md`](eval/go-no-go.md) — unified-diff go/no-go.
- [`eval/search-replace-retry.md`](eval/search-replace-retry.md) — search/replace retry.

These cover the ten-fixture boltons and python-semver runs.

## Attribution

- Devin directed the work, reviewed and tested the code, ran the benchmarks, and made commits manually.
- Aider on Nexus authored the product edits in commits `2a19140` (manually integrated), `64fed4c`, `c1d77a9`, `e44c296`, `9dc8e8d`, and `abeb884`.
- Devin wrote the benchmark reports in `93df7a2` and `d78b275` and performed one mechanical Ruff import-formatting pass.
- Aider authored the benchmark harness edits committed in `0d0e735` and the README edits.
- Aider on Nexus authored the code; Devin validated and measured it.
