# Guided tour

Records screenshots, short narrated clips and subtitles of the real window, at the size of the Steam Deck's screen. Run it again after the window changes.

The window runs in a container with a virtual screen, mouse, microphone and speakers. Whisper, the voices and the models are the real ones. Orbitpat's own voices speak the narration and the questions. Waiting is cut from the clips, so they say nothing about speed.

## Once: install Orbitpat in the container's volume

This needs Docker and downloads about 14 GB. Read the licences with `./install.sh --list` first.

```sh
docker build --platform linux/amd64 -t orbitpat-tour tools/tour
docker run --rm -it --init --privileged --platform linux/amd64 -v orbitpat-tour-home:/home/deck \
  -v "$PWD":/home/deck/orbitpat:ro -w /home/deck/orbitpat orbitpat-tour ./install.sh --no-launcher
```

`--privileged` lets bubblewrap create its sandbox inside the container. `docker volume rm orbitpat-tour-home` removes the installation.

## Record

```sh
tools/tour/run.sh /tmp/tour                 # every scene
tools/tour/run.sh /tmp/tour talk skins      # only these
ORBITPAT_SOURCE=../other-checkout tools/tour/run.sh /tmp/tour skins
```

Each scene gets a folder with `screenshots/`, `clips/` (MP4 with subtitles) and `narration/` (WAV and SRT). On a Mac, Docker may not be allowed to write to the Desktop. Use another folder and copy the files.

To narrate in another voice, record each sentence that a scene says as a WAV file (mono, 16 bit, 22050 Hz), named after the sentence with a `-` for everything that is not a letter or a digit: `Press-the-button-once-.wav`. Put them in a folder and name it in `TOUR_NARRATION`. Sentences without a file keep Orbitpat's voice.

A scene is a function in [scenes.py](scenes.py). Never commit the videos or the voice files.
