"""Lets run.py work on a Mac, where bubblewrap and the Linux programs do not run.

Only for this test. The same workers, models and prompts run natively, in macOS' own sandbox: no network but this
computer's loopback, and nothing can be written outside a temporary folder and the folders that bubblewrap would make
writable. Unlike bubblewrap it does not hide other files from reading, so use invented notes. The speed says nothing
about a Steam Deck.
"""

import atexit
import shutil
import sys
import tempfile
from dataclasses import fields
from pathlib import Path

from orbitpat import sandbox
from orbitpat.config import Config

PROFILE = """(version 1)(allow default)
(deny network*)
(allow network-bind network-inbound (local ip "localhost:*"))
(allow network-outbound (remote ip "localhost:*"))
(deny file-write*)
(allow file-write* (subpath "/dev"))
"""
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
    """Takes what sandbox.command() takes. `paths`, `tmpfs` and `gpu` need nothing here: all can be read."""
    home = str(Path(tempfile.mkdtemp(prefix="orbit-")).resolve())  # Empty, like the home folder in the real sandbox.
    atexit.register(shutil.rmtree, home, ignore_errors=True)
    folders = [home, *(str(Path(path).resolve(strict=True)) for path in writable)]
    profile, parameters = PROFILE, []
    for number, folder in enumerate(folders):
        profile += f'(allow file-write* (subpath (param "W{number}")))\n'
        parameters += ["-D", f"W{number}={folder}"]
    variables = {"HOME": home, "TMPDIR": home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TZ": "UTC"}
    variables["OMP_NUM_THREADS"] = str(threads)
    if environment:
        variables["HERMES_HOME"] = home
    assignments = [f"{name}={value}" for name, value in variables.items()]
    python = [sys.executable, "-B", "-c", START]
    return ["sandbox-exec", *parameters, "-p", profile, "/usr/bin/env", "-i", *assignments, *python]


def prepare(settings):
    sandbox.command = command
    return MacConfig(**{field.name: getattr(settings, field.name) for field in fields(settings)})
