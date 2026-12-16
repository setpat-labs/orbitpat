"""The window and the turn-by-turn logic behind it.

Slow work runs in a thread through work(). Its result comes back through a queue that pump() reads
on the Tk thread. `turn` numbers every request, so a result that arrives after the user has moved
on is dropped.
"""

import array
import math
import os
import queue
import re
import select
import subprocess as sp
import textwrap
import threading
import time
import tkinter as tk

from . import SCREEN_NAME, agent, audio, models, processes
from .config import VOICES
from .router import TIERS, pick_tier
from .scene import BG, DIM, TEAL, WHITE, Scene, label, roundbox
from .speech import HERMES_SAMPLES, MOON_SAMPLE, Speech

RESTING = ("idle", "review", "done", "error")
MIC_SECONDS = 12
AUTO_TURN_SECONDS = 20
AUTO_SESSION_SECONDS = 300
MAX_QUESTION = 250
STOP_WORDS = r"\b(?:stop|stopped|end conversation|end chat|end auto|quit listening)\b"
SPEAKERS_MUTED = "Speakers muted  •  Unmute to hear replies"
STATUS = {
    "idle": "Ready for launch",
    "recording": "Listening",
    "hearing": "Transcribing",
    "review": "Check your words",
    "thinking": "Thinking locally",
    "talking": "Making speech",
    "playing": "Speaking",
    "done": "Reply ready",
    "error": "Standing by",
}


class Button:
    def __init__(self, cv, x, y, w, h, text, action, primary=False, size=16):
        self.cv = cv
        self.box = roundbox(cv, x, y, w, h, 17, "#162e46")
        self.title = label(cv, x + w / 2, y + h / 2, text, size, WHITE, True, "center")
        self.set(text, primary)
        for item in (self.box, self.title):
            cv.tag_bind(item, "<ButtonPress-1>", lambda event: action())
            cv.tag_bind(item, "<Enter>", lambda event: cv.config(cursor="hand2"))
            cv.tag_bind(item, "<Leave>", lambda event: cv.config(cursor=""))

    def set(self, text, primary=False, disabled=False):
        fill = "#102238" if disabled else TEAL if primary else "#162e46"
        colour = "#658099" if disabled else "#04202c" if primary else WHITE
        self.cv.itemconfig(self.box, fill=fill)
        self.cv.itemconfig(self.title, text=text, fill=colour)

    def show(self, visible):
        for item in (self.box, self.title):
            self.cv.itemconfigure(item, state="normal" if visible else "hidden")


