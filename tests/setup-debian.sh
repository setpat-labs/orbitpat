#!/bin/sh
# System packages for the tests, for a Debian or Ubuntu container.
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  bubblewrap fonts-noto-core fonts-noto-mono python3 python3-tk xauth xvfb >/dev/null
