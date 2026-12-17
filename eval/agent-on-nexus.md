# A coding agent on Nexus hands off a failing test

Recorded 2026-12-17 UTC. Claude Code ran with **Nexus Auto** as its model, through the Fireworks Anthropic-compatible endpoint, with the Photo Finish MCP server attached. The repo was a broken copy of Boltons d0a284f (one curated mutation in `boltons/setutils.py`, confirmed red first).

## Command

    ANTHROPIC_BASE_URL=https://api.fireworks.ai/inference \
    ANTHROPIC_AUTH_TOKEN="$FIREWORKS_NEXUS_API_KEY" ENABLE_TOOL_SEARCH=true \
    claude -p "<the prompt below>" --model auto \
      --mcp-config photo-finish-mcp.json \
      --allowedTools mcp__photo-finish__race_fix Read Edit "Bash(<photo-finish>/.venv/bin/python -m pytest:*)"

Prompt: "The test tests/test_setutils.py::test_iset_scalar_index_multiple_dead_intervals fails in this repo. Use the photo-finish race_fix tool to get a verified fix (root is this directory, source boltons/setutils.py, min_passed 441). Review the patch it returns, apply it with the Edit tool, then confirm by running pytest on tests/test_setutils.py. Be brief."

## What the agent did

1. `mcp__photo-finish__race_fix`
2. `Bash: grep -n "dead_indices\|d_start" ./boltons/setutils.py`
3. `Read`
4. `Edit`
5. `Bash: <photo-finish>/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_setutils.py`

## race_fix result

```json
{
 "fixed": true,
 "seconds_to_green": 5.509,
 "winning_lane": 2,
 "winning_round": 1,
 "lanes_started": 8,
 "usd_modeled": 0.02294,
 "passed_tests": 621,
 "next_step": "Review the patch, then apply each SEARCH/REPLACE block to the named file."
}
```

## Outcome

- The agent applied the patch; `tests/test_setutils.py` passed (28 passed). Photo Finish had already verified the full suite (621 passed) in its sandbox.
- Whole agent session: 7 turns, 20.0 s.
- The agent's own Nexus Auto calls and the race lanes used the same Nexus key.

Agent's closing message:

> Applied the patch and tests pass (28 passed).
> 
> The race_fix patch removed the `+ 1` from `real_index += d_stop - d_start + 1` in `_get_real_index` (`boltons/setutils.py:171`). It's correct: dead intervals are half-open, as the inverse mapping `_get_apparent_index` already uses `d_stop - d_start` (`setutils.py:183`). The candidate passed 621 tests in the sandbox.
