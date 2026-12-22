"""The promise "No network after install": no network code outside the installer, and none used at runtime."""

import ast
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
import venv
from pathlib import Path

from orbitpat.config import PARAKEET_FILES, VOICES, architecture

from . import offline
from .test_wiki import ARTICLES, LIBZIM, MAKE_ZIM

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "orbitpat"
INSTALLER = "install.py"
# These talk to llama.cpp over the private loopback of a sandbox that has no other network.
LOOPBACK = {
    "workers/ask_once.py": {"urllib"},
    "workers/llama_server.py": {"urllib"},
    "workers/session.py": {"urllib"},
    "workers/conversation.py": {"http", "socketserver"},  # It only answers there, see rehearse().
}
NETWORK_MODULES = set(
    "aiohttp asyncio ftplib grpc http httpx huggingface_hub imaplib nntplib paramiko poplib pycurl requests "
    "smtplib socket socketserver ssl telnetlib urllib urllib3 webbrowser websocket websockets xmlrpc".split()
)
# These could load any of them under another name.
DYNAMIC = {"importlib", "__import__"}
NETWORK_PROGRAMS = {"curl", "wget", "git", "pip", "ssh", "scp", "nc", "ncat", "socat", "xdg-open"}


def network_use(source):
    """What in this source code could reach a network: modules, programs and the installer."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names} & (NETWORK_MODULES | DYNAMIC)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            found |= {node.module.split(".")[0]} & (NETWORK_MODULES | DYNAMIC)
        elif isinstance(node, ast.ImportFrom):
            names = {(node.module or "").split(".")[0], *(alias.name for alias in node.names)}
            found |= names & {"install"}
        elif isinstance(node, ast.Name):
            found |= {node.id} & DYNAMIC
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found |= {node.value.rsplit("/", 1)[-1]} & NETWORK_PROGRAMS
    return found


class SourceTest(unittest.TestCase):
    def test_only_the_installer_can_use_the_network(self):
        files = {str(path.relative_to(PACKAGE)): path for path in PACKAGE.rglob("*.py")}
        self.assertIn("curl", network_use(files.pop(INSTALLER).read_text()), "the check must notice the installer")
        self.assertLessEqual(set(LOOPBACK), set(files))
        for name, path in sorted(files.items()):
            with self.subTest(name):
                extra = network_use(path.read_text()) - LOOPBACK.get(name, set())
                self.assertFalse(extra, f"{name} must not use the network. Only {INSTALLER} may.")

    def test_the_check_sees_every_way_in(self):
        for source, found in (
            ("import os, urllib.request", "urllib"),
            ("def f():\n    from http.client import HTTPSConnection", "http"),
            ("__import__('socket')", "__import__"),
            ("from . import install", "install"),
            ("from ..install import fetch", "install"),
            ("run(['/usr/bin/curl', url])", "curl"),
        ):
            self.assertEqual(network_use(source), {found}, source)


# Stand-ins for what the installer downloads. Orbitpat's own programs around them are the real ones.
HERMES = """
import json, urllib.request
class AIAgent:
    def __init__(self, base_url, **options):
        self.url = base_url + "/chat/completions"
    def run_conversation(self, words, conversation_history):
        with urllib.request.urlopen(self.url, b"{}") as reply:
            return {"final_response": json.load(reply)["choices"][0]["message"]["content"]}
"""
LLAMA = """#!/usr/bin/python3
import json, sys
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer  # HTTPServer would look up its own name.
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"] or 0)) or b"{}")
        self.send_response(200)
        self.end_headers()
        kind = "delta" if body.get("stream") else "message"
        chances = {"content": [{"top_logprobs": [{"token": "KEEP", "logprob": 0.0}]}]}
        reply = json.dumps({"choices": [{kind: {"content": "A stand-in answer."}, "logprobs": chances}]})
        self.wfile.write((f"data: {reply}\\n\\ndata: [DONE]\\n\\n" if body.get("stream") else reply).encode())
    do_POST = do_GET
