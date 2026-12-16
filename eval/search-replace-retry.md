# Photo Finish: single search/replace retry

**Switch to Photo Finish under the retry rule.** The Ultra-fast race fixed **7/10**, up from 3/10 with unified diffs. Sequential Nexus Auto also fixed **7/10**, up from 1/10. Both modes fixed the same seven bugs; the race reached a green full suite faster on all seven. Median time to green was **7.02 s** for the race and **12.42 s** for Auto (1.77×). This retry shows a speed advantage on the shared successes, not a higher fix rate than Auto.

| Fixture | Ultra-fast race | Cost (USD) | Nexus Auto | Cost (USD) |
|---|---|---:|---|---:|
| boltons-73e22c9 | Fixed, 7.02 s | 0.08391 | Fixed, 16.25 s | 0.00220 |
| boltons-a180020 | Fixed, 7.02 s | 0.05077 | Fixed, 9.33 s | 0.00153 |
| boltons-eb65901 | Wrong fix: target failed; other edits were duplicates | 0.03143 | Wrong fix: target or full suite failed; other edits rejected | 0.03718 |
| boltons-1e61524 | Fixed, 6.25 s | 0.11188 | Fixed, 8.73 s | 0.01742 |
| boltons-d0a284f | Fixed, 8.13 s | 0.07722 | Fixed, 12.42 s | 0.01392 |
| boltons-609cabe | Wrong fix: target failed; other edits were duplicates | 0.05174 | Wrong fix: full suite failed; other edits hit output limit or were duplicates | 0.05529 |
| boltons-766b554 | Fixed, 7.31 s | 0.09836 | Fixed, 24.23 s | 0.00353 |
| semver-011d37a | Fixed, 6.70 s | 0.09066 | Fixed, 10.05 s | 0.01753 |
| semver-a4b7d33 | Wrong fix: target or full suite failed | 0.09786 | Wrong fix: full suite failed; other edits malformed or truncated | 0.07866 |
| semver-9f6894d | Fixed, 6.01 s | 0.04375 | Fixed, 13.69 s | 0.00206 |

Time to green includes reproduction and verification and is not assigned to failed runs. A failure is marked **wrong fix** when at least one edit applied and failed verification, even if other edits were rejected. No attempt timed out or failed due to infrastructure. Across all attempts, the race recorded 28 bad edits, 25 wrong fixes, 20 cancellations, and seven winners; Auto recorded 17 bad edits, eight wrong fixes, and seven winners.

Both modes used the same search/replace format (exact match first, whitespace-tolerant fallback), and the same ten qualifying fixtures, pytest gates, Docker image and isolation, routes, attempt limits, and per-call and test timeouts as before. Race lanes ran concurrently; Auto ran at most eight attempts sequentially. There was no prompt tuning between bugs. Auto sent the Fireworks provider header and kept the served-model allowlist; all 32 Auto attempts reported allowlisted models. The raw API's enforcement of the header remains unconfirmed. No third experiment was run.

The retry benchmark accounted for **$0.96688**: $0.22931 in reported costs and $0.73757 in list-price estimates. The race cost more than Auto on every fixture in this retry.