class App:
    def __init__(self, config):
        self.config = config
        self.speech_engine = Speech(config)
        self.hermes = agent.Hermes(config)
        self.ask_model = models.backend(config).ask
        self.hermes_reply = self.hermes.reply
        self.mic_status = audio.mic_status
        self.muted = audio.muted
        processes.closing.clear()

        # Tabs, left to right: Hermes first, then the models that answer one question.
        slots = ["quick", "everyday", "deep"]
        if config.model_path("creative"):
            slots.append("creative")
        self.slots = slots
        self.modes = [*slots, "hermes"]

        self.events = queue.Queue()
        self.mode = "hermes"
        self.state = "idle"
        self.speech = True
        self.voices = config.installed_voices()
        self.voice_name = config.voice if config.voice in self.voices else self.voices[0]
        self.history = []
        self.words = self.source = self.response = ""
        self.wav = b""
        self.turn = 0
        self.mic = None
        self.mic_level = 0.0
        self.started = 0.0
        self.was_muted = False
        self.levels = []
        self.voice_start = 0.0
        self.policy = "auto"
        self.last_tier = self.turn_tier = None
        self.route_reason = ""
        self.checking = False
        self.saved_view = None
        self.auto = False
        self.auto_started = 0.0
        self.auto_handle = None
        self.voice_menu = self.policy_menu = None

        self.root = tk.Tk(className=SCREEN_NAME)
        self.root.title(f"{SCREEN_NAME}   •   Local ship computer")
        self.root.geometry("1184x680+42+26")
        self.root.resizable(False, False)
        self.cv = tk.Canvas(self.root, width=1184, height=680, highlightthickness=0, bg=BG)
        self.cv.pack()
        self.scene = Scene(self.cv)
        self._build()
        self._bind()
        self.clear()
        self.set_mode("hermes")
        self.timers = {}
        self.pump()
        self.animate()

    # Layout

    def _build(self):
        cv = self.cv
        label(cv, 40, 47, SCREEN_NAME.lower() + ".", 33, TEAL, True)
        cv.create_line(38, 93, 1144, 93, fill="#254158", width=1)
        cv.create_line(38, 624, 1144, 624, fill="#254158")
        label(cv, 37, 651, "OFFLINE VOICE ASSISTANT", 13, DIM, True)
        self.footnote = label(cv, 1150, 651, "", 14, DIM, anchor="e")

        self.tabs = {}
        places = [(500, 150, "hermes")] + [(676 + 118 * i, 112, slot) for i, slot in enumerate(self.slots)]
        for x, width, mode in places:
            action = lambda mode=mode: self.set_mode(mode)  # noqa: E731
            self.tabs[mode] = Button(cv, x, 128, width, 46, mode.title(), action, size=14)
        self.group_hermes = label(cv, 500, 111, "MEMORY  •  AUTO", 12, DIM, True)
        self.group_once = label(cv, 676, 111, "ASK ONCE  •  ONE MODEL  •  NO MEMORY", 12, DIM, True)
        self.auto_hint = label(cv, 277, 82, "", 12, DIM, False, "center")

        self.auto_button = Button(cv, 185, 26, 185, 45, "Start Auto", self.toggle_auto)
        self.checker = Button(cv, 393, 26, 151, 45, "Check audio", self.audio_check, size=15)
        self.reset = Button(cv, 558, 26, 168, 45, "Clear chat", self.reset_chat, size=15)
        self.speaker = Button(cv, 744, 26, 170, 45, "Voice", self.choose_voice, size=15)
        self.full = Button(cv, 927, 26, 119, 45, "Full screen", self.toggle_fullscreen, size=14)
        Button(cv, 1059, 26, 86, 45, "Exit", self.close)
        self.route_button = Button(cv, 931, 185, 210, 44, "Model: Auto ▾", self.choose_policy, size=15)

        self.badge = label(cv, 500, 208, "", 16, TEAL, True)
        self.heading = label(cv, 500, 253, "", 29, WHITE, True)
        self.body = label(cv, 500, 293, "", 22, "#d7e9f9", False, "nw", width=628)
        self.status = label(cv, 256, 528, "", 22, WHITE, True, "center")
        self.hint = label(cv, 256, 564, "", 15, DIM, False, "center")
        self.topline = label(cv, 500, 489, "", 15, DIM)
        self.left = Button(cv, 500, 525, 294, 66, "Hold to talk", self.action, True, 20)
        self.right = Button(cv, 808, 525, 302, 66, "Try a sample", self.secondary, False, 19)

    def _bind(self):
        root = self.root
        root.bind("<Escape>", lambda event: self.stop_auto() if self.auto else self.close())
        root.bind("<ButtonRelease-1>", lambda event: self.release())
        root.bind("<FocusOut>", lambda event: self.on_blur())
        root.bind("<Unmap>", lambda event: self.on_blur() if event.widget == root else None)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def text(self, item, value):
        self.cv.itemconfig(item, text=value)

    def show(self, state, title, body):
        self.state = state
        processes.note(f"{state}: {title}")
        self.text(self.heading, title)
        for size in range(22, 12, -1):
            self.cv.itemconfig(self.body, text=body, font=("Noto Sans", -size))
            if self.cv.bbox(self.body)[3] < 467:
                break
        self.refresh()

    def speaker_name(self):
        """Who is answering: Hermes itself, or the app on behalf of a single model."""
        return "Hermes" if self.mode == "hermes" else SCREEN_NAME

    def refresh(self):
        hermes, state = self.mode == "hermes", self.state
        muted = self.speech and state in ("idle", "error", "review") and self.muted()
        if hermes:
            origin, name = "", "HERMES"
        else:
            origin, name = "ASK ONCE     /     ", self.config.label(self.mode).upper()
        place = "SYNTHETIC AUDIO" if self.source == "sample" else "ON DEVICE"
        self.text(self.badge, f"{origin}{name}     /     {place}")
        self.text(self.auto_hint, "" if hermes or self.auto or self.checking else "Auto works in Hermes")
        if self.checking:
            note = "Test words stay out of chat"
        else:
            note = "Recent turns in memory" if hermes else "Ask once  •  No memory"
        self.text(self.footnote, "English  •  " + note)

        self.checker.set("Back to chat" if self.checking else "Check audio", self.checking, state not in RESTING)
        self.reset.set("Clear chat", False, self.checking)
        for mode, tab in self.tabs.items():
            tab.set(mode.title(), not self.checking and mode == self.mode, self.checking)
        voice = f"Voice: {self.voice_name.title()} ▾" if self.speech else "Text only ▾"
        self.speaker.set(voice, False, self.auto or state not in RESTING)
        ready = hermes and not self.checking and state in ("idle", "error", "done")
        self.auto_button.set("Stop Auto" if self.auto else "Start Auto", self.auto, not self.auto and not ready)
        window = "Window" if self.root.attributes("-fullscreen") else "Full screen"
        self.full.set(window)
        self.text(self.hint, "Mic level   •   12 s limit" if state == "recording" else "Mic idle")
        self.text(self.status, STATUS[state])

        if state in ("idle", "error"):
            self.left.set("Hold to talk", True)
            self.right.set("Try a sample")
            advice = "Keep private details out of prompts. Review before sending."
            self.text(self.topline, SPEAKERS_MUTED if muted else advice)
        elif state == "recording":
            self.left.set("Release to finish", True)
            self.right.set("Recording", False, True)
        elif state == "review":
            self.left.set("Ask " + self.speaker_name(), True)
            self.right.set("Discard")
            self.text(self.topline, SPEAKERS_MUTED if muted else "If any words are wrong, discard and try again.")
        elif state == "done":
            if not hermes:
                again = "New question"
            else:
                again = "Next sample" if self.source == "sample" and len(self.history) == 2 else "Hold to reply"
            self.left.set(again, True)
            self.right.set("Play reply" if self.wav else "Read on screen", False, not self.wav)
            if self.was_muted and self.wav:
                advice = "Speakers muted  •  Unmute to hear the reply"
            elif hermes:
                advice = "Hermes remembers up to four exchanges. Clear chat to reset."
            else:
                advice = "Check important answers before using them."
            self.text(self.topline, advice)
        else:
            self.left.set("Working…", False, True)
            self.right.set("Local only", False, True)
            self.text(self.topline, "One model in memory. No remote AI service.")

        if self.checking:
            self.show_check()
        if self.auto:
            self.show_auto(window)
        self.show_route()

    def show_auto(self, window):
        self.text(self.footnote, "Local only   •   5 min session limit")
        self.text(self.hint, "Mic live" if self.state == "recording" else "Mic off")
        if self.state == "hearing" and self.cv.itemcget(self.heading, "text") == "Getting ready":
            self.text(self.status, "Preparing mic")
        waiting = "Listening again in a moment…"
        busy = "Mic off while I reply. Say “Stop listening” on the next turn."
        self.text(self.topline, waiting if self.state == "done" else busy)
        for mode, tab in self.tabs.items():
            tab.set(mode.title(), False, True)
        self.checker.set("Check audio", False, True)
        self.reset.set("Clear chat", False, True)
        self.full.set(window, False, True)
        self.left.set("Stop Auto", True)
        self.right.set("Hands-free", False, True)

    def clear(self):
        self.turn += 1
        self.words = self.source = ""
        self.wav = b""
        if self.mode == "hermes":
            body = (
                "Model Auto picks a local model for each question. Choose Start Auto for hands-free chat, "
                "or hold to talk and review your words."
            )
        else:
            body = (
                "One question, one short answer from this model. No memory and no Hermes. "
                "Hold to speak, or try a sample about Mars."
            )
        self.show("idle", "Where shall we go?", body)

    def set_mode(self, mode):
        if self.checking or self.auto or self.state not in RESTING:
            return
        if self.mode != mode:
            self.reset_chat()
        self.mode = mode
        if self.state == "idle":
            self.clear()
        self.refresh()

    def toggle_fullscreen(self):
        if not self.auto and self.state in RESTING:
            self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

    def reset_chat(self):
        if self.state not in RESTING or self.auto or self.checking:
            return
        self.last_tier = self.turn_tier = None
        self.route_reason = self.response = ""
        self.history.clear()
        self.hermes.stop()
        self.clear()

    # Menus

    def _menu(self):
        colours = dict(bg="#10293f", fg=WHITE, activebackground=TEAL, activeforeground=BG)
        return tk.Menu(self.root, tearoff=0, font=("Noto Sans", -18), **colours)

    @staticmethod
    def _ticked(chosen, text):
        return ("✓  " if chosen else "    ") + text

    def choose_voice(self):
        if self.auto or self.state not in RESTING:
            return
        if self.voice_menu:
            self.voice_menu.destroy()
        menu = self.voice_menu = self._menu()
        for name in self.voices:
            title = self._ticked(self.speech and name == self.voice_name, f"{name.title()}   /   {VOICES[name][1]}")
            menu.add_command(label=title, command=lambda name=name: self.select_voice(name))
        if not self.checking:
            title = self._ticked(not self.speech, "Text only")
            menu.add_command(label=title, command=lambda: self.select_voice(None))
        menu.tk_popup(self.root.winfo_rootx() + 745, self.root.winfo_rooty() + 77)

    def select_voice(self, name):
        if self.auto or self.state not in RESTING:
            return
        self.speech = name is not None
        if name:
            self.voice_name = name
        if self.state == "done" and self.speech and self.response:
            self.speak("Changing voice")
        else:
            self.refresh()

    def can_select(self):
        return self.mode == "hermes" and not self.auto and not self.checking and self.state in RESTING

    def set_policy(self, value):
        if self.can_select() and value in ("auto", *TIERS):
            self.policy = value
            self.refresh()

    def tier_names(self, tier):
        slot = TIERS[tier]
        return slot.title(), self.config.label(slot)

    def choose_policy(self):
        if not self.can_select():
            return
        if self.policy_menu:
            self.policy_menu.destroy()
        menu = self.policy_menu = self._menu()
        for key in ("auto", *TIERS):
            title = "Auto   /   By question" if key == "auto" else "   /   ".join(self.tier_names(key))
            menu.add_command(
                label=self._ticked(key == self.policy, title), command=lambda key=key: self.set_policy(key)
            )
        menu.tk_popup(self.root.winfo_rootx() + 872, self.root.winfo_rooty() + 232)

    def show_route(self):
        visible = self.mode == "hermes" and not self.checking
        self.route_button.show(visible)
        if not visible:
            return
        choice = "Auto" if self.policy == "auto" else self.tier_names(self.policy)[0]
        self.route_button.set(f"Model: {choice} ▾", False, not self.can_select())
        title = "HERMES   /   ON DEVICE"
        if self.state == "review":
            preview = pick_tier(self.words, self.history, self.last_tier, self.policy)[0]
            title = "NEXT   /   " + "   •   ".join(self.tier_names(preview)).upper()
        elif self.state in ("thinking", "talking", "playing", "done") and self.turn_tier:
            title = "HERMES   /   " + "   •   ".join(self.tier_names(self.turn_tier)).upper()
            if self.state == "thinking" and not self.auto:
                self.text(self.topline, self.route_reason + "   •   Local only")
        elif self.auto:
            title = "AUTO   /   HERMES   •   " + self.voice_name.upper()
        if self.source == "sample":
            title = "SAMPLE   /   " + title.split("/")[-1].strip()
        self.text(self.badge, title)

    # Push to talk, samples and replies

    def work(self, key, function):
        turn = self.turn

        def job():
            try:
                self.events.put((turn, key, function()))
            except Exception as error:  # Any failure becomes a message on screen.
                processes.note(f"{key} failed: {type(error).__name__}: {error}")
                self.events.put((turn, "fail", key))

        threading.Thread(target=job, daemon=True).start()

    def action(self):
        if self.auto:
            self.stop_auto()
            return
        if self.state == "review":
            self.ask()
            return
        if self.state == "done":
            if self.mode != "hermes":
                self.clear()
                return
            if self.source == "sample" and len(self.history) == 2:
                self.sample_start()
                return
        if self.state in ("idle", "error", "done"):
            self.record()

    def record(self):
        self.turn += 1
        self.words, self.wav = "", b""
        self.source = "check" if self.checking else "mic"
        device, message = self.mic_status()
        if message:
            self.show("error", "Check the microphone", message)
            return
        self.mic_level = 0.0
        try:
            recorder = processes.start([*audio.CAPTURE, "--device=" + device], stdout=sp.PIPE)
        except OSError:
            self.show("error", "No microphone available", "Check your input device in Audio Settings.")
            return
        self.mic, self.started = recorder, time.monotonic()
        deadline = self.started + MIC_SECONDS
        advice = "The bars show your mic level. Hold through the last word, then release."
        self.show("recording", "I’m listening.", advice)
        self.work("pcm", lambda: self._collect(recorder, deadline))

    def _collect(self, recorder, deadline):
        limit = MIC_SECONDS * audio.RATE * 2
        raw = bytearray()
        try:
            while len(raw) < limit and not processes.closing.is_set() and time.monotonic() < deadline:
                if not select.select([recorder.stdout], [], [], 0.08)[0]:
                    continue
                chunk = os.read(recorder.stdout.fileno(), min(3200, limit - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
                pcm = array.array("h", chunk[: len(chunk) // 2 * 2])
                if pcm:
                    rms = (sum(x * x for x in pcm) / len(pcm)) ** 0.5
                    self.mic_level = min(1.0, max(0.0, (20 * math.log10(max(1, rms) / 32768) + 60) / 54))
            return bytes(raw[: len(raw) // 2 * 2])
        finally:
            if recorder.poll() is None:
                recorder.terminate()
            try:
                recorder.wait(timeout=0.4)
            except sp.TimeoutExpired:
                recorder.kill()
                recorder.wait()
            recorder.stdout.close()
            self.mic_level = 0.0
            processes.children.discard(recorder)

    def release(self):
        if not self.auto and self.mic is not None and self.mic.poll() is None:
            self.mic.terminate()

    def hermes_sample(self, index):
        return audio.to_pcm(self.speech_engine.voice(HERMES_SAMPLES[index], self.voice_name))

    def moon_sample(self):
        return audio.to_pcm(self.speech_engine.voice(MOON_SAMPLE, self.voice_name))

    def sample_start(self):
        self.clear()
        self.source = "sample"
        note = "Whisper is transcribing a synthetic recording. Your microphone stays off."
        self.show("hearing", "Listening to a sample", note)
        hear = self.speech_engine.hear
        if self.mode == "hermes":
            index = 1 if self.history else 0
            self.work("heard", lambda: hear(self.hermes_sample(index)))
        else:
            self.work("heard", lambda: hear(self.moon_sample()))

    def secondary(self):
        if self.auto:
            return
        if self.checking:
            self.check_speakers()
        elif self.state in ("idle", "error"):
            self.sample_start()
        elif self.state == "review":
            self.clear()
        elif self.state == "done" and self.wav:
            self.playback()

    def ask(self):
        if self.checking or self.state != "review" or not audio.valid_words(self.words):
            return
        words = self.words
        if self.mode != "hermes":
            slot = self.mode
            style = "Answer in one sentence, naming both."
            if self.source != "sample":
                style = "Reply briefly, in at most two short sentences."
            processes.note(f"asking {self.config.label(slot)}")
            self.show("thinking", "On it.", words)
            temperature = 0.6 if slot == "creative" else 0.0
            self.work("answer", lambda: self.ask_model(slot, f"{words} {style}", temperature))
            return
        tier, reason = pick_tier(words, self.history, self.last_tier, self.policy)
        if self.policy == "auto" and not self._has_model(tier) and self._has_model("balanced"):
            tier, reason = "balanced", "Selected model unavailable"
        self.turn_tier, self.route_reason = tier, reason
        recent = list(self.history)
        processes.note(f"asking Hermes with {self.config.label(TIERS[tier])}")
        self.show("thinking", "Hermes is thinking", words)
        self.work("answer", lambda: self.hermes_reply(words, recent, tier))

    def _has_model(self, tier):
        return self.config.model_path(TIERS[tier]).is_file()

    def speak(self, title):
        response, name = self.response, self.voice_name
        self.show("talking", title, response)
        self.work("voice", lambda: self.speech_engine.voice(response, name))

    def playback(self):
        self.was_muted = self.muted()
        if self.was_muted:
            if self.auto:
                self.stop_auto("Speakers muted", self.response)
            else:
                self.reply_ready()
            return
        wav = self.wav
        self.levels, self.voice_start = audio.envelope(wav), time.monotonic()
        self.show("playing", self.speaker_name(), self.response)
        self.work("played", lambda: audio.play(wav))

    def reply_ready(self):
        self.show("done", self.speaker_name(), self.response)

    # Hands-free turns

    def toggle_auto(self):
        if self.auto:
            self.stop_auto()
            return
        if self.checking or self.state not in ("idle", "error", "done"):
            return
        if self.mode != "hermes":
            self.show(
                "idle",
                "Start Auto needs Hermes",
                "Choose Hermes for hands-free chat. Hermes remembers recent turns and picks Quick, Everyday or "
                "Deep for each question. These tabs answer one question at a time.",
            )
            return
        if not self.speech or self.muted():
            self.show("error", "Choose a voice", "Select a voice and unmute the speakers before starting Auto.")
            return
        self.auto = True
        self.auto_started = time.monotonic()
        self.listen_next()

    def stop_auto(self, reason="Auto stopped", detail="The mic is off. Start Auto again or hold to talk."):
        if not self.auto:
            return
        self.auto = False
        self.turn += 1
        if self.auto_handle is not None:
            self.root.after_cancel(self.auto_handle)
            self.auto_handle = None
        # Keep the loaded model, unless it is busy with an answer nobody wants any more.
        processes.kill_all(keep=None if self.state == "thinking" else self.hermes.process)
        self.mic_level = 0.0
        self.source = self.words = ""
        self.wav = b""
        self.show("idle", reason, detail)

    def on_blur(self):
        if self.auto:
            self.stop_auto("Auto paused", f"{SCREEN_NAME} lost focus. The mic is off.")
        else:
            self.release()

    def listen_next(self):
        self.auto_handle = None
        if not self.auto:
            return
        if self.root.focus_displayof() is None:
            self.stop_auto("Auto paused", f"Select {SCREEN_NAME} to start again.")
            return
        if time.monotonic() - self.auto_started >= AUTO_SESSION_SECONDS:
            self.stop_auto("Session complete", "Five minutes elapsed. Start Auto again to continue.")
            return
        if self.muted():
            self.stop_auto("Speakers muted", "Unmute the output before you restart Auto.")
            return
        device, message = self.mic_status()
        if message:
            self.stop_auto("Check the microphone", message)
            return
        self.turn += 1
        self.source, self.words, self.wav = "auto", "", b""
        note = "Wait for Listening, then speak. Pause after your question to send it to Hermes."
        self.show("hearing", "Getting ready", note)
        try:
            detector = self.speech_engine.start_detector()
        except OSError:
            self.stop_auto("Audio unavailable", "Check audio and try again.")
            return

        def ready():
            if not select.select([detector.stdout], [], [], 8)[0] or detector.stdout.read(1) != b"R":
                raise RuntimeError("the speech detector did not start")
            return detector, device

        self.work("armed", ready)

    def start_capture(self, detector, device):
        if not self.auto or self.muted() or self.mic_status() != (device, ""):
            self.stop_auto("Check audio", "The audio device changed. Start Auto again.")
            return
        try:
            recorder = processes.start([*audio.CAPTURE, "--device=" + device], stdout=sp.PIPE, bufsize=0)
        except OSError:
            self.stop_auto("Mic unavailable", "Check the input in Audio Settings.")
            return
        self.mic, self.started = recorder, time.monotonic()
        note = "Speak naturally. A short pause sends your words to Hermes. Say “Stop listening” to finish."
        self.show("recording", "I’m listening.", note)
        self.work("segment", lambda: self._listen(recorder, detector))

    def _listen(self, recorder, detector):
        """Records until the speaker pauses. Returns (outcome, samples)."""
        heard, frame, first = bytearray(), bytearray(), None
        start = time.monotonic()
        try:
            while not processes.closing.is_set():
                if time.monotonic() - start >= AUTO_TURN_SECONDS:
                    return "timeout", None
                if not select.select([recorder.stdout], [], [], 0.3)[0]:
                    continue
                piece = os.read(recorder.stdout.fileno(), 1024 - len(frame))
                if not piece:
                    raise RuntimeError("the microphone stopped")
                frame.extend(piece)
                if len(frame) < 1024:
                    continue
                samples = array.array("h", frame)
                self.mic_level = min(1.0, (sum(x * x for x in samples) / 512) ** 0.5 / 3100)
                heard.extend(frame)
                detector.stdin.write(frame)
                frame.clear()
                if not select.select([detector.stdout], [], [], 2)[0]:
                    raise RuntimeError("the speech detector stopped")
                mark = detector.stdout.read(1)
                if not mark:
                    raise RuntimeError("the speech detector stopped")
                if mark == b"V" and first is None:
                    first = max(0, len(heard) - 25600)  # Keep 0.8 s before the first word.
                if first is not None and len(heard) - first > 13 * audio.RATE * 2:
                    return "long", None
                if mark == b"E":
                    return "speech", bytes(heard[first or 0 :])
            raise RuntimeError("closing")
        finally:
            self.mic_level = 0.0
            for process in (recorder, detector):
                if process.poll() is None:
                    process.kill()
                process.wait()
                processes.children.discard(process)
                if process.stdin:
                    process.stdin.close()
                process.stdout.close()

    def auto_event(self, key, data):
        """Handles a result during Auto. False means pump() should treat it as usual."""
        if key == "armed":
            self.start_capture(*data)
        elif key == "segment":
            outcome, pcm = data
            if outcome == "timeout":
                self.stop_auto("Auto paused", "No complete question in 20 seconds. The mic is off.")
            elif outcome == "long":
                self.stop_auto("Try a shorter question", "That turn was too long. Nothing was sent.")
            else:
                self.show("hearing", "Transcribing", "The microphone is off while Whisper checks your words.")
                self.work("heard", lambda: self.speech_engine.hear(pcm))
        elif key == "heard":
            text = " ".join(data.split())
            if re.search(STOP_WORDS, re.sub("[^a-z ]", "", text.lower())):
                self.stop_auto()
            elif not audio.valid_words(text) or len(text) > MAX_QUESTION:
                self.stop_auto("No clear question", "Nothing was sent. Try again or use push-to-talk.")
            else:
                self.words = text
                self.show("review", "You asked", text)
                self.ask()
        elif key == "played":
            self.show("done", "Hermes", self.response)
            self.auto_handle = self.root.after(650, self.listen_next)
        elif key == "fail":
            spoken = data in ("voice", "played") and self.response
            self.stop_auto("Auto paused", self.response if spoken else "Check audio or try again with push-to-talk.")
        else:
            return False
        return True

    # Audio check

    def audio_check(self):
        if self.auto or self.state not in RESTING:
            return
        self.turn += 1
        if self.checking:
            self.checking = False
            state, title, body, self.words, self.wav, self.source = self.saved_view
            self.saved_view = None
            self.show(state, title, body)
            return
        title, body = (self.cv.itemcget(item, "text") for item in (self.heading, self.body))
        self.saved_view = (self.state, title, body, self.words, self.wav, self.source)
        self.checking = True
        self.words, self.wav, self.source = "", b"", "check"
        advice = (
            f"Choose Play test to hear {SCREEN_NAME}. Then hold the mic button, say “What is the capital of China?” "
            "and release. You can check the words here without sending them to Hermes."
        )
        self.show("idle", "Check audio", self.mic_status()[1] or advice)

    def check_speakers(self):
        if self.state not in ("idle", "error"):
            return
        if self.muted():
            advice = (
                "The output is muted or unavailable. Select and unmute the speakers in Audio Settings, "
                "then choose Play test again."
            )
            self.show("error", "Check the speakers", advice)
            return
        phrase, name = f"{SCREEN_NAME} is ready.", self.voice_name
        self.show("talking", "Preparing the test", f"The microphone stays off. Listen for “{phrase}”")
        self.work("test_voice", lambda: self.speech_engine.voice(phrase, name))

    def show_check(self):
        self.text(self.badge, "AUDIO CHECK     /     LOCAL ONLY")
        if self.state in ("idle", "error"):
            self.text(self.status, "Audio check")
            self.left.set("Hold to test mic", True)
            self.right.set("Play test")
            quiet = "Speakers muted  •  Unmute to hear the test"
            note = "No model call. Back to chat discards test words."
            self.text(self.topline, quiet if self.muted() else note)
        elif self.state != "recording":
            self.text(self.topline, "No model call. No recording saved.")

    # Results and frames

    def pump(self):
        while not self.events.empty():
            turn, key, data = self.events.get()
            if turn == self.turn and not (self.auto and self.auto_event(key, data)):
                self.handle(key, data)
        self.timers["pump"] = self.root.after(70, self.pump)

    def handle(self, key, data):
        if key == "test_voice" and self.checking:
            if self.muted():
                self.show("error", "Speakers muted", "Unmute the output and choose Play test again.")
                return
            self.levels, self.voice_start = audio.envelope(data), time.monotonic()
            self.show("playing", "Playing a test", f"{SCREEN_NAME} is ready.")
            self.work("test_played", lambda: audio.play(data))
        elif key == "test_played" and self.checking:
            advice = (
                f"If you heard “{SCREEN_NAME} is ready”, hold the mic button and say “What is the capital of China?” "
                "Otherwise check the output in Audio Settings."
            )
            self.show("idle", f"Did you hear {SCREEN_NAME}?", advice)
        elif key == "fail" and data in ("test_voice", "test_played"):
            self.show("error", "Sound test failed", "Check your speaker output and the local voice files.")
        elif key == "pcm":
            if len(data) < 9600 or max(memoryview(data).cast("h"), default=0) < 140:
                self.show("error", "I didn’t catch that.", "Hold a little longer, or check your input level.")
                return
            self.show("hearing", "Turning speech into text", "Whisper is working on this device.")
            self.work("heard", lambda: self.speech_engine.hear(data))
        elif key == "heard":
            self.heard(data)
        elif key == "answer" and not self.checking:
            self.response = textwrap.shorten(data, width=250, placeholder="…")
            if self.mode == "hermes":
                self.last_tier = self.turn_tier
                self.history.append({"role": "user", "content": self.words})
                self.history.append({"role": "assistant", "content": self.response})
                del self.history[:-8]
            if self.speech:
                self.speak(self.speaker_name())
            else:
                self.reply_ready()
        elif key == "voice":
            self.wav = data
            self.playback()
        elif key == "played":
            self.reply_ready()
        elif key == "fail" and data in ("voice", "played"):
            self.show("done", SCREEN_NAME, self.response)
            self.text(self.topline, "Speech unavailable. You can still read the reply.")
        else:
            advice = "Check the input and model files. Nothing was sent online."
            self.show("error", "Let’s try that again.", advice)

    def heard(self, words):
        if not audio.valid_words(words):
            advice = (
                "Check the microphone level. Hold until the last word and try again. " "Nothing was sent to the model."
            )
            self.show("error", "No clear speech", advice)
        elif len(words) > MAX_QUESTION:
            self.show("error", "Try a shorter question", "Please keep it under 250 characters.")
        elif self.checking:
            self.show("idle", "I heard", words)
        else:
            self.words = words
            self.show("review", "You asked", words)

    def animate(self):
        delay = self.scene.tick(self.state, self.levels, self.voice_start, self.mic_level)
        now = time.monotonic()
        if self.auto and now - self.auto_started >= AUTO_SESSION_SECONDS:
            self.stop_auto("Time limit reached", "The microphone is off. Start Auto to continue.")
        if self.state == "recording" and self.auto:
            left = max(0, AUTO_TURN_SECONDS - int(now - self.started))
            self.text(self.topline, f"Mic live   •   Pause to send   •   {left} s remaining")
        elif self.state == "recording":
            self.text(self.topline, f"Recording    {min(MIC_SECONDS, now - self.started):.1f} / 12 s")
        self.timers["animate"] = self.root.after(delay, self.animate)

    def close(self):
        processes.closing.set()
        self.release()
        self.hermes.stop()
        processes.kill_all()
        for timer in self.timers.values():
            self.root.after_cancel(timer)
        self.root.destroy()

    def run(self):
        self.root.mainloop()
