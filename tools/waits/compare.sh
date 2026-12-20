#!/bin/sh
# Measures two checkouts after each other on this device. See README.md in this folder.
# Usage: tools/waits/compare.sh OUT_FOLDER BEFORE_CHECKOUT AFTER_CHECKOUT [arguments of measure.py]
# WAITS_LOCK names a lock file, when several people share the device.
set -eu
here=$(cd "$(dirname -- "$0")" && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd) before=$(cd "$2" && pwd) after=$(cd "$3" && pwd)
shift 3
if [ -n "${WAITS_LOCK:-}" ] && [ -z "${WAITS_LOCKED:-}" ]; then
  export WAITS_LOCKED=1
  exec flock "$WAITS_LOCK" "$here/compare.sh" "$out" "$before" "$after" "$@"
fi
for name in before after; do
  [ "$name" = before ] && source=$before || source=$after
  echo "== $name: $(git -C "$source" log -1 --format='%h %s' 2>/dev/null || echo "$source")"
  (cd "$source" && PYTHONPATH="$source" PYTHONDONTWRITEBYTECODE=1 python3 "$here/measure.py" "$out/$name.json" "$@")
done
