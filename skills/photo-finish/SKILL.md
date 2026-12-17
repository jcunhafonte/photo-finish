---
name: photo-finish
description: Diagnose and propose a fix for a reproducible local Python pytest failure. Use when a specific pytest node fails deterministically in a local fixture or approved repo and you need a narrow, reviewable candidate patch. Do not use for vulnerabilities, exploits, or unreproducible/flaky-only failures.
---

# Photo Finish

Propose a minimal, reviewable fix for one reproducible local pytest failure. This skill produces a candidate patch for human review; it does not apply changes, run arbitrary commands, or make release claims.

## Audience and setup

- **Claude:** copy this skill folder (or symlink it) into `.claude/skills/`.
- **Aider:** load this markdown with `/read skills/photo-finish/SKILL.md`.
- **Nexus-connected users:** if a Nexus connection is not already configured, suggest connecting per your existing agent setup. Do not invent new credentials or connection methods.

## Preconditions (all required)

- **Fixture/repo:** use only a vetted public repo or an explicitly approved, non-sensitive, benign fixture. Never use private context or sensitive data.
- **Scope:** not for vulnerabilities, exploits, or security research.
- **Authority and budget:** confirm the caller has authority to run against the target and that a metered budget is approved before any network or model call.
- **Secrets:** never load secret values directly and never place them in logs or outputs. Avoid creating new credentials.
- **Reproducibility:** the failure must be reproducible locally. Capture the failing command and output as evidence.

## Inputs to determine

1. **Narrow failing pytest node** — a single `path::test` node, not a whole suite.
2. **Allowlisted production source** — a repo-relative path to a regular Python production source file (not tests, not generated, not vendored).
3. **Container deps/image and Python path** — the image/dependencies and the Python interpreter path used to run the test.
4. **Explicit paths** — all paths must be nonempty and explicit; refuse to proceed on empty or ambiguous values.

## Run as a tool (preferred)

If the `photo-finish` MCP server is connected (see the README section "Use it from a coding agent"), call `race_fix` with `root` (absolute), `test` (one node) and `source` (allowlisted files). Review the returned patch and ask before applying it.

## Run from the shell

    python /path/to/photo_finish.py --root /path/to/fixture --test tests/test_mod.py::test_case --source pkg/mod.py --mode race --edit-format blocks --max-rounds 2 --output /path/outside/fixture/result.json

- **Python path** means the module import root (the directory placed on `sys.path` / `PYTHONPATH`), not the interpreter binary.
- **Review:** inspect the green candidate and request explicit approval before any edit is applied.
- **Evidence:** keep the failing command and its output as evidence.
- **Stop:** stop when no verified candidate is produced.
- **Auto mode:** optional, and only with an explicit, approved budget.
- **Result:** read the result from the output path outside the fixture.
