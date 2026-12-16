# photo-finish

Reproduce a failing pytest node on a temp copy, ask Fireworks for candidate patches, and keep the first patch that makes the target pass and the full suite pass at least `--min-passed` tests.

This CLI is intended for vetted public fixtures. Do not point it at arbitrary private repositories that might embed secrets.

## Usage

The host needs Python 3.12 with `httpx` installed, plus a local Docker daemon.

Provision a minimal pytest image (Python 3.12 slim with pytest):

    printf 'FROM python:3.12-slim\nRUN pip install --no-cache-dir pytest\n' | docker build -t photo-finish-pytest:local -

The minimal image only includes pytest. Fixtures that need extra packages must add them to the image. The benchmark fixture uses pytest 8.4.2, Hypothesis 6.148.7, pretend 1.0.9, tomli_w 1.2.0, and pytest-cov 6.3.0, and sets `COVERAGE_FILE=/tmp/.coverage`.

Run against a failing node, allowlisting the source files the model may edit:

    python photo_finish.py --root /path/to/repo --test tests/test_mod.py::test_case --source pkg/mod.py --output result.json

Options:

- `--mode race` (default) runs eight lanes concurrently and keeps the first green patch; `--mode auto` tries lanes sequentially. Auto attempts send the provider header, but raw enforcement is unconfirmed; observed non-allowlisted model IDs are disqualified.
- `--min-passed N` requires the full suite to report at least N passed tests.
- `--image` selects the pytest Docker image (default `photo-finish-pytest:local`).
- `--pythonpath` sets `PYTHONPATH` inside the container (default `.`).

Cost caveat: each lane issues a Fireworks request, so `race` can spend up to eight model calls per run. Budgets are conservative reserves, not hard caps: accounting uses `usage.cost` when the provider returns it, and falls back to estimates or the reserve otherwise. `usd_total` in the result reports the aggregate. Set `FIREWORKS_NEXUS_API_KEY` before running.
