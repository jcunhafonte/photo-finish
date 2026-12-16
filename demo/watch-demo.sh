#!/usr/bin/env bash
# Demo: watch a benign sample with photo-finish.
#
# This script NEVER edits your code for you. It copies a pristine
# sample to a fresh directory, prints instructions, and then hands
# control to `photo-finish watch`. You make the edit; the watcher
# observes it.
#
# Credentials: this demo does not read, write, or prompt for any
# secrets. If your photo-finish setup needs a key, export the one
# you already provisioned before running this script, e.g.:
#
#     export FIREWORKS_NEXUS_API_KEY   # your existing key
#
set -euo pipefail

# Resolve the repo root (this script lives in <repo>/demo/).
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "${script_dir}/.." && pwd)"
sample_src="${script_dir}/watch_sample"

# Destination: a NEW external path. A named destination must NOT
# already exist; omitting the argument uses a fresh mktemp dir.
if [[ $# -ge 1 ]]; then
  dest="$1"
  if [[ -L "${dest}" ]]; then
    echo "error: '${dest}' is a symlink; pass a NEW path that does not exist." >&2
    exit 1
  fi
  if [[ -e "${dest}" ]]; then
    echo "error: '${dest}' already exists; pass a NEW path that does not exist." >&2
    exit 1
  fi
  mkdir -p "${dest}"
else
  dest="$(mktemp -d "${TMPDIR:-/tmp}/photo-finish-demo.XXXXXX")"
fi

# Copy the pristine sample into the new location. Nothing else is
# written anywhere.
cp -R "${sample_src}/." "${dest}/"

photo_finish="${repo_root}/photo-finish"
if [[ ! -x "${photo_finish}" ]]; then
  echo "error: expected an executable at '${photo_finish}'." >&2
  exit 1
fi

cat <<EOF

================================================================
 photo-finish watch demo
================================================================

A pristine copy of the sample now lives at:

    ${dest}

Nothing has been changed for you. Wait until the watcher prints
that it is ready, then open this file in your editor:

    ${dest}/rates.py

Find the line in apply_discount() that subtracts the discount:

    return max(price_cents - discount_cents, 0)

Change the '-' to a '+' so it reads:

    return max(price_cents + discount_cents, 0)

Save the file once. The watcher will notice the change, run:

    pytest tests/test_rates.py::test_discount

and then show the candidate patch it proposes. Watch for the GREEN
timing line that reports how long the candidate took. Do not edit
the file again until the watcher has printed its output; only after
that, if you want to see it go green again, fix the file back. The
watcher is configured with --min-passed 2.

If your photo-finish setup needs a key, export the one you already
provisioned first, e.g.:

    export FIREWORKS_NEXUS_API_KEY   # your existing key

Press Ctrl-C to stop watching.

================================================================

EOF

exec "${photo_finish}" watch \
  --root "${dest}" \
  --source rates.py \
  --min-passed 2 \
  -- pytest tests/test_rates.py::test_discount
