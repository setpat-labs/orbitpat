"""Records the guided tour: screenshots, narrated clips and subtitles of the real window.

Runs inside the tour container (see run.sh). Mouse, microphone and speakers are virtual, everything behind
them is Orbitpat as installed. Waiting is cut from the clips, so they say nothing about speed.
"""

import argparse
import contextlib
import gc
import io
import os
import re
import subprocess as sp
import sys
import textwrap
import time
import wave
from pathlib import Path
from unittest import mock

from orbitpat import audio, config, processes, ui
from orbitpat.speech import Speech

WINDOW = "1280x800"  # The screen of a Steam Deck.
FILM = "1280x900"  # Leaves a band for the subtitles below the window.
NARRATOR, VISITOR = "joe", "alba"
STYLE = "FontName=Noto Sans,FontSize=9,MarginV=6,MarginL=12,MarginR=12,Outline=0,Shadow=0"


def virtual_sound():
    """Two silent sound cards: what the visitor says reaches the microphone, replies reach the speakers."""
    sp.run(["pulseaudio", "--start", "--exit-idle-time=-1"], check=True, stderr=sp.DEVNULL)
    for name in ("speakers", "visitor"):
        sp.run(["pactl", "load-module", "module-null-sink", f"sink_name={name}"], check=True, stdout=sp.DEVNULL)
    remap = ["module-remap-source", "master=visitor.monitor", "source_name=microphone"]
    sp.run(["pactl", "load-module", *remap], check=True, stdout=sp.DEVNULL)
    sp.run(["pactl", "set-default-sink", "speakers"], check=True)
    sp.run(["pactl", "set-default-source", "microphone"], check=True)


def seconds(wav):
    with wave.open(io.BytesIO(wav)) as f:
        return f.getnframes() / f.getframerate()


def kept(begin, end, cuts):
    """The parts of the recording that stay, as (from, to) pairs. Cuts may overlap."""
    parts, at = [], begin
    for a, b in sorted(cuts):
        if a > at:
            parts.append((at, a))
        at = max(at, b)
    return [*parts, (at, end)]


def time_in_clip(clock, parts):
    """Where a moment of the recording is in the finished clip."""
    return sum(min(b, clock) - a for a, b in parts if a < clock)


