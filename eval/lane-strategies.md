# Lane strategies: same-prompt lanes vs one approach per lane

Recorded 2026-12-17 UTC with `eval/reliability.py`, raw data in [`lane-strategies.json`](lane-strategies.json).

## Setup

- The three curated Boltons d0a284f mutations used by live Break it, each confirmed red in Docker first.
- 6 runs per mutation per setup, 18 races each. Round 1 only (no Kimi retry), 8 lanes, Ultra-fast DeepSeek V4.1 Flash router.
- Runs alternate setups (uniform first on even runs, diverse first on odd runs) so time-of-day drift hits both.
- **Uniform**: the earlier lanes, which differ only by a generic hint and use default sampling.
- **Diverse**: each lane also gets its own approach (start from the assertion, trace the call, look for an off-by-one, check loops, ...) and its own temperature (lane 0 stays at 0).

## Results

| Setup | Fixed | Median s | p90 s | Wrong-fix lanes | Same-fix lanes | Not-applied lanes | Modeled cost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Uniform | 18/18 | 5.66 | 8.14 | 41 | 53 | 16 | $0.4399 |
| Diverse | 18/18 | 5.35 | 7.14 | 20 | 83 | 16 | $0.2579 |

Seconds are time to a green full suite (441+ tests) including reproduction. Wrong-fix lanes are candidates that applied but failed the target or the suite. Same-fix lanes repeated an earlier candidate's patch.

## Reading it

- Wrong fixes halved (41 to 20), and more lanes landed on the winning fix, so the race depends less on one lucky lane.
- Median and p90 improved a little. With 18 races per setup this is a small sample, so treat the timing change as a direction, not a precise number.
- Both setups fixed all 18 races. Earlier on Dec 17, two live takes ended with every lane failing; this sample did not reproduce that, so it does not prove those failures are gone.
- The cost drop is modeled, not invoiced.

## Retry round

When round 1 finds no fix, the Kimi retry round now gets up to four distinct failed edits with why each failed, instead of only the closest failure. This path is covered by tests; it was not triggered in these 36 races because round 1 always won.
