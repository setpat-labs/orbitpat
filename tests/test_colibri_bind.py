"""Colibri starts a Python HTTP server inside its private network namespace."""

import os
import subprocess as sp
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from orbitpat import config, models, processes

from . import offline
from .test_sandbox import bubblewrap_works

SERVER = """
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
    assert server.server_address[0] == "127.0.0.1"
    assert server.server_port > 0
    print("────────────")
    print("Bound", server.server_name)
"""


class ColibriBindTest(unittest.TestCase):
    def test_child_binds_without_dns(self):
        if not bubblewrap_works():
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("bubblewrap is required")
            self.skipTest("bubblewrap unavailable")
        with tempfile.TemporaryDirectory(dir=Path.home()) as root:
            data = Path(root).resolve()
            settings = config.Config(data_dir=data)
            (data / ".architecture").write_text(config.architecture())
            model = settings.model_path("quick")
            model.parent.mkdir()
            model.touch()
            model.with_suffix(".colibri").mkdir()
            settings.colibri_dir.mkdir()
            script = settings.colibri_dir / "openai_server.py"
            script.write_text(SERVER)
            (settings.colibri_dir / "coli").write_text(
                "import subprocess, sys, pathlib\n"
                "subprocess.run([sys.executable, pathlib.Path(__file__).with_name('openai_server.py')], check=True)\n"
            )
            trace = data / "calls"

            def traced(command, question, timeout, started):
                self.assertNotIn(question.decode(), command)
                self.assertIn("--unshare-all", command)
                return sp.run(
                    offline.traced(command, trace), input=question, capture_output=True, check=True, timeout=timeout
                ).stdout

            with patch.object(processes, "run", traced):
                answer = models.ColibriBackend(settings).ask("quick", "Tell me about Mars.")
            self.assertIn('inet_addr("127.0.0.1")', trace.read_text())
            self.assertFalse(offline.outside_calls(trace))
            self.assertEqual(answer, "Bound localhost")