class Tour:
    """One clip. A scene calls the methods in order, see scenes.py."""

    def __init__(self, name, out, settings):
        self.name, self.out, self.config = name, Path(out), settings
        self.speech, self.app, self.helper = Speech(settings), None, None
        self.spoken, self.captions, self.cuts, self.shots = [], [], [], 0
        for folder in ("screenshots", "clips", "narration"):
            (self.out / folder).mkdir(parents=True, exist_ok=True)

    # What a scene can do

    def open(self, push=False, first=False):
        """Opens the window and tells the rest of the scene where it is.

        With `push`, Hermes waits for the button. With `first`, nobody has used Orbit here before.
        """
        self.config.file.unlink(missing_ok=True)
        if not first:
            config.start_file(self.config.file)
        with mock.patch("orbitpat.ui.app.names", return_value={"A": "A", "B": "B"}):  # As on a Steam Deck.
            app = self.app = ui.App(self.config)
        app.push_to_talk = push
        app.refresh()
        app.root.geometry(WINDOW + "+0+0")
        app.root.focus_force()
        self.pause(0.5)
        return app

    def say(self, text):
        """Narration. The scene goes on when the sentence is finished."""
        wav = self.voice(text, NARRATOR)
        self.spoken.append((time.time(), wav))
        self.caption(text, seconds(wav))
        self.pause(seconds(wav) + 0.25)

    def ask(self, text, button=None):
        """The visitor speaks, holding `button` down if there is one."""
        wav = self.voice(text, VISITOR)
        if button:
            self.point(button, "mousedown", "1")
            self.wait(lambda: self.app.state == "recording", "the microphone")
            self.pause(0.5)
        player = sp.Popen(["paplay", "--device=visitor", "/dev/stdin"], stdin=sp.PIPE)
        player.stdin.write(wav)
        player.stdin.close()
        self.caption("You: " + text, seconds(wav))
        self.wait(lambda: player.poll() is not None, "the question")
        if button:
            self.pause(0.6)
            sp.run(["xdotool", "mouseup", "1"], check=True)

    def reply(self, title):
        """Waits for the spoken answer, takes a picture and lets it finish."""
        self.caption("(The wait is shortened here.)", 1)
        self.wait(lambda: self.app.state in ("playing", "error"), "the answer", cut=True)
        if self.app.state == "error":
            raise RuntimeError("the window shows an error: " + self.app.view[0])
        begin = time.time()  # It may still be writing the rest.
        self.wait(lambda: not getattr(self.app, "writing", False), "the whole text")
        print("  reply:", self.app.response, flush=True)
        self.shot(title)
        self.wait(lambda: self.app.state != "playing", "the end of the answer")
        self.captions.append((begin, time.time() - begin, "Orbit: " + self.app.response))

    def click(self, button):
        self.point(button, "click", "1")
        self.pause(0.4)

    def setting(self, title, value="", page="settings", shot="", close=True):
        """Opens the settings and clicks on a row, until it has the value if there is one to choose."""
        app = self.app
        if not app.page:
            self.click(app.menu_button)
        if app.page != page:
            self.setting(page.title(), close=False)
        row = next(i for i, row in enumerate(app.rows()) if row.title.startswith(title))
        while not value or app.rows()[row].value != value:
            self.click(f"row{row}")
            if not value:
                break
        if shot:
            self.shot(shot)
        while close and app.page:
            self.click("hint3")

    def shot(self, title):
        self.shots += 1
        path = self.out / "screenshots" / f"{self.name}-{self.shots}-{title}.png"
        grab = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "x11grab",
            "-draw_mouse",
            "0",
            "-video_size",
            WINDOW,
            "-i",
            os.environ["DISPLAY"],
        ]
        sp.run([*grab, "-frames:v", "1", str(path)], check=True)

    def pause(self, length):
        end = time.monotonic() + length
        self.wait(lambda: time.monotonic() >= end, "a pause", limit=length + 5)

    def wait(self, condition, what, cut=False, limit=240):
        """Runs the window until the condition holds. With `cut`, the clip keeps only the first second."""
        begin = time.time()
        while not condition():
            if time.time() > begin + limit:
                raise RuntimeError(f"{self.name}: timed out waiting for {what}")
            if self.app:
                self.app.root.update()
            time.sleep(0.005)
        if cut and time.time() > begin + 1.4:
            self.cuts.append((begin + 1, time.time() - 0.2))

    # How it does it

    def voice(self, text, name):
        """Speech of `text`, kept for the next run. The wait for a new one is cut.

        Narration can come from elsewhere, in another voice: see README.md.
        """
        ready = Path("/narration") / (re.sub(r"\W+", "-", text) + ".wav")
        if name == NARRATOR and ready.exists():
            return ready.read_bytes()
        cache = Path.home() / ".cache/tour" / (re.sub(r"\W+", "-", f"{name} {text}") + ".wav")
        if not cache.exists():
            cache.parent.mkdir(parents=True, exist_ok=True)
            begin = time.time()
            cache.write_bytes(self.speech.voice(text, name))
            self.cuts.append((begin, time.time()))
        return cache.read_bytes()

    def caption(self, text, length):
        self.captions.append((time.time(), length, text))

    def point(self, button, *then):
        left, top, right, bottom = self.app.cv.bbox(button if isinstance(button, str) else button.tag)
        x, y = self.app.root.winfo_rootx(), self.app.root.winfo_rooty()
        self.move(x + (left + right) // 2, y + (top + bottom) // 2 + 8, *then)

    def move(self, x, y, *then):
        """Glides the pointer there, so a viewer can follow it."""
        place = sp.check_output(["xdotool", "getmouselocation", "--shell"], text=True)
        x0, y0 = (int(re.search(axis + r"=(\d+)", place)[1]) for axis in "XY")
        path = []
        for step in range(1, 21):
            part = (step / 20) ** 2 * (3 - step / 10)
            path += ["mousemove", str(round(x0 + (x - x0) * part)), str(round(y0 + (y - y0) * part)), "sleep", "0.02"]
        mover = sp.Popen(["xdotool", *path, "sleep", "0.15", *then])
        self.wait(lambda: mover.poll() is not None, "the pointer")

    @contextlib.contextmanager
    def recording(self):
        cache, recorders = Path.home() / ".cache/tour", {}
        cache.mkdir(parents=True, exist_ok=True)
        screen = ["-f", "x11grab", "-framerate", "25", "-video_size", FILM, "-i", os.environ["DISPLAY"]]
        inputs = {"screen": [*screen, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10"]}
        for source in ("speakers", "visitor"):
            inputs[source] = ["-f", "pulse", "-i", source + ".monitor", "-c:a", "pcm_s16le"]
        for source, options in inputs.items():
            raw = cache / f"{source}.mkv"
            with raw.with_suffix(".log").open("wb") as messages:
                recorders[raw] = sp.Popen(["ffmpeg", "-y", *options, str(raw)], stdin=sp.PIPE, stderr=messages)
        logs = [raw.with_suffix(".log") for raw in recorders]
        self.wait(
            lambda: all("Press [q]" in log.read_text(errors="replace") for log in logs), "the recorders", limit=30
        )
        self.pause(1)
        begin = time.time()
        try:
            yield
            self.pause(0.8)
        finally:
            end = time.time()
            for recorder in recorders.values():
                recorder.communicate(b"q", timeout=60)
            if self.helper:
                self.helper.kill()
            if self.app:
                self.app.close()
                processes.closing.clear()
                self.app = None
                gc.collect()  # Tcl aborts if Python frees the window later, in another thread.
        self.finish(list(recorders), begin, end)

    def finish(self, raws, begin, end):
        """Cuts the waiting out and adds narration and subtitles."""
        # ffmpeg reports on which second of the clock each recording started.
        logs = [raw.with_suffix(".log").read_text(errors="replace") for raw in raws]
        starts = [float(re.search(r"start: (\d+\.\d+)", log)[1]) for log in logs]
        keep = kept(begin, end, self.cuts)

        def clip_time(clock):
            return time_in_clip(clock, keep)

        length, base = clip_time(end), self.out / "narration" / self.name
        track = bytearray(round(length * 22050) * 2)
        for clock, wav in self.spoken:
            with wave.open(io.BytesIO(wav)) as f:
                samples = f.readframes(f.getnframes())
            place = round(clip_time(clock) * 22050) * 2
            track[place : place + len(samples)] = samples
        with wave.open(f"{base}.wav", "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(22050)
            f.writeframes(track)
        subtitles = []
        for i, (clock, spoken, text) in enumerate(self.captions, 1):
            a, b = clip_time(clock), min(length, clip_time(clock + spoken) + 0.2)
            following = clip_time(self.captions[i][0]) if i < len(self.captions) else b
            span = " --> ".join(self.stamp(t) for t in (a, min(b, following)))
            subtitles.append(f"{i}\n{span}\n" + "\n".join(textwrap.wrap(text, 100)) + "\n")
        Path(f"{base}.srt").write_text("\n".join(subtitles))

        def chosen(start):
            return "+".join(f"between(t,{a - start:.3f},{b - start:.3f})" for a, b in keep)

        graph = [
            f"[0:v]fps=25,select='{chosen(starts[0])}',setpts=N/25/TB,subtitles={base}.srt:force_style='{STYLE}'[v]"
        ]
        for i in (1, 2):
            graph.append(f"[{i}:a]aselect='{chosen(starts[i])}',asetpts=N/SR/TB,aresample=48000[a{i}]")
        graph.append("[3:a]aresample=48000[a0];[a0][a1][a2]amix=3:normalize=0,loudnorm=I=-16:TP=-1.5[a]")
        clip = self.out / "clips" / f"{self.name}.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            *(x for raw in raws for x in ("-i", str(raw))),
            "-i",
            f"{base}.wav",
        ]
        cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "20"]
        cmd += ["-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-movflags", "+faststart", str(clip)]
        sp.run(cmd, check=True)
        for raw in raws:
            raw.unlink()
        rate = int(re.findall(r"frame= *(\d+)", logs[0])[-1]) / (end - starts[0])
        print(f"{clip.name}: {length:.1f} s, {self.shots} screenshots, filmed at {rate:.0f} pictures/s", flush=True)

    @staticmethod
    def stamp(t):
        ms = round(t * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def main():
    from scenes import SCENES

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("out", help="folder for screenshots/, clips/ and narration/, one subfolder per scene")
    parser.add_argument("scenes", nargs="*", metavar="SCENE", help="all if none is named: " + ", ".join(SCENES))
    options = parser.parse_args()
    virtual_sound()
    sp.run(["xsetroot", "-solid", "#0b1523", "-cursor_name", "left_ptr"], check=True)
    audio.muted()  # Fails early if the sound server is not there.
    for name in options.scenes or SCENES:
        tour = Tour(name, Path(options.out) / name, config.load())
        (tour.config.data_dir / "conversation.json").unlink(missing_ok=True)  # Every clip starts a new one.
        with tour.recording():
            SCENES[name](tour)


if __name__ == "__main__":
    sys.exit(main())
