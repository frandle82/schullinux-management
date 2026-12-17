#!/bin/bash
# Stabilitätsnachweis: der Browsertest muss N-mal hintereinander bestehen (Standard 10). Kein Lauf wird wiederholt.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
n=${1:-10}; ok=0
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT; diag="${SLMC_DIAG_DIR:-$work/diag}"
for i in $(seq 1 "$n"); do
  start=$SECONDS
  SLMC_DIAG_DIR="$diag/lauf-$i" bash tests/test_browser.sh >/dev/null 2>"$work/lauf-$i.err" && { ok=$((ok+1)); echo "Lauf $i/$n: bestanden ($((SECONDS-start)) s)"; } || { echo "Lauf $i/$n: FEHLGESCHLAGEN"; tail -5 "$work/lauf-$i.err"; exit 1; }
done
echo "Browsertest $ok/$n bestanden."
