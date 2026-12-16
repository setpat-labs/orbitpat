#!/bin/sh
# Runs every test on a virtual screen. An argument sets how often: tests/run.sh 10
set -eu
cd "$(dirname -- "$0")/.."
run=0
while [ "$run" -lt "${1:-1}" ]; do
  run=$((run + 1))
  echo "Run $run of ${1:-1}"
  xvfb-run -a -s "-screen 0 1280x800x24" python3 -B -W error::ResourceWarning -m unittest discover -s tests -t .
done
