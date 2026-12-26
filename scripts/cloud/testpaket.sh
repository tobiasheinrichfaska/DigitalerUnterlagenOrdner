#!/usr/bin/env bash
# Testpaket aus der CI holen (Edge gibt es nur unter Windows). Nach einer Aenderung an manual_tests/*.md:
#   1. committen, pushen   2. scripts/cloud/testpaket.sh start <zweig>   3. scripts/cloud/testpaket.sh holen <run-id>
# "holen" wartet auf das Artefakt, kopiert es ueber den Checkout und testet es; committen muss man selbst.
# In diesem manuellen Lauf ist test_kit_on_disk_matches_the_sources rot - erwartet, das Paket ist da noch alt.
set -eu
cd "$(dirname "$0")/../.."
R=repos/tobiasheinrichfaska/DigitalerUnterlagenOrdner
case ${1:-} in
  start)
    gh api -X POST "$R/actions/workflows/ci.yml/dispatches" -f ref="$2"; sleep 8
    sha=$(git rev-parse "origin/$2")
    gh api "$R/actions/runs?per_page=20" -q ".workflow_runs[]|select(.head_sha==\"$sha\" and .event==\"workflow_dispatch\")|.id" | head -1 ;;
  holen)
    [ -z "$(git status --short)" ] || { echo "Arbeitsverzeichnis nicht sauber"; exit 1; }
    until id=$(gh api "$R/actions/runs/$2/artifacts" -q '.artifacts[]|select(.name=="testpaket")|.id') && [ -n "$id" ]; do
      [ "$(gh api "$R/actions/runs/$2" -q .status)" != completed ] || { echo "Lauf ohne Testpaket beendet"; exit 1; }
      sleep 20
    done
    d=$(mktemp -d); gh api "$R/actions/artifacts/$id/zip" > "$d/k.zip"; unzip -q "$d/k.zip" -d "$d/k"
    cp -r "$d/k/manual_tests/." manual_tests/; [ ! -d "$d/k/docs" ] || cp -r "$d/k/docs/." docs/
    { grep '^ D ' "$d/k/aenderungen.txt" || true; } | cut -c4- | tr -d '"' | while read -r f; do rm -f -- "$f"; done
    "${BELEG_PYTHON:-/opt/belegvenv/bin/python}" -m pytest -q -p no:cacheprovider tests/test_testkit.py | tail -1
    git status --short ;;
  *) sed -n 2,5p "$0"; exit 2 ;;
esac
