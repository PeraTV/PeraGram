#!/bin/sh
set -eu
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
PYTHONPATH="$ROOT/core:$ROOT/native${PYTHONPATH:+:$PYTHONPATH}" exec python3 "$ROOT/linux/peragram_gtk.py" "$@"