TCPServer.allow_reuse_address = True  # Like llama.cpp, so that another model can follow at once.
TCPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), Handler).serve_forever()
"""
NUMPY = """
from unittest.mock import MagicMock
array = MagicMock()
array.__len__.return_value = 16000
array.tobytes.return_value = bytes(32000)
for name in ("astype", "__truediv__", "__mul__", "__getitem__"):
    getattr(array, name).return_value = array
frombuffer = pad = asarray = clip = lambda *arguments, **options: array
"""
SHERPA = """
import ctypes, sys
from unittest.mock import MagicMock
def phonemes(pointer, *options):
    pointer._obj.value = None
    return b"a"
espeak = MagicMock(**{"espeak_Initialize.return_value": 22050, "espeak_SetVoiceByName.return_value": 0})
espeak.espeak_TextToPhonemes = phonemes
ctypes.CDLL = lambda path: espeak
detector = MagicMock(**{"empty.return_value": "endpoint" in sys.argv[0], "is_speech_detected.return_value": False})
stream = MagicMock(**{"result.text": "Our spaceship is called Apollo. What is its name?"})
module = MagicMock(**{
    "VoiceActivityDetector.return_value": detector,
    "OfflineRecognizer.from_whisper.return_value.create_stream.return_value": stream,
    "OfflineRecognizer.from_transducer.return_value.create_stream.return_value": stream,
    "OfflineTts.return_value.generate.return_value.sample_rate": 22050,
})
sys.modules[__name__] = module
"""
PROGRAMS = {
    "pactl": 'case "$1" in get-default-source) echo microphone;; *) echo "Mute: no";; esac',
    "paplay": "exec cat >/dev/null",
    "parec": "while head -c 1920 /dev/zero; do sleep 0.06; done",
    "ffmpeg": "cat >/dev/null; exec head -c 32000 /dev/zero",
}
VOICE = {
    "language": {"name_english": "English"},
    "espeak": {"voice": "en-us"},
    "num_speakers": 1,
    "audio": {"sample_rate": 22050},
    "phoneme_id_map": {"a": [1], ".": [2]},
    "inference": {"noise_scale": 1, "noise_w": 1, "length_scale": 1},
}
# Each tries to leave, and hides that it failed. 192.0.2.1 is reserved for documentation.
LEAKS = {
    "a connection": "socket.create_connection(('192.0.2.1', 443), 1)",
    "a datagram": "socket.socket(type=socket.SOCK_DGRAM).sendto(b'x', ('192.0.2.1', 9))",
    "IPv6": "socket.socket(socket.AF_INET6).connect(('2001:db8::1', 443))",
    "a name lookup": "socket.getaddrinfo('example.org', 443)",
    "an open port": "socket.socket().bind(('0.0.0.0', 0))",
}
LEAK = """
import socket, sys
from tests import offline
sys.addaudithook(offline.watch)
try:
    {leak}
except OSError:
    pass
