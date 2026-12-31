#!/usr/bin/env bash
# Pruefungen eines Standes ansehen und nach test mergen (nur gh api, wie in Cloud-Sitzungen erlaubt).
#   scripts/cloud/pr.sh status <voller sha>
#   scripts/cloud/pr.sh merge <pr-nummer> <voller sha>   nur nach test, nur wenn alles gruen ist
# Eine abgebrochene Zweigregel zaehlt nicht, wenn eine zweite gruen ist (PR-Text direkt nach dem Push geaendert).
set -eu
R=repos/tobiasheinrichfaska/DigitalerUnterlagenOrdner
# muessen gruen sein: Gate = alle Testjobs aus ci.yml, dazu die beiden anderen Workflows
MUSS=('Gate' 'Zweigregel (master nur aus test)' 'analyze (actions)' 'analyze (javascript-typescript)' 'analyze (python)')
runs() { gh api "$R/commits/$1/check-runs?per_page=100" -q '.check_runs[]|[.status,(.conclusion//"-"),.name,.details_url]|@tsv'; }
case ${1:-} in
  status)
    o=$(runs "$2"); echo "$o" | cut -f1,2 | sort | uniq -c
    echo "$o" | grep -vP '^completed\t(success|skipped)\t' || true ;;
  merge)
    o=$(runs "$3")
    [ "$(gh api "$R/pulls/$2" -q .base.ref)" = test ] || { echo "Ziel ist nicht test - nach master nur auf Tobias' Wort"; exit 1; }
    for n in "${MUSS[@]}"; do
      echo "$o" | grep -qF $'completed\tsuccess\t'"$n"$'\t' || { echo "noch nicht gruen: $n"; exit 1; }
    done
    open=$(echo "$o" | grep -vP '^completed\t(success|skipped)\t' | grep -vP '^completed\tcancelled\tZweigregel' || true)
    [ -z "$open" ] || { echo "noch nicht fertig oder rot:"; echo "$open"; exit 1; }
    gh api -X PUT "$R/pulls/$2/merge" -f merge_method=merge -f sha="$3" -q .message ;;
  *) sed -n 2,5p "$0"; exit 2 ;;
esac
