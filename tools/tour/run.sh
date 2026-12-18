#!/bin/sh
# Records the guided tour. Usage: tools/tour/run.sh FOLDER [SCENE...]
# Needs Docker. ORBITPAT_SOURCE names another checkout to record. The volume orbitpat-tour-home keeps the
# installed models. To fill it, see README.md in this folder. TOUR_NARRATION names a folder of narration.
set -eu
here=$(cd "$(dirname -- "$0")" && pwd)
source=$(cd "${ORBITPAT_SOURCE:-$here/../..}" && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd)
shift
docker build --quiet --platform linux/amd64 --tag orbitpat-tour "$here" >/dev/null
exec docker run --rm --init --privileged --platform linux/amd64 \
  --volume orbitpat-tour-home:/home/deck --volume "$source:/home/deck/orbitpat:ro" \
  --tmpfs /home/deck/Documents:mode=1777 --tmpfs /home/deck/.config:mode=1777 \
  --volume "$here:/tour:ro" --volume "$out:/out" --workdir /home/deck/orbitpat \
  ${TOUR_NARRATION:+--volume "$(cd "$TOUR_NARRATION" && pwd):/narration:ro"} \
  --env PYTHONPATH=/home/deck/orbitpat --env PYTHONDONTWRITEBYTECODE=1 --env PULSE_RUNTIME_PATH=/tmp/pulse \
  orbitpat-tour xvfb-run -a -s "-screen 0 1280x800x24 -noreset" python3 /tour/tour.py /out "$@"
