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

When round 1 finds no fix, the Kimi retry round now gets up to four distinct failed edits with why each failed, instead of only the closest failure. Round 1 always won in the 36 races above, so it was checked live separately ([`retry-live.json`](retry-live.json)): one lane per round, three runs per mutation. In 3 of 9 runs the single round 1 lane failed (patch didn't apply); each time the Kimi round received the failed-edit note and fixed the bug. The other 6 runs were fixed in round 1.

## First wave (`--first-wave 4`)

Same three mutations, 6 runs each, both arms with lane approaches, alternating order ([`first-wave.json`](first-wave.json)).

| Setup | Fixed | Median s | p90 s | Lanes started | Modeled cost |
| --- | --- | --- | --- | --- | --- |
| All eight lanes | 18/18 | 5.03 | 5.52 | 144 | $0.2065 |
| First wave of 4 | 18/18 | 4.99 | 5.33 | 72 | $0.1053 |

A first-wave lane won every race, so the other four never started and cost halved with no slowdown. These three bugs are easy for the race now; on a bug where all four first-wave lanes fail, the rest start late and time to green grows (up to the 5 s grace). It stays opt-in.
