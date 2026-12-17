"""The clips of one answer, with a stand-in for paplay."""

import io
import signal
import tempfile
import threading
import time
import unittest
import wave
from unittest import mock

from orbitpat import audio, processes

from .fakes import clip, fake_paplay


class PlayerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sounds = fake_paplay(self, folder.name)
        processes.closing.clear()
        self.player, self.error = audio.Player(), None

        def run():
            try:
                self.player.run()
            except Exception as error:
                self.error = error

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def wait_for_sound(self):
        deadline = time.monotonic() + 20
        while not any(self.sounds()):
            self.assertLess(time.monotonic(), deadline, "nothing is played")
            time.sleep(0.005)

    def test_clips_play_in_order_in_one_stream(self):
        self.player.add(clip(b"1" * 400))
        self.wait_for_sound()  # The first does not wait for the others.
        self.player.add(clip(b"2" * 200_000))
        self.player.add(clip(b"3" * 400))
        self.player.finish()
        self.thread.join(20)
        self.assertIsNone(self.error)
        self.assertEqual(self.sounds(), [b"1" * 400 + b"2" * 200_000 + b"3" * 400])
        self.assertFalse(processes.children)

    def test_stop_is_silence_at_once(self):
        self.player.add(clip(b"1" * 400))
        self.wait_for_sound()
        process = self.player.process
        process.send_signal(signal.SIGSTOP)  # Like a player with enough sound for now: it takes no more.
        self.player.add(clip(b"1" * 500_000))
        self.thread.join(0.3)
        self.assertTrue(self.thread.is_alive())
        self.player.stop()
        self.player.add(clip(b"2" * 400))
        self.thread.join(20)
        self.assertIsNotNone(self.error)
        self.assertIsNotNone(process.poll())
        self.assertEqual(self.sounds(), [b"1" * 400])

    def test_a_player_that_is_stuck_is_given_up(self):
        for waiting, rest in (("for room in the pipe", 500_000), ("for the end", 400)):
            with self.subTest(waiting), mock.patch.object(audio, "LONGEST_CLIP", 0.3):
                self.setUp()
                self.player.add(clip(b"1" * 400))
                self.wait_for_sound()
                self.player.process.send_signal(signal.SIGSTOP)
                self.player.add(clip(b"2" * rest))
                self.player.finish()
                self.thread.join(10)
                self.assertFalse(self.thread.is_alive())
                self.assertIsNotNone(self.error)
                self.assertFalse(processes.children)

    def test_stop_before_the_first_clip(self):
        self.player.stop()
        self.player.add(clip(b"1" * 400))
        self.thread.join(20)
        self.assertFalse(self.thread.is_alive() or any(self.sounds()))

    def test_join(self):
        with wave.open(io.BytesIO(audio.join([clip(b"11"), clip(b"2222")]))) as w:
            self.assertEqual((w.getframerate(), w.readframes(9)), (22050, b"112222"))
