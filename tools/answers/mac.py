"""Lets run.py work on a Mac, where bubblewrap and the Linux programs do not run.

Only for this test. The same workers, models and prompts run natively. macOS' own sandbox keeps them off the
network: they reach this computer's loopback and nothing else. Their speed says nothing about a Steam Deck.
"""

import sys
import tempfile
from dataclasses import fields

from orbitpat import sandbox
from orbitpat.config import Config

PROFILE = '(version 1)(allow default)(deny network*)(allow network-bind network-inbound (local ip "localhost:*"))'
PROFILE += '(allow network-outbound (remote ip "localhost:*"))'
# The workers ask for /usr/bin/python3, which is too old on a Mac.
# They start in the empty home folder: Hermes tells the model where it is, and a real path names the user.
START = (
    "import os, sys; os.chdir(os.environ['HOME']); a = sys.argv[1:]; "
    "a[0] = sys.executable if a[0] == '/usr/bin/python3' else a[0]; os.execvp(a[0], a)"
)


class MacConfig(Config):
    """Metal instead of Vulkan: every layer on the graphics chip, as on a Steam Deck."""

    gpu = True

    @property
    def llama_dir(self):
        return self.data_dir / "llama"


def command(paths, *, writable=(), tmpfs=(), environment=None, threads=4, gpu=False):
    home = tempfile.mkdtemp(prefix="orbit-")  # Empty, like the home folder in the real sandbox.
    variables = {"HOME": home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TZ": "UTC", "OMP_NUM_THREADS": str(threads)}
    if environment:
        variables["HERMES_HOME"] = home
    assignments = [f"{name}={value}" for name, value in variables.items()]
    return ["sandbox-exec", "-p", PROFILE, "/usr/bin/env", "-i", *assignments, sys.executable, "-c", START]


def prepare(settings):
    sandbox.command = command
    return MacConfig(**{field.name: getattr(settings, field.name) for field in fields(settings)})
