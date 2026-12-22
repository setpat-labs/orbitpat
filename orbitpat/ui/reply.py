"""Shows an answer while it is written, and speaks it one sentence at a time.

Three things run at once: the model writes, the voice turns finished sentences into clips, and the
player plays the clips. Everything they deliver goes through the event queue, so hush() ends the reply
for good: it moves on to the next turn, and what still arrives for this one is dropped.
"""

import queue
import time

from .. import audio
from ..sentences import clean, cut


class Reply:
    def delivery_current(self, pending, *, saved=None):
        """Also called by the worker and player threads. No Tk calls or worker locks."""
        if pending is None:
            return True
        if pending.note_permit is not None and not (
            self.mode == "hermes"
            and pending.note_sources == tuple(self.sources)
            and (saved is not None or self.notes.authorized(pending.note_permit))
        ):
            return False
        if pending.local_answer or pending.recall_sources is not None and pending.recall_sources != tuple(self.sources):
            return False
        if saved is not None:
            if not self.notes.saved_source_current(saved, pending.note_permit, pending.note_files):
                return False
        elif not self.notes.files_current(pending.note_files):
            return False
        if pending.note_generation is not None and not self.notes.current(pending.note_generation):
            return False
        if pending.contact_snapshot is not None and not self.notes.verified_contacts(pending.contact_snapshot):
            return False
        if not self.notes.still_current(pending.note_changes):
            return False
        if pending.store_source is not None:
            return self.delivery_current(pending.store_source, saved=pending.save_receipt)
        return pending.save_receipt is None or self.notes.confirms(pending.save_receipt)

    def stale_reply(self):
        if not self.turns or self.delivery_current(self.turns[-1]):
            return False
        pending = self.turns[-1]
        # An action may already have completed. Drop pending delivery, never retry or undo the action.
        self.response = ""
        if not pending.delivered:  # Revoking a replay must not erase a completed exchange.
            pending.answer = pending.found = ""
            if self.transcript.remove(pending):
                self.transcript.save()
        self.cut_off(failed=True)
        self.chat.draw(self.conversation())
        self.words_view.last = ("", "")
        self.words_view.view.delete("all")  # Hiding this canvas alone retains the old text.
        pending.contact_snapshot = None
        self.retry_voice = False
        self.clips, self.said = [], []
        notice = ("The note changed", "Please check your notes.")
        if self.auto:
            self.listen_next(notice)
        else:
            self.show("error", *notice)
        return True

    def start_reply(self):
        """Before the model gets the question."""
        self.draft = self.response = ""
        self.writing = True
        self.start_voice()

    def start_voice(self):
        """Waits for sentences, unless only text is wanted."""
        self.retry_voice = False
        self.said, self.clips, self.player, self.wav = [], [], None, b""
        self.sentences, self.explained = None, 0.0  # When the explanation of the wait ends, if there is one.
        if not self.speech:
            return
        sentences = self.sentences = queue.Queue()
        turn, name, voice = self.turn, self.voice_name, self.speech_engine.voice

        pending = self.turns[-1] if self.turns and not self.checking else None

        def make_clips():
            voice("", name)  # Loads it while the model thinks.
            while (sentence := sentences.get()) is not None and self.sentences is sentences:
                if not self.delivery_current(pending):
                    return
                self.events.put((turn, "clip", voice(sentence, name)))

        self.work("voiced", make_clips)

    def write(self, text, finished=False):
        """Shows the answer so far and passes its new sentences on to the voice."""
        if self.stale_reply():
            return
        self.response = self.turns[-1].answer = text
        if self.sentences:
            if not text.startswith(" ".join(self.said)):
                self.said = []  # The model failed halfway, and another one starts again.
            new = cut(text, finished)[len(self.said) :]
            self.said += new
            for sentence in new:
                self.sentences.put(sentence)
            if finished:
                self.sentences.put(None)
        if finished:
            self.writing, self.draft = False, ""
        self.chat.draw(self.conversation())
        self.update_view()

    def show_draft(self):
        """Once for everything that arrived since the last time."""
        if self.draft:
            self.write(clean(self.draft))

    def play_clip(self, wav):
        if not wav or self.sentences is None:
            return  # A sentence without words, such as a lone symbol, or the voice has failed since.
        self.clips.append(wav)
        now = time.monotonic()
        if len(self.clips) == 1:
            self.was_muted = self.muted()
            if not self.was_muted:
                self.start_player()
                self.levels, self.voice_start = [], max(now, self.explained)
                if self.voice_start > now:  # The explanation is still heard, so this is not spoken yet.
                    wait = int((self.voice_start - now) * 1000)
                    self.timers["speak"] = self.root.after(wait, self.show_speaking, self.turn)
                else:
                    self.show_speaking(self.turn)
        if self.was_muted:
            return  # The answer is still written to its end, shown and remembered.
        # The animation is silent for as long as this clip came too late.
        self.levels += [0] * (int((now - self.voice_start) * audio.FRAMES) - len(self.levels))
        self.levels += audio.envelope(wav)
        self.player.add(wav)

    def show_speaking(self, turn):
        if turn == self.turn and self.player and self.state in ("thinking", "talking"):
            self.show("playing", self.speaker_name(), self.response)

    def new_player(self):
        player = audio.Player()
        pending = self.turns[-1] if self.turns and not self.checking else None
        turn = self.turn
        player.allowed = lambda: turn == self.turn and self.delivery_current(pending)
        return player

    def start_player(self):
        if self.player is None:  # It may have explained the wait already.
            self.player = self.new_player()
            self.work("played", self.player.run)

    def explain_wait(self, turn):
        """Says why it takes so long, while a model is loaded for this question. It is no part of the answer."""
        if turn != self.turn or self.draft or self.response or not (self.sentences and self.loading()):
            return
        name, voice, words = self.voice_name, self.speech_engine.voice, self.patience().split("\n")[0]

        def explain():
            try:
                return voice(words, name)
            except (RuntimeError, OSError):
                return b""  # The answer itself will tell that the voice does not work.

        self.work("explained", explain)

    def play_explanation(self, wav):
        """Only while the model still loads: an answer that has begun, or is about to, must not wait for this."""
        if wav and self.sentences and self.loading() and not (self.draft or self.response or self.muted()):
            self.start_player()
            self.player.add(wav)
            self.explained = time.monotonic() + len(audio.envelope(wav)) / audio.FRAMES

    def spoken_part(self):
        """How much of the answer has been said by now, from 0 to 1."""
        ready = sum(map(len, self.said[: len(self.clips)])) / max(1, len(self.response))
        played = (time.monotonic() - self.voice_start) * audio.FRAMES / max(1, len(self.levels))
        return min(1, ready) * min(1, played)

    def voiced(self):
        """Every sentence is a clip now."""
        if self.sentences is None:
            return
        if not self.clips:
            self.events.put((self.turn, "fail", "voiced"))
            return
        self.wav = audio.join(self.clips)
        if self.player:
            self.player.finish()
        else:
            self.reply_ready()

    def voice_failed(self):
        """Goes on without a voice. The answer may still be on its way."""
        self.silence()
        if self.writing:
            self.show("thinking", *self.view)
        else:
            self.text_only()

    def text_only(self):
        self.reply_ready()
        self.advise("My voice did not work. You can still read the answer.")

    def silence(self):
        if self.sentences:
            self.sentences.put(None)
        if self.player:
            self.player.stop()
        self.sentences = self.player = None

    def hush(self, *, restoring=False):
        """Ends the reply at once, whatever it is doing."""
        if self.state in ("recording", "hearing"):
            self.speech_engine.cancel_hearing()
        self.next_request()
        self.silence()
        if self.writing and self.mode == "hermes" and not restoring:
            self.transcript.interrupt()
        self.writing, self.draft = False, ""
