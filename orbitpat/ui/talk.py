"""Push to talk, samples, questions and replies."""

import array
import math
import os
import select
import subprocess as sp
import threading
import time

from .. import alerts, audio, context, follow, processes, safety
from ..asking import ModelPrompt
from ..notes import Search, incomplete_answer
from ..places import BOTH, OnTheMap, map_topic
from ..router import TIERS, device_question, pick_tier
from ..sentences import quote_reply, save_guidance
from ..speech import HERMES_SAMPLES, MOON_SAMPLE
from ..transcript import Turn
from ..wiki.rules import for_model
from .common import MIC_SECONDS, credits

# Auto's choice for this is what it loads ahead: Everyday on a graphics chip, and Quick without one.
ORDINARY = "What is the capital of China?"
# After so long without a word, Orbit says aloud that it is loading a model. A quick answer needs no excuse.
EXPLAIN_MS = 1200


class Talk:
    def action(self):
        if self.reading:
            self.stop_reading()
        if self.checking:
            self.check_action()
            return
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
            if self.source == "sample" and self.second_sample():
                self.sample_start()
                return
        if self.state in ("idle", "error", "done"):
            if self.converses():
                self.toggle_auto()
            else:
                self.record()

    def record(self):
        self.next_request()
        self.words, self.wav = "", b""
        self.source = "check" if self.checking else "mic"
        device, message = self.mic_status()
        if message:
            self.show("error", *audio.mic_trouble(message))
            return
        self.mic_level = 0.0
        with processes.starting() as adopt:
            try:
                recorder = processes.start([*audio.CAPTURE, "--device=" + device], stdout=sp.PIPE, _adopt=adopt)
            except OSError:
                self.show("error", *audio.mic_trouble(""))
                return
            self.mic, self.started = recorder, time.monotonic()
            deadline = self.started + MIC_SECONDS
            self.speech_engine.get_ready()
            if not self.checking:
                self.get_ready()
            self.show("recording", "Push to talk", "")
            self.listener = self.work("pcm", lambda: self._collect(recorder, deadline))

    def _collect(self, recorder, deadline):
        limit = MIC_SECONDS * audio.RATE * 2
        raw = bytearray()
        try:
            while len(raw) < limit and not processes.closing.is_set() and time.monotonic() < deadline:
                if not select.select([recorder.stdout], [], [], 0.08)[0]:
                    continue
                chunk = os.read(recorder.stdout.fileno(), min(3200, limit - len(raw)))
                if not chunk or recorder is not self.mic:
                    break
                raw.extend(chunk)
                self.mic_open = recorder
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
            if recorder is self.mic:
                self.mic_level = 0.0
            processes.children.discard(recorder)

    def release(self):
        if not self.auto and self.mic is not None and self.mic.poll() is None:
            self.mic.terminate()

    def hermes_sample(self, index):
        return audio.to_pcm(self.speech_engine.voice(HERMES_SAMPLES[index], self.voice_name))

    def moon_sample(self):
        return audio.to_pcm(self.speech_engine.voice(MOON_SAMPLE, self.voice_name))

    def second_sample(self):
        """Whether the sample that asks about the first one comes next."""
        answered = [turn.sample for turn in self.turns if turn.answer]
        return bool(answered and answered[-1]) and answered[-2:] != [True, True]

    def sample_start(self):
        self.clear()
        self.source = "sample"
        self.show("hearing", "One moment", "I’m preparing an example.")
        hear = self.speech_engine.transcriber()
        if self.mode == "hermes":
            index = 1 if self.second_sample() else 0
            self.work("heard", lambda: hear(self.hermes_sample(index)))
        else:
            self.work("heard", lambda: hear(self.moon_sample()))

    def secondary(self):
        if self.auto:
            return
        if self.checking:
            self.check_secondary()
        elif self.state in ("idle", "error"):
            self.sample_start()
        elif self.state == "review":
            self.clear()
        elif self.state == "done" and self.can_replay():
            self.playback()

    def alert_command(self):
        if not safety.urgent(self.words, self.history):
            return alerts.command(self.words)
        return None

    def ask(self):
        if self.checking or self.state != "review" or not audio.valid_words(self.words):
            return
        store_target, self.last_storable = self.last_storable, None
        self.taken = None
        fixed = self.put_right()
        if self.turns and self.turns[-1].contact:
            self.turns.pop()
        words = self.words = fixed[0] if fixed else self.words
        turn = Turn(words, self.speaker_name(), self.source == "sample")
        self.fixed = turn if fixed else None
        if fixed:
            self.unlearn(fixed[1], turn)
        self.turns.append(turn)
        if self.mode == "hermes":
            if self.transcript.turns:
                previous = self.transcript.turns[-1]
                turn.mapped_places, turn.last_map = previous.mapped_places, previous.last_map
                turn.map_owners, turn.last_map_owner = previous.map_owners, previous.last_map_owner
            if self.got_reply and self.transcript.turns:
                turn.map_depth = self.transcript.turns[-1].map_depth + 1
            if fixed:
                turn.map_depth = min(turn.map_depth, fixed[1].map_depth)
            self.got_reply = False
        self.start_reply()
        self.new_exchange()
        wish = self.wish(turn, store_target)
        self.answering_note = bool(wish)
        if wish:
            job = self.track_forget(wish.job) if wish.forget else wish.job
            self.turn_tier = None
            self.show("thinking", wish.title, words)
            if not self.vault_changed:
                turn.note_generation = self.notes.generation
            key = "stored_answer" if wish.store else "note"
            self.work(key, job if self.vault_changed else self.notes.bound(job))
            return
        if request := self.alert_command():
            self.turn_tier = None
            self.show("thinking", "Checking your alert", words)
            self.handle("alert", self.alerts.apply(request))
            return
        if not safety.urgent(words, self.history) and (guidance := save_guidance(words)):
            self.turn_tier = None
            self.show("thinking", "", words)
            self.handle("answer", guidance)
            return
        if not safety.urgent(words, self.history) and (quote := quote_reply(words)):
            self.turn_tier = None
            self.show("thinking", "", words)
            self.handle("answer", safety.reviewed(quote, safety.review_topic(words, self.history)))
            return
        asked = self.turn

        def wanted():
            return asked == self.turn and self.delivery_current(turn)

        if context.BOILER.search(words) and not self.hermes.known(words, self.history):
            # Only the live note worker may supply a contact. No map, model, preloading or Ask Once notes.
            turn.contact = True
            self.turn_tier = "contact"
            self.show("thinking", "", words)
            if self.mode == "hermes" and self.notes.find in self.sources:
                turn.note_permit = self.notes.permit()
                turn.note_sources = tuple(self.sources)
            self.work(
                "contact",
                lambda: self.notes.collect(turn.note_permit, self.notes.find, words)
                if wanted() and turn.note_permit
                else [],
            )
            return

        device = device_question(words)
        if map_topic(words) in ("count", "capability") and not follow.retry_request(words):
            device = "map"
        if device and not self.hermes.known(words, self.history):
            self.turn_tier = self.last_tier
            self.show("thinking", "", words)
            self.work("answer", lambda: self.atlas.about(words) if device == "map" else self.device_answer(device))
            return

        if self.mode != "hermes":
            slot = self.mode
            turn.speaker += "  •  " + slot.title()
            style = "Answer in one sentence, naming both."
            if self.source != "sample":
                style = "Reply briefly, in at most two short sentences."
            processes.note(f"asking {self.config.label(slot)}")
            self.show("thinking", "", words)
            temperature = 0.6 if slot == "creative" else 0.0
            self.look_up(
                self.once_sources,
                words,
                lambda q, part: self.ask_model(slot, ModelPrompt(f"{q} {style}", q), temperature, part, wanted),
            )
            return
        tier, self.route_reason = self.pick(words)
        self.turn_tier = tier
        turn.speaker += "  •  " + self.tier_names(tier)[0]
        recent = self.transcript.messages(words)
        processes.note(f"asking Hermes with {self.config.label(TIERS[tier])}")
        self.show("thinking", "", words)
        if not self.by_code(words, recent, turn.map_depth - 1):
            self.get_ready(tier)  # It loads while the sources are searched.
        # Quick follow-ups can replace a turn before its timer fires. Keep
        # only the current one so closing the window can cancel it.
        if "wait" in self.timers:
            self.root.after_cancel(self.timers["wait"])
        self.timers["wait"] = self.root.after(EXPLAIN_MS, self.explain_wait, self.turn)
        self.look_up(self.sources, words, lambda q, part: self.hermes_reply(q, recent, tier, part, wanted), recent)

    def by_code(self, words, recent, depth):
        """Whether code most likely answers this. If not after all, the model loads when the question gets there."""
        if context.BOILER.search(words):
            return True
        return bool(
            map_topic(words)
            or device_question(words)
            or follow.local(
                words,
                follow.recent(self.history, depth),
                installed=self.config.map_file.is_file(),
                atlas=self.atlas if self.atlas.shapes else None,
            )
            or self.hermes.known(words, recent)
        )

    def device_answer(self, device):
        if device == "capabilities":
            return "I answer questions and do calculations offline. " + self.atlas.about("Can you show maps?")
        if self.mode != "hermes":
            return f"Ask Once is set to {self.mode.title()} ({self.config.label(self.mode)})."
        # A previous turn's proposed tier is not necessarily the model in memory.
        process, tier = self.hermes.process, self.hermes.model
        status = "No conversation model is loaded."
        if tier in TIERS and process is not None and process.poll() is None:
            name, label = self.tier_names(tier)
            state = "loading" if self.hermes.loading else "loaded"
            status = f"{name} ({label}) is {state}."
        choice = "Auto" if self.policy == "auto" else TIERS[self.policy].title()
        largest = next((TIERS[t].title() for t in reversed(TIERS) if self._has_model(t)), None)
        extra = f" {largest} is the highest installed tier." if largest else ""
        return f"{status} Selection is set to {choice}.{extra}"

    def pick(self, words):
        """(model, reason) for a question to Hermes."""
        tier, reason = pick_tier(words, self.history, self.last_tier, self.policy)
        if self.policy == "auto" and not self._has_model(tier) and self._has_model("balanced"):
            tier, reason = "balanced", "Selected model unavailable"
        if self.policy == "auto" and tier == "fast" and self.config.gpu and self._has_model("balanced"):
            # There it answers in under two seconds, is right far more often, and needs no reload.
            tier, reason = "balanced", "Fast enough on the graphics chip"
        return tier, reason

    def look_up(self, sources, words, ask, history=()):
        """Asks with whatever the sources found. The chat history keeps only the words themselves."""
        turn, pending = self.turn, self.turns[-1]
        topic = map_topic(words)
        shown, owners = self.map_recap(topic) if topic in ("last", "history") else ((), ())
        depth = pending.map_depth - 1
        prior = follow.recent(self.history, depth, tuple(self.transcript.turns[-depth:]) if depth else ())
        once = self.mode != "hermes"
        registered = tuple(sources)
        permit = None if once or self.hermes.known(words, history) else self.notes.permit()

        def answer():
            # A request to show the map again may resolve to an actual lookup.
            # Other map metadata needs neither notes nor a Wikipedia search.
            about = ""
            use_map = not self.hermes.known(words, history)
            if use_map and (reason := follow.explain(words, prior, self.atlas, once=once)):
                return reason
            if topic and use_map:
                about = self.atlas.about(words, shown)
                # "Show me the map again" replays an earlier turn. Locally answered turns are withheld from
                # the model's history, but they are still part of this conversation and can be replayed.
                if about and not ((history or self.history) and follow.retry_request(words)):
                    if owners:
                        self.bind_notes(pending, permit, registered, inherited=owners)
                        self.events.put((turn, "found", "Note"))
                    if shown:
                        pending.map_answer_scope = "local" if owners else "public"
                        pending.public_map_answer = not owners
                    return about
            explicit = follow.resume_place(words, prior, self.atlas) if use_map and not once else None
            if explicit:
                snippets = [OnTheMap(BOTH, "", explicit.answer, explicit)]
            else:
                if permit and (tuple(self.sources) != registered or not self.notes.authorized(permit)):
                    raise RuntimeError("notes source changed")
                snippets = self.notes.collect(
                    permit,
                    context.gather,
                    registered,
                    words,
                    history,
                    current=lambda: turn == self.turn and self.mode == "hermes" and tuple(self.sources) == registered,
                )
                if permit and (tuple(self.sources) != registered or not self.notes.authorized(permit)):
                    raise RuntimeError("notes source changed")
            mapped = next((snippet for snippet in snippets if isinstance(snippet, OnTheMap)), None)
            place = mapped.found if mapped else None
            if use_map and not once and (not place or not place.places):
                if clarification := follow.missing_private_place(words, prior, self.atlas):
                    return clarification
            reads = (*snippets, *(mapped.note_reads if mapped else ()))
            inherited = mapped.note_turns if mapped else ()
            derived = inherited or any(item.binding is not None for item in (mapped.note_reads if mapped else ()))
            if (
                derived
                or (isinstance(snippets, Search) and not snippets.complete and permit)
                or any(item.source == "Note" for item in snippets)
            ):
                self.bind_notes(pending, permit, registered, reads, inherited)
            if turn != self.turn:
                raise RuntimeError("nobody waits for it any more")
            if use_map and not place and follow.map_reference(words):
                return follow.unresolved(prior, self.atlas, about, once=once, words=words)
            if not once and (notice := incomplete_answer(words, snippets)):
                return notice
            if once and place and place.answer.endswith(follow.CLARIFY):
                return follow.COMPLETE
            if about and not place:
                return about  # No sources contributed to the capability answer.
            credit = credits(snippets)
            if derived and not any(item.source == "Note" for item in snippets):
                credit += ", Note"
            self.events.put((turn, "found", credit))
            if place and place.places and credit.startswith("map (") and pending.note_generation is None:
                pending.public_map_answer = True
            if place and (place.places or place.pending is not None):
                self.events.put((turn, "place", place))
            if place and place.answer:
                return place.answer
            asked = context.prompt(ModelPrompt(for_model(words), words), snippets) if snippets else words
            if turn != self.turn or not self.delivery_current(pending):
                raise RuntimeError("request changed")
            return ask(asked, lambda text: self.events.put((turn, "part", text)))

        self.work("answer", answer)

    def bind_notes(self, pending, permit, sources, snippets=(), inherited=()):
        """Carry the original file revisions, even when the map has no note text in its snippets."""
        if any(turn.note_permit != permit or not self.delivery_current(turn) for turn in inherited):
            raise RuntimeError("notes source changed")
        pending.note_generation = self.notes.checked_read(permit, snippets)
        files = [item.file for item in snippets if item.binding is not None]
        for turn in inherited:
            files.extend(file for file in turn.note_files if file not in files)
        pending.note_files = tuple(files)
        pending.note_permit, pending.note_sources = permit, sources
        if not self.delivery_current(pending):
            raise RuntimeError("notes source changed")

    def get_ready(self, needed=None):
        """Loads the model that the next question most likely needs, and the voice, while nobody waits for them.

        `needed` is the one it does need, when the question is known already. Returns at once. A question that
        comes meanwhile goes first, see WarmModel.get_ready().
        """
        if self.mode != "hermes":
            return
        tier, keep = needed or self.pick(ORDINARY)[0], self.policy == "auto" and not needed
        chat, turn, history = self.chats, self.turn, self.transcript.messages("")
        voice, name = self.speech_engine.voice if self.speech else None, self.voice_name

        def wanted():
            return chat == self.chats and (turn == self.turn or not needed)

        def load():
            try:
                # Auto goes on with the model that is loaded: the next question may well be for it.
                self.hermes.load(history, tier, keep, sure=bool(needed), wanted=wanted)
                if voice:
                    voice("", name)
            except Exception as error:  # The question itself will report what is wrong.
                processes.note(f"not loaded ahead: {type(error).__name__}: {error}")

        if needed:
            threading.Thread(target=self.request.run, args=(load,), daemon=True).start()
        else:
            threading.Thread(target=load, daemon=True).start()

    def loading(self):
        """Whether the model is being loaded for this question. That takes much longer than answering."""
        return self.hermes.loading if self.mode == "hermes" else self.asker.loading

    def _has_model(self, tier):
        return self.config.model_path(TIERS[tier]).is_file()

    def speak(self, title):
        """The whole reply again, in the chosen voice."""
        self.start_voice()
        self.show("talking", title, self.response)
        self.write(self.response, finished=True)

    def can_replay(self):
        if self.turns and not self.delivery_current(self.turns[-1]):
            return False
        if self.turns and self.turns[-1].contact:
            return False  # A recording cannot be revalidated. Asking again checks the live notes.
        return bool(self.wav or (self.speech and self.retry_voice and self.response))

    def playback(self):
        if not self.can_replay():
            return
        self.words_view.moved = False  # It is read from the start again, also after somebody has scrolled.
        if not self.wav:
            self.speak(self.speaker_name())
            return
        self.was_muted = self.muted()
        if self.was_muted:
            self.reply_ready()
            return
        wav = self.wav
        self.levels, self.voice_start = audio.envelope(wav), time.monotonic()
        self.show("playing", self.speaker_name(), self.response)
        self.player = self.new_player()  # One that hush() can stop.
        self.player.add(wav)
        self.player.finish()
        self.work("played", self.player.run)

    def reply_ready(self):
        if self.turns and not self.checking:
            pending = self.turns[-1]
            pending.delivered = True
            if pending.storable:
                self.last_storable = pending
        self.show("done", self.speaker_name(), self.response)
        if self.auto:
            self.talked = True
            self.listen_soon()
