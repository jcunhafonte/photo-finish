# Demo Replays

Recorded 2026-12-17 UTC via the actual server `/run` SSE. Ten public-fixture attempts, one per fixture. Eight lanes ran DeepSeek V4.1 Flash Ultra-fast, with a Kimi Ultra-fast retry if needed, in parallel against a sequential Fireworks Nexus Auto comparison. Race time is the first verified candidate, not comparison completion. Speedup is Auto seconds divided by race seconds, only when both verify. No held-out checks were run on these recordings; this is not a benchmark or general claim. Earlier setup attempts with the unexported API key sent no model requests and are not samples. Boltons and semver rows are upstream regressions; the three Packaging rows are planted in public code with two tests.

| fixture | race seconds | Auto seconds | speedup | combined modeled USD |
| --- | --- | --- | --- | --- |
| boltons-73e22c9 | 5.862 | 12.638 | 2.16 | 0.10984 |
| boltons-a180020 | 5.950 | 10.744 | 1.81 | 0.11356 |
| boltons-d0a284f | 6.116 | 80.432 | 13.15 | 0.15459 |
| boltons-609cabe | 14.842 | Did not verify | n/a | 0.45080 |
| semver-011d37a | 6.344 | 10.509 | 1.66 | 0.12480 |
| semver-a4b7d33 | 15.386 | Did not verify | n/a | 0.51599 |
| semver-bcd151f | 10.285 | 15.295 | 1.49 | 0.08898 |
| packaging-markers-evaluate-any-all | 3.456 | 55.703 | 16.12 | 0.09394 |
| packaging-utils-canonicalize-version-trim | 3.484 | 4.530 | 1.30 | 0.02861 |
| packaging-utils-canonicalize-name-condense | 3.305 | 6.062 | 1.83 | 0.03694 |

Total modeled cost $1.718054. Race verified 10/10; Auto verified 8/10. Median 1.82x across the 8 paired fixes, min 1.30x, overall max 16.12x.

## Default replay

`?demo=` (the default Replay button) and Present now play a new Boltons capture recorded 2026-12-17 UTC via the actual server `/run` SSE. It is the L1 first verified candidate: 6.843s race vs 32.976s Auto, 4.82×, +4/-0, 441 passed, three failed and four cancelled, with 22 timestamped snapshots across all eight lanes and a genuine exception excerpt. No held-out checks were run on this recording; it is illustrative, not a benchmark.

This capture comes from a separate three-attempt selection run, not the ten attempts above:

| attempt | race seconds | Auto seconds | speedup | combined modeled USD | snapshots | excerpt |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 9.263 | 44.245 | 4.78 | 0.071272 | 24 | no (formatter initially missed pytest padding) |
| 2 | 6.974 | 15.164 | 2.17 | 0.024760 | 20 | yes |
| 3 (selected) | 6.843 | 32.976 | 4.82 | 0.049206 | 22 | yes |

Combined modeled cost $0.145238. The original ten-attempt median of 1.82× is unchanged.

Explicit `?demo=featured` still plays the 13.15× boltons-d0a284f capture; `?demo=streaming` and `?demo=boltons` are unchanged. Captions are optional in normal mode and always shown in Present.

## Featured replay

`?demo=featured` selects **boltons-d0a284f** at 13.15x: the highest speedup that met both failed and cancelled states with a substantial diff (L8, 441 passing tests, +11/-3, 1 failed and 6 cancelled). Auto verified on attempt six after five failed attempts, which explains its long tail. Its replay still displays the entire 80 s original comparison.

The Packaging max (16.12x) was not picked because it had no cancellations and only a +1/-1 diff.

The model sent was `deepseek-v4p1-flash-1017-ultrafast` (router); the date is visible in the replay. The legacy `?demo=boltons` route remains available. No synthetic event timings are used.

## Streaming replay

`?demo=streaming` is a separate capture, not part of the ten attempts above. It replays the same fixture (boltons-d0a284f) recorded 2026-12-17 UTC via the actual server `/run` SSE, with timestamps taken from real bounded SSE snapshots rather than synthetic tokens. No held-out checks were run on this recording; it is illustrative, not a benchmark.

| fixture | race seconds | Auto seconds | speedup | combined modeled USD |
| --- | --- | --- | --- | --- |
| boltons-d0a284f (streaming) | 8.469 | 36.542 | 4.31 | 0.134920 |

Race verified at L3 with 441 tests passed, +14/-3, 1 failed and 6 cancelled. The model sent was `deepseek-v4p1-flash-1017-ultrafast` (router).

## Links

- Boltons upstream fix: https://github.com/mahmoud/boltons/commit/d0a284f
- Boltons upstream license (BSD-3-Clause): https://github.com/mahmoud/boltons/blob/d0a284f/LICENSE
