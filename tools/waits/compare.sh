#!/bin/sh
# Measures two checkouts in turns on this device, so that neither always runs on the warmer one. See README.md here.
# Usage: tools/waits/compare.sh OUT_FOLDER BEFORE_CHECKOUT AFTER_CHECKOUT [arguments of measure.py, not --runs]
# RUNS=5 sets how often. WAITS_LOCK names a lock file, when several people share the device.
set -eu
here=$(cd "$(dirname -- "$0")" && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd) before=$(cd "$2" && pwd) after=$(cd "$3" && pwd)
shift 3
if [ -n "${WAITS_LOCK:-}" ] && [ -z "${WAITS_LOCKED:-}" ]; then
  export WAITS_LOCKED=1
  exec flock "$WAITS_LOCK" "$here/compare.sh" "$out" "$before" "$after" "$@"
fi
if [ -e "$out/before.json" ] || [ -e "$out/after.json" ]; then
  echo "$out already has results, please name a new folder" >&2
  exit 1
fi
measure() {
  name=$1
  shift
  [ "$name" = before ] && source=$before || source=$after
  (cd "$source" && PYTHONPATH="$source" PYTHONDONTWRITEBYTECODE=1 python3 "$here/measure.py" "$out/$name.json" --add "$@")
}
run=0
while [ "$run" -lt "${RUNS:-5}" ]; do
  run=$((run + 1))
  # The one that begins changes too.
  [ $((run % 2)) = 1 ] && order="before after" || order="after before"
  for name in $order; do
    echo "== round $run, $name"
    measure "$name" "$@" --runs 1 --idle 0 >"$out/last.txt"
    grep "^run" "$out/last.txt"
  done
done
for name in before after; do
  echo
  echo "== $name"
  measure "$name" "$@" --runs 0
done
