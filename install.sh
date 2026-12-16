#!/bin/sh
# Downloads the models, voices and programs. Try ./install.sh --list first.
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
python=/usr/bin/python3
"$python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null || {
  echo "Python 3.11 or newer is needed at $python." >&2
  exit 1
}
PYTHONPATH="$here" exec "$python" -m orbitpat.install "$@"
