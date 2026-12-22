# The pinned image of the tests (see .github/workflows/ci.yml), plus a virtual sound card, a screen recorder
# and everything Orbitpat's own installer asks for. The installer needs a normal user.
FROM debian@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
ARG BUILDARCH
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
  bubblewrap ca-certificates curl ffmpeg fonts-noto-core fonts-noto-mono git pulseaudio pulseaudio-utils \
  python3 python3-tk python3-venv x11-xserver-utils xauth xdotool xterm xvfb xz-utils >/dev/null
# Rosetta on an ARM Mac lacks a system call that bubblewrap needs. A native bubblewrap works there.
RUN if [ "$BUILDARCH" = arm64 ] && [ "$(dpkg --print-architecture)" = amd64 ]; then dpkg --add-architecture arm64 && apt-get update -qq && \
  apt-get install -y -qq --no-install-recommends bubblewrap:arm64 >/dev/null; fi
RUN useradd --create-home --uid 1000 deck
USER deck
