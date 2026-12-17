#!/bin/sh
# System packages for the tests, for a Debian or Ubuntu container.
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  bubblewrap fonts-noto-core fonts-noto-mono python3 python3-tk strace xauth xvfb >/dev/null
# The Wikipedia test makes a tiny ZIM file with the same libzim that the installer downloads.
if [ "$(uname -m)" = x86_64 ]; then
  apt-get install -y -qq --no-install-recommends ca-certificates curl >/dev/null
  python3 -B - <<'PYTHON'
from pathlib import Path
from orbitpat import install

(item,) = next(c for c in install.load_manifest() if c["id"] == "libzim")["file"]
install.fetch(Path("/opt/orbitpat-test"), item)
PYTHON
fi
