#!/usr/bin/env bash
# Creates the adapter's isolated venv ($INTEL_XR_ROOT/local/watch-party-adapter/venv) with the
# hash-pinned requirements. Touches nothing outside that folder. Idempotent.
set -Eeuo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${INTEL_XR_ROOT:-$(cd "$HERE/../../../.." && pwd)}"
VENV="$ROOT/local/watch-party-adapter/venv"
[[ -x "$VENV/bin/python" ]] || python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --require-hashes --only-binary=:all: \
    -r "$HERE/requirements.txt"
"$VENV/bin/python" -m pip check
"$VENV/bin/python" -c 'import websockets; print("websockets", websockets.__version__, "in", __import__("sys").prefix)'
