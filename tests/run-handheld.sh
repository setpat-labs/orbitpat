#!/bin/sh
# Reuse the tour's pinned Debian, system Python, Tk and virtual display tools.
set -eu
cd "$(dirname -- "$0")/.."
image=${HANDHELD_IMAGE:-}
if [ -z "$image" ]; then
  image=$(docker build --platform linux/amd64 -q - < tools/tour/Dockerfile)
fi

# Only the tiny manifest below is substituted in the read-only checkout.
exec docker run --rm --init --pull=never --platform linux/amd64 --user 1000:1000 \
  --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:exec,size=1g --tmpfs /home/deck:exec,uid=1000,gid=1000,mode=700,size=1g \
  -e HOME=/home/deck -v "$PWD":/src:ro -v "$PWD/tests/handheld.toml":/src/components.toml:ro \
  -w /src "$image" xvfb-run -a -s "-screen 0 1280x800x24" \
  /usr/bin/python3 -B -m unittest -v "${@:-tests.handheld}"
