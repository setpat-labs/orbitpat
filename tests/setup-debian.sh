#!/bin/sh
# System packages for the tests, for a Debian or Ubuntu container.
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  bubblewrap ca-certificates curl fonts-noto-core fonts-noto-mono python3 python3-tk strace xauth xvfb >/dev/null
# The Wikipedia test makes a tiny ZIM file with the same libzim that the installer downloads.
python3 -B - <<'PYTHON'
from pathlib import Path
from orbitpat import install

try:
    item = install.hosted_libzim_item()
except install.InstallError as error:
    raise SystemExit(str(error)) from error
install.fetch(Path("/opt/orbitpat-test"), item)
PYTHON