print(len(offline.attempts))
"""


def isolated(cmd):
    """The command in a network namespace of its own, where even the loopback is down."""
    return ["unshare", "--map-root-user", "--net", "--", *cmd]


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a display, use tests/run.sh")
class RuntimeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.data = self.home / "data"
        probe = isolated(offline.traced(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "true"], self.home / "probe"))
        if not all(map(shutil.which, ("unshare", "strace", "bwrap"))) or sp.run(probe, capture_output=True).returncode:
            if os.environ.get("REQUIRE_SANDBOX"):
                self.fail("unshare, strace or bubblewrap does not work here, but REQUIRE_SANDBOX is set")
            self.skipTest("needs unshare, strace and bubblewrap")

    def write(self, name, text="", mode=0o644):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(mode)
        return path

    def install_stand_ins(self):
        for name in ("models/quick.gguf", "models/everyday.gguf", "models/deep.gguf", "vad/silero_vad.onnx"):
            self.write(f"data/{name}")
        self.write("data/.architecture", architecture() + "\n")
        self.write("data/llama/llama-server", LLAMA, 0o755)
        for name in ("whisper", "espeak-ng", "wikipedia"):
            (self.data / name).mkdir()
        voice = VOICES["joe"][0]
        self.write(f"data/voices/{voice}/{voice}.onnx")
        self.write(f"data/voices/{voice}/{voice}.onnx.json", json.dumps(VOICE))
        venv.create(self.data / "speech", symlinks=True)
        packages = next(self.data.glob("speech/lib/python*/site-packages")).relative_to(self.home)
        self.write(packages / "numpy.py", NUMPY)
        self.write(packages / "sherpa_onnx.py", SHERPA)
        hermes = self.data / "hermes/.hermes"
        python = hermes / "installs/v1/environments/a/venv/bin/python"
        venv.create(python.parent.parent, symlinks=True)
        self.write("data/hermes/.hermes/hermes-agent/run_agent.py", HERMES)
        for name, script in PROGRAMS.items():
            self.write(f"bin/{name}", f"#!/bin/sh\n{script}\n", 0o755)
        if LIBZIM.is_dir():  # Always there in CI, see test_wiki.py.
            (self.data / "libzim").symlink_to(LIBZIM)
            make = [sys.executable, "-c", MAKE_ZIM, str(LIBZIM), str(self.data / "wikipedia/tiny.zim")]
            sp.run(make, input=json.dumps(ARTICLES).encode(), check=True, capture_output=True)
        return self.write("config.toml", f'data_dir = "{self.data}"\nvault = "{self.home}/vault"\ngpu_layers = 0\n')

    def test_nothing_reaches_for_the_network_without_parakeet(self):
        """After --skip parakeet, or new code without a new run of the installer: Whisper, and no complaint."""
        self.test_nothing_reaches_for_the_network("whisper")

    def test_nothing_reaches_for_the_network(self, recogniser="parakeet"):
        settings = self.install_stand_ins()
        if recogniser == "parakeet":  # The default, but only with enough memory. So it is set here.
            settings.write_text(settings.read_text() + 'recogniser = "parakeet"\n')
            for name in PARAKEET_FILES:
                self.write(f"data/parakeet/{name}", "stand-in")
        env = dict(os.environ, ORBITPAT_CONFIG=str(settings))
        env["PATH"] = f"{self.home}/bin:{env['PATH']}"
        self.write("vault/Orbitpat/.keep")
        log = self.home / "orbitpat.log"
        cmd = isolated([sys.executable, "-B", "-m", "tests.offline", str(log)])
        result = sp.run(cmd, cwd=ROOT, env=env, stdout=sp.PIPE, stderr=sp.STDOUT, text=True, timeout=240)
        messages = log.read_text(errors="replace")[-3000:] if log.exists() else ""
        self.assertEqual(result.returncode, 0, f"\n{messages}\n{result.stdout}")
        self.assertIn("0 network routes\n", result.stdout, "it must run without a network")
        self.assertIn("ok  the conversation summary is filled\n", result.stdout)
        self.assertIn(f"recogniser: starting {recogniser}\n", log.read_text(errors="replace"))
        self.assertNotIn("parakeet failed", log.read_text(errors="replace"), "a missing Parakeet is no error")
        print("\n" + result.stdout, end="")
        # The models do use their private loopback, so an empty trace would mean that nothing was watched.
        self.assertIn('inet_addr("127.0.0.1")', log.with_suffix(".strace").read_text())

    def test_both_guards_notice_hidden_attempts(self):
        for name, leak in LEAKS.items():
            with self.subTest(name):
                calls = self.home / "calls"
                cmd = isolated(offline.traced([sys.executable, "-c", LEAK.format(leak=leak)], calls))
                result = sp.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30)
                self.assertGreater(int(result.stdout or 0), 0, result.stderr)
                self.assertTrue(offline.outside_calls(calls), calls.read_text())


class AddressTest(unittest.TestCase):
    def test_only_the_device_itself_is_inside(self):
        for host in ("127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost", None):
            self.assertFalse(offline.outside(host, 80), host)
        for host in ("1.1.1.1", "192.168.1.5", "fe80::1%eth0", "::ffff:1.1.1.1", "0.0.0.0", "example.org"):
            self.assertTrue(offline.outside(host, 80), host)
        self.assertTrue(offline.outside("127.0.0.1", 53), "a name lookup")


if __name__ == "__main__":
    unittest.main()
