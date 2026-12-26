#!/usr/bin/env bash
# Ganzes lokales Gate einer Cloud-Sitzung (Linux). Aufruf: scripts/cloud/gate.sh [python|web|browser]
# Ohne Angabe laufen alle drei Teile nacheinander. Voraussetzung: CLAUDE.md, "Cloud session (Linux)".
# Ein gruener Lauf hier ist kein Windows-Lauf; der entscheidet im Pull Request.
set -u
cd "$(dirname "$0")/../.."
PY=${BELEG_PYTHON:-/opt/belegvenv/bin/python}
[ -x "$PY" ] || { echo "Python nicht gefunden: $PY (BELEG_PYTHON setzen)"; exit 2; }
export BELEG_PYTHON=$PY PW_CHROMIUM=${PW_CHROMIUM:-/opt/pw-browsers/chromium}
LOG=${GATE_LOG:-$(mktemp -d)}; echo "Protokolle: $LOG"
bad=0

run() { # run <name> <befehl...>: Ergebniszeile zeigen, Fehler merken
  local name=$1; shift
  if "$@" > "$LOG/$name.log" 2>&1; then echo "ok   $name: $(grep -aE '[0-9]+ passed' "$LOG/$name.log" | tail -1)"
  else echo "ROT  $name -> $LOG/$name.log"; grep -aE '^(FAILED|ERROR)|×|✘|Error:' "$LOG/$name.log" | head -20; return 1; fi
}

python_part() { # vier Prozesse; Dateien reihum verteilt, so landet jede Testdatei genau einmal
  local files=(tests/test_*.py) pids=() i j part
  for i in 0 1 2 3; do
    part=(); for ((j = i; j < ${#files[@]}; j += 4)); do part+=("${files[j]}"); done
    run "pytest$i" "$PY" -m pytest -q -p no:cacheprovider "${part[@]}" & pids+=($!)
  done
  for i in "${pids[@]}"; do wait "$i" || bad=1; done
}
web_part() { (cd webui && run eslint npx eslint . && run vitest npx vitest run) || bad=1; }
browser_part() {
  (cd webui && run e2e npx playwright test --trace off && run csp npm run test:csp && run host npm run test:host -- --trace off) || bad=1
}

case ${1:-alle} in
  python) python_part ;; web) web_part ;; browser) browser_part ;;
  alle) python_part; web_part; browser_part ;;
  *) echo "unbekannter Teil: $1"; exit 2 ;;
esac
[ $bad = 0 ] && echo "Gate gruen" || echo "Gate ROT"
exit $bad
