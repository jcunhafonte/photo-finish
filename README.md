# Photo Finish

CI goes red. Eight fixes race. Your tests pick the winner.

![Recorded Photo Finish broadcast: eight repair lanes and their finish-camera proof](docs/replay-hero.gif)

| Fireworks Ultra-fast Buildathon | |
| --- | --- |
| Builder | José Fonte (solo) |
| Track | Indie |
| Coding agents | Devin, Aider (on Nexus), Claude Code ([disclosure](#how-this-was-built-ai-assistance-disclosure)) |
| Nexus model option | Open + closed weights |
| Models in the product | DeepSeek V4.1 Flash Ultra-fast, Kimi K3.1 Pro Ultra-fast, Nexus Auto |

## The problem

A failing test stops you. An AI fix is often quick, but not always. Sometimes the first attempt is wrong, the retry is slow, and you're waiting 30 seconds or more, or nothing ever passes. That slow case is the one that breaks your focus.

Photo Finish deals with the slow case. It takes one failing pytest test and asks Fireworks Ultra-fast for **eight fixes at once**. Each fix runs in its own sealed Docker copy of the repo, with no network and no secrets. The first fix that passes the failing test **and then the full suite** wins, and the other lanes are cancelled. Nothing touches your working tree until you say `y`.

## What it changes

Measured on 30 planted bugs in three public Python libraries, with a held-out test to catch fixes that only fool the visible test ([full report](eval/benchmark-30.md)). Measured at commit `5ff5160` (Dec 16), before per-lane approaches and the failed-edit retry were added:

| | Nexus Auto alone | Auto + Photo Finish (both run; first fix wins) |
| --- | --- | --- |
| Bugs fixed (held-out check) | 29/30 | 29/30 |
| Median time to a green suite | 7.01 s | **3.58 s** |
| Slowest 10% (p90) | 12.23 s | **4.26 s** |
| Modeled cost per fix | $0.005 | $0.046 |

- **Same accuracy, much shorter waits.** The median is about 2× faster. The slowest cases are about 3× faster.
- **Why eight lanes and not one?** A single Ultra-fast lane is just as quick (3.52 s median) but fixed only 27/30. The extra lanes recover the misses and still finish first.
- **The cost is higher.** Racing costs about 9× more per fix, around 5 cents. Most of the race cost is a list-price estimate, because Nexus did not report usage for every lane. That's less than a few seconds of an engineer's time, but it is spent on every red test.
- **Is this just best-of-N?** Mostly, yes, and on purpose. Eight lanes on a standard model already reach a 4.20 s median. Ultra-fast adds a shorter tail (p90 4.26 s vs 4.90 s) and kept 8 to 32 concurrent requests at HTTP 200 with no 429s. What Photo Finish adds on top is the sealed sandbox, the full-suite check, a reference run of the broken suite and the guard, which together make a fake green much harder. They can't make one impossible, because the candidate runs inside the same process as pytest.
- **Harder cases.** On 7 harder planted bugs, the current race confirmed 6/7, the same as Auto, with a p50 of 3.54 s against 9.21 s. An older hybrid setup confirmed only 5/7: in one case the first fix to go green failed the held-out test ([report](eval/benchmark-hard.md)). **First green can overfit a weak test.** Your own test suite is the judge, so a thin suite can be fooled.
- **Real regressions.** On 10 real upstream regressions, an early version (unified diffs) fixed 3/10 against Auto's 1/10, and our own go/no-go said stop ([report](eval/go-no-go.md)). After the switch to search/replace edits, both fixed 7/10, the same seven, and the race was faster on all seven: median 7.02 s against 12.42 s ([report](eval/search-replace-retry.md)). The race speeds up fixes; it doesn't fix more of them.
- **10 recorded live races** (7 upstream regressions and 3 planted Packaging bugs, no held-out checks): Photo Finish verified 10/10 and Auto 8/10. The median speedup was 1.82×, and the best was 16× ([all ten runs](docs/demo-replays.md)).

These are single runs on planted bugs. They show the shape of the effect, not a general guarantee.

## Four ways to use it

- **CLI:** `python photo_finish.py --root REPO --test tests/test_x.py::test_y --source pkg/x.py` prints a verified patch.
- **Watch mode:** save a file that breaks a test, and a verified fix appears in about 3.6 s (median of 10 saves on a 2-test toy sample, [details](eval/watch-demo.md)). It asks `y/N` before writing.
- **Race screen:** a local web UI that shows all eight lanes live, then the winning diff and its test proof. Add `?broadcast=1` for presentation mode. The replays (`?demo=breakit`, `?demo=stadium`) make no model calls.

- **From your coding agent:** `mcp_server.py` exposes a `race_fix` tool over MCP, so a coding agent on Nexus can hand off a failing test and get back a verified patch to review ([details](#use-it-from-a-coding-agent-mcp)).

An optional [GitHub Action](#github-action-experimental) posts a verified patch as a PR comment.

## Built on Fireworks Nexus

- Round 1: eight concurrent lanes on `accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast`.
- Retry rounds: `accounts/fireworks/routers/kimi-k3p1-pro-ultrafast`.
- Lane records report the served model as `accounts/fireworks/models/deepseek-v4p1-flash-1017`, the same model ID the standard arm uses. What differs is the router the request goes to.
- Baseline: Nexus `auto`, so the comparison is against what you'd get with no extra work.
- Concurrency probe (Dec 18): 8, 16 and 32 parallel Ultra-fast requests all returned HTTP 200 with no 429s, and p95 time to first token was 0.73 s at 32 parallel ([record](eval/probe.json), [script](eval/probe.py)). One run, not an SLA.
- Each round 1 lane gets its own approach and temperature. On the live Boltons bugs this halved wrong-fix lanes (41 to 20 in 18 races each) and cut modeled cost by about 40% ([details](eval/lane-strategies.md)).

## Use it from a coding agent (MCP)

`mcp_server.py` is a small MCP server (stdio, no extra dependencies) with one tool, `race_fix(root, test, source, ...)`. It runs the same race and returns the verified search/replace patch, the time to green and the passed test count. It never writes to the repo: the agent reviews the patch and applies it.

Add it to Claude Code:

    claude mcp add photo-finish -e FIREWORKS_NEXUS_API_KEY="$FIREWORKS_NEXUS_API_KEY" -- /path/to/photo-finish/.venv/bin/python /path/to/photo-finish/mcp_server.py

Inside this repo you can skip that step: `.mcp.json` registers the server for the project, and Claude Code asks you to approve it the first time it starts here. It uses relative paths, so start Claude Code from the repo root; from anywhere else, use the `claude mcp add` command above.

Then, when a test fails, ask the agent to use `race_fix` with the repo root, the failing node and the source file. Optional arguments: `min_passed`, `max_rounds`, `first_wave` and `max_usd` (default $0.25: no retry round starts after that). Docker and the `photo-finish-pytest:local` image must be available, as for the CLI (override the image with `PHOTO_FINISH_IMAGE`).

End to end: Claude Code running on Nexus Auto handed a failing Boltons test to `race_fix`, got a fix verified against 621 tests in 5.5 s, applied it and re-ran the tests, in 20 s total ([transcript](eval/agent-on-nexus.md)). A fresh live race on the same bug (Dec 18) went green in 6.12 s against Auto's 10.86 s, both on 621 tests ([record](eval/live-boltons-vs-auto.json)).

## Quickstart

1. Export your existing Nexus key locally (do not print it):

        export FIREWORKS_NEXUS_API_KEY

2. With Docker running and `uv` available (or Python 3.12 with `httpx` installed), run the demo:

        bash quickstart.sh

3. In the disposable sample, change the line marked `-` to the line marked `+` and save. The watcher reproduces the target and prints a candidate patch. It watches only the copy, so your own tree is untouched.

**No key and no Docker?** You can still watch recorded runs. They're real captured races, played back with no model calls:

    uv venv --python 3.12 && uv pip install -r requirements.txt
    .venv/bin/python web.py --root demo/watch_sample --test tests/test_rates.py::test_discount --source rates.py

Then open <http://127.0.0.1:8000/?demo=breakit&broadcast=1> and press Space. `/standings` shows the benchmark numbers.

## Safety and scope

- Every candidate runs in a network-disabled Docker container, on a copy of the repo.
- A static guard rejects fixes that edit tests, skip them, exit early, delete assertions, reach into pytest or the process (`sys.modules`, `_pytest`, `gc`, `exec`, `subprocess`, `atexit` and similar), or define an `__eq__` that always returns the same value. It is a heuristic, not a proof.
- A run only counts as green if pytest exits 0 **and** its summary reports no failed tests and no errors, so code that forces exit code 0 cannot fake a pass.
- The broken repo's full suite runs once beside the models. A fix that passes fewer tests or skips more tests than that reference run is rejected.
- Patches are never applied without a `y/N` prompt, and the browser never writes files.
- Use it only on public or non-sensitive code. It sends source to the model provider and does not scrub secrets. Don't point it at private repositories or production data.

**Limits**

- Python and pytest only, one failing test at a time, and you name the source file to fix.
- Each sandbox run gets 20 s, 1 CPU, 512 MB and 128 processes. A full suite slower than 20 s on one CPU never goes green.
- The default image has only pytest. Fixtures that need more packages need their own image.
- `--min-passed` is a floor, not the expected count. The Boltons demos use 441 as the floor, and the suite at d0a284f actually passes 621, which is the number the live runs report.
- The 30-bug benchmark uses single-line planted bugs in popular libraries. It shows the shape of the effect, not performance on your codebase.

## Requirements

- macOS or Linux (the demo was recorded on macOS; the benchmarks ran on an Ubuntu VM).
- Python 3.12, managed with [uv](https://docs.astral.sh/uv/).
- A local Docker daemon.
- A Fireworks Nexus API key already present in your environment.

## Setup

Create the environment, activate it, and install the pinned app dependencies plus the test tools (`pytest`, `ruff`):

    uv venv --python 3.12
    source .venv/bin/activate
    uv pip install -r requirements-dev.txt

To run the app without the test tools, install `requirements.txt` instead.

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
- `--max-usd X` stops before a retry round once modeled spend reaches X dollars. Off in the CLI; the MCP tool defaults to $0.25.
- `--first-wave N` starts only N round 1 lanes; the other lanes start if all N fail or after 5 s. Off by default. On the live Boltons bugs it halved modeled cost with the same median time (18/18 fixed either way, [details](eval/lane-strategies.md#first-wave---first-wave-4)); on a bug where the first lanes all fail it can add up to 5 s. The benchmark numbers in this README use all eight lanes.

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

Each lane issues a Fireworks request, so `race` can spend up to eight requests per round (fewer with `--first-wave`): 16 by default and 24 with `--max-rounds 3`. Auto mode makes at most eight requests. Budgets are conservative reserves, not hard caps: accounting uses `usage.cost` when the provider returns it, and falls back to estimates or the reserve otherwise. `usd_total` in the result reports the aggregate.

### Cancellation and sandbox

Runs can be cancelled; in-flight lanes are torn down. Verification runs in a local, network-disabled Docker container.

### Static guard

Before a candidate is accepted, a heuristic static guard inspects the proposed edits. It flags suspicious changes such as path manipulation, test skips, forced exits (including `os.kill`, `os.abort` and `KeyboardInterrupt`), pytest manipulation, and deleted assertions. It also resolves names hidden behind string literals, such as `getattr(pytest, 'skip')` or `__import__('pytest')`. Names computed at run time still get through: the guard is a heuristic, not a proof of safety.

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

It binds to `127.0.0.1`. Open `http://127.0.0.1:8000/` (or the port uvicorn reports).

- **What you see:** each lane as a phase track (reproduce, repair, verify), Nexus Auto running beside the race, and a finish photo with the winning diff and its test record.
- **The browser never writes.** It only copies the patch. Applying stays a manual step behind the terminal's `y/N` prompt.
- **Present mode:** `?broadcast=1`, the `B` key or the **Present** button. `Space` and the arrow keys control playback. `Ctrl+K` opens the command palette.
- **Your own fixtures:** `--workspace /absolute/path/to/public-fixtures` adds a New race sheet that preflights the key, Docker and the fixture before a run. Use public code only.

**Recorded replays** (no key, no Docker, no model calls). They keep the real event timing and are illustrations, not benchmarks. Full list: [`docs/demo-replays.md`](docs/demo-replays.md). How the screen is designed: [`docs/design.md`](docs/design.md).

| URL | Recording (Dec 17) |
| --- | --- |
| `?demo=` (default) | Boltons: L1 verified at 6.84 s vs Auto 32.98 s (4.82×) |
| `?demo=featured` | Boltons d0a284f: the 13.15× run |
| `?demo=breakit` | Break it on Boltons: 6.21 s repair, $0.058 modeled |
| `?demo=stadium` | Stadium: 4/4 heats, 32 lanes, 13.6 s |
| `?demo=streaming` | A run with real streamed tokens |

### Live demos

Add `--live-demos` to enable the one-click **Break it** and **Stadium** buttons.

- **Break it** plants a bug in a throwaway copy, confirms the test goes red, then races a fix while Nexus Auto runs beside it. Pass `--boltons-fixture /path/to/clean/d0a284f` to use real Boltons bugs, otherwise it uses the small included fixture.
- **Stadium** runs four broken tests on four copies at once: 32 lanes, one round, no Auto.
- Neither runs held-out tests.

For background on the coding approach, see the local [Photo Finish skill](skills/photo-finish/SKILL.md). To load it in Aider, use `/read skills/photo-finish/SKILL.md`. For Claude Code, place the skill at `.claude/skills/photo-finish/SKILL.md`.

## GitHub Action (experimental)

**Experimental:** this hasn't been run on real GitHub yet. The sample comment below is a local Markdown preview.

`examples/photo-finish-ci.yml` is an optional workflow. Copy it to `.github/workflows/` only after the action is merged to a trusted base. All collaborators with branch push access must be trusted, since they can change the workflow. It targets GitHub-hosted Linux and public same-repo trusted contributors only; forks, private repos, and Dependabot are not run by the repair, and it never uses `pull_request_target`. The action runs from the trusted base, executes only the PR in Docker, requires a configured failing node, reads the `FIREWORKS_NEXUS_API_KEY` secret, and uses a token with read contents and write PR scope. It runs both Race and Auto, so both incur model spend. The comment shows timing, modeled cost, and a collapsible diff; any suggestion block is for reference. The SVG is a workflow artifact by default, with no repository writes. To commit only the SVG to the unchanged PR head, explicitly set `publish-camera: "true"` and grant `contents: write`. The action never writes the repair. See the [sample comment](docs/pr-comment-example.md). There has been no real GitHub validation yet.

## Fixtures and evaluation

Index of every report, record and script: [`eval/README.md`](eval/README.md).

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

## How this was built (AI assistance disclosure)

- **José Fonte** chose the idea and the scope, set the rules for evaluation and claims, and reviewed and approved every change. He wrote no code by hand: every commit is authored by Devin or carries a Claude Code co-author trailer, apart from GitHub merge commits.
- **Devin** (an AI coding agent) built the first version from Dec 16 to Dec 17, 13:08 UTC: 37 commits authored as `Devin AI`, with José as co-author. It ran the tests and benchmarks and wrote most of the reports.
- **Aider, pointed at Fireworks Nexus,** was used inside Devin's sessions for product edits that Devin then committed. Aider's own logs were not kept, and the commits show only Devin as author, so this rests on the session notes. These include `2a19140` (integrated manually), `64fed4c`, `c1d77a9`, `e44c296`, `9dc8e8d`, `abeb884`, the benchmark harness in `0d0e735`, and the watch mode. Nexus Analytics reports usage by model and API key, not by tool, so Aider's calls are counted with the project's other Nexus usage from Dec 16.
- **Claude Code** took over from Dec 17. It ran on Anthropic's API directly, not through Nexus, apart from the recorded session in [`eval/agent-on-nexus.md`](eval/agent-on-nexus.md), where Claude Code on Nexus Auto used Photo Finish as a tool. Its commits are under José's git identity, each with a `Co-Authored-By: Claude` trailer, and went in through pull requests from #1 on, each merged after José approved it. It rewrote this README, enlarged the race and Present-mode UI, added most of the tests (153 to over 800), fixed the bugs those tests and live runs found, closed four gaps in the static guard, and refreshed the hero GIF.
- **No prior work.** The first commit is 2026-12-16 17:55 UTC, during the build window. The race UI was written new for this project and is not copied from the earlier Instant Help prototype.

See [`NOTICE.md`](NOTICE.md) for third-party code, fonts and fixtures.
