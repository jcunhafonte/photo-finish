# Photo Finish benchmark: 30 planted bugs

## Setup

- 120 unique scored pairs: 4 arms × 30 fixtures.
- 30 planted bugs: Boltons 10, Packaging 9, python-semver 11.
- Pinned upstream revisions are recorded in `eval/prepare.py`.
- For every fixture, the visible and held-out reference suites passed and both mutated tests failed in Docker before scoring.
- The held-out test ran only after a visible winner was selected; it did not trigger reranking or retries.
- Four arms and their launch commands are documented in the README.

## Results

| Arm | Visible fixed | Confirmed hidden | Hidden failures | Median s | p90 s | Cost per confirmed fix | Accounting total |
| --- | --- | --- | --- | --- | --- | --- | --- |
| auto-alone | 30/30 | 29/30 | 1 | 7.01 | 12.23 | $0.00529 | $0.15345 |
| auto-photo-finish | 30/30 | 29/30 | 1 | 3.58 | 4.26 | $0.04578 | $1.32763 |
| ultrafast-one | 28/30 | 27/30 | 1 | 3.52 | 3.83 | $0.00314 | $0.08486 |
| standard-eight | 30/30 | 29/30 | 1 | 4.20 | 4.90 | $0.04051 | $1.17477 |

Median and p90 seconds are measured on confirmed winners only, as time to a green visible suite including reproduction. p90 uses the nearest-rank method.

## Losses

- All four arms failed the held-out test `packaging-markers-operator-le` despite passing the visible contract.
- Ultra-fast also produced one wrong fix on `packaging-markers-evaluate-any-all` and one bad edit on `packaging-utils-canonicalize-name-lower`.

## Cost

Per-arm accounting totals sum to $2.74071 = $0.24316 reported + $1.74756 estimated + $0.75000 reserved (Standard Flash). These are modeled costs, not an invoice.

## Auto versus race

Auto plus race chose race 30/30. The two arms had an equal confirmed rate; Auto with Photo Finish reached the green visible suite ~1.96x faster at the median and was ~8.65x the per-fix cost, and won 29/29 matched confirmed fixes. This is not a claim of end-to-end hybrid completion speed: both workflows run to completion so their costs are counted.

## Provider header

The open allowlist observed no violations across 62 Auto calls. Raw header enforcement is unconfirmed.

## Limitations

This is a single run. Visible and held-out inputs are independent, but the planted mutants are narrow and baseline saturation is high, so the results do not support broad generalization.

## Machine-readable summary

[Machine-readable summary](benchmark-30-summary.json)

## Attribution

Aider drafted this report from Devin-verified artifacts.
