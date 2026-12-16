# Photo Finish go/no-go — 2026-12-16

**No-go: stop Photo Finish and polish Instant Help.** The eight-way Ultra-fast race fixed 3/10 regressions; the sequential Nexus Auto baseline fixed 1/10. Median time to a green full suite among successful race runs was 6.34 s. Auto had only one success (13.44 s), which is also the only paired success. The race missed the fix-count threshold; the speed result does not override it.

| Fixture | Ultra-fast race | Cost (USD) | Nexus Auto | Cost (USD) |
|---|---|---:|---|---:|
| boltons-73e22c9 | No green: all diffs malformed | 0.07893 | No green: output limit or malformed diff | 0.02687 |
| boltons-a180020 | Green in 6.34 s | 0.04209 | Green in 13.44 s | 0.00199 |
| boltons-eb65901 | No green: target still failed; duplicate or malformed patches also rejected | 0.03869 | No green: target still failed; malformed, truncated, or duplicate patches also rejected | 0.03177 |
| boltons-1e61524 | Green in 5.86 s | 0.11267 | No green: output limit or malformed diff | 0.04217 |
| boltons-d0a284f | No green: target still failed; other outputs malformed or truncated | 0.12183 | No green: malformed diff or output limit | 0.07001 |
| boltons-609cabe | No green: malformed diff or output limit | 0.08581 | No green: output limit or malformed diff | 0.03866 |
| boltons-766b554 | Green in 6.34 s | 0.12996 | No green: output limit or malformed diff | 0.04781 |
| semver-011d37a | No green: output limit or malformed diff | 0.06105 | No green: malformed diff or output limit | 0.04829 |
| semver-a4b7d33 | No green: malformed diff or output limit | 0.08010 | No green: output limit or malformed diff | 0.08138 |
| semver-9f6894d | No green: malformed diff or output limit | 0.08706 | No green: output limit or malformed diff | 0.08253 |

The fixtures came from public [boltons](https://github.com/mahmoud/boltons) and [python-semver](https://github.com/python-semver/python-semver) history. Each retained the regression test while restoring the pre-fix source. The buggy target had to fail before model calls; the reference full suite had to pass. The reference fix was not included in model context. Each candidate had to pass both the target and the full suite in a network-disabled Docker container. A failed or rejected candidate has no time to green.

The three semver cases initially failed before collection. The benchmark image was updated for pytest coverage options, and the fixtures' in-tree helper symlinks were materialized as byte-identical copies because the sandbox skips symlinks. The table uses the completed, valid semver rerun, not the infrastructure failures or the discarded pilot pair. The seven valid boltons pairs were not rerun.

The scored runs account for $1.30968: $0.47149 reported by Nexus and $0.83819 in list-price estimates. That excludes access probes, the discarded semver pilot, and Aider. Auto sent the Fireworks provider header and accepted only allowlisted served IDs. Its 73 scored calls reported DeepSeek V4.1 Flash 1214, GLM 5.3, or Kimi K3.1 Pro; no routing violations were observed. That does not prove the raw API enforces the header.

Both model access probes returned HTTP 200 (DeepSeek V4.1 Flash Ultra-fast and Kimi K3.1 Pro Ultra-fast). Eight parallel DeepSeek Ultra-fast requests returned HTTP 200 with zero rate-limit responses. Kimi Ultra-fast was not added as a second race round.
