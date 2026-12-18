# Evaluation

Most numbers in the main README come from a file here; the 10 recorded live races are in [`docs/demo-replays.md`](../docs/demo-replays.md). Reports explain a run; records are the raw results; scripts reproduce them.

## Reports

| File | What it shows |
| --- | --- |
| [benchmark-30.md](benchmark-30.md) | 30 planted bugs, four arms, held-out checks. The headline table. |
| [benchmark-hard.md](benchmark-hard.md) | 7 harder planted bugs, including where first green overfits. |
| [lane-strategies.md](lane-strategies.md) | One approach per lane vs the same prompt on every lane, and `--first-wave`. |
| [agent-on-nexus.md](agent-on-nexus.md) | Claude Code on Nexus Auto calling `race_fix` end to end. |
| [watch-demo.md](watch-demo.md) | Watch mode on the 2-test toy sample. |
| [go-no-go.md](go-no-go.md) | Dec 16 go/no-go on 10 real regressions (unified diffs). Historical. |
| [search-replace-retry.md](search-replace-retry.md) | The switch to search/replace edits. Historical. |

## Records

| File | What it holds |
| --- | --- |
| [benchmark-30-summary.json](benchmark-30-summary.json) | Per-arm totals for the 30-bug benchmark. |
| [lane-strategies.json](lane-strategies.json), [first-wave.json](first-wave.json) | Raw races behind lane-strategies.md. |
| [retry-live.json](retry-live.json) | Live check that the retry round sees the failed edits. |
| [live-boltons-vs-auto.json](live-boltons-vs-auto.json) | Dec 18 live race vs Auto on the Boltons bug (6.12 s vs 10.86 s). |
| [probe.json](probe.json) | Dec 18 concurrency probe: 8/16/32 parallel requests, status and time to first token. |

## Cases

`boltons-cases.json`, `semver-cases.json`, `packaging-cases.json` (the 30-bug set) and `hard-boltons.json`, `hard-semver.json` (the hard set). Each case names the file, the planted change, the visible test and the held-out test.

## Scripts

| Script | Use |
| --- | --- |
| [prepare.py](prepare.py) | Clone the pinned libraries and plant the cases. |
| [benchmark.py](benchmark.py) | Run the benchmark arms and write a ledger. |
| [reliability.py](reliability.py) | Lane strategies and first-wave comparisons on live Boltons bugs. |
| [probe.py](probe.py) | Concurrency probe against the Ultra-fast router. |

How to reproduce: [main README](../README.md#fixtures-and-evaluation).
