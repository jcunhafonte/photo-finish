# Hard Benchmark Report

## Scope

This report covers a narrow, benchmark-specific evaluation. It does not establish general speed or accuracy claims. Results apply only to the pinned cases and configurations described here. See the [README reproduction section](../README.md#hard-benchmark) for how to reproduce.

## Summary

- 7 of 8 cases qualified. `hard-semver-is-compatible` was excluded because its mutant passed the hidden preflight.
- Reference passed both visible and hidden checks; retained mutants failed both. Hidden checks were not available to the model.
- No case met the requested criterion. Only `bump-prerelease` failed Auto, and that was a holdout failure (not a failure to produce a visible patch); it failed all 5 arms on the holdout despite being visibly green.
- No scored infrastructure failures.

## Setup

- Seven planted cases in existing pinned BSD-3-Clause Semver/Boltons.
- One VM trial.
- Original run: 4 arms. Separate run: race-eight (8 lanes DeepSeek Ultra-fast plus at most one Kimi Ultra-fast retry). All seven race-eight visible winners were in round one; the retry was enabled but not reached.

## Per-case results

Arms in column order: Auto, Hybrid, 1 Ultra-fast, 8 Standard, race-eight.

| Case | Auto | Hybrid | 1 Ultra-fast | 8 Standard | race-eight |
| --- | --- | --- | --- | --- | --- |
| chunk-ranges-step | confirmed | confirmed | confirmed | confirmed | confirmed |
| chunked-fill | confirmed | confirmed | confirmed | confirmed | confirmed |
| split-maxsplit | confirmed | holdout fail | wrong fix | confirmed | confirmed |
| windowed-tees | confirmed | confirmed | wrong fix | wrong fix | confirmed |
| bump-prerelease | holdout fail | holdout fail | holdout fail | holdout fail | holdout fail |
| compare | confirmed | confirmed | confirmed | confirmed | confirmed |
| next-version | confirmed | confirmed | holdout fail | confirmed | confirmed |

## Aggregate

Arms in the same order. Visible/confirmed counts, p50/p90 confirmed seconds, modeled USD total, and modeled USD per confirmed.

| Arm | Visible/Confirmed | p50/p90 (s) | USD total | USD per confirmed |
| --- | --- | --- | --- | --- |
| Auto | 7/6 | 9.21/18.89 | 0.09651 | 0.01609 |
| Hybrid | 7/5 | 3.50/8.99 | 0.39108 | 0.07822 |
| 1 Ultra-fast | 5/3 | 3.62/4.14 | 0.02186 | 0.00729 |
| 8 Standard | 6/5 | 4.26/5.76 | 0.43864 | 0.08773 |
| race-eight | 7/6 | 3.54/3.67 | 0.33538 | 0.05590 |

## Cost

Total modeled cost: **$1.28347**, comprising:

- $0.152932668 reported
- $0.880534368 estimated
- $0.25 reserved

## Reproduction

See the [README reproduction section](../README.md#hard-benchmark).
