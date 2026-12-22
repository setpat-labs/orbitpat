"""Passive checks for a venv at its actual worker path. Never run candidate interpreters here."""

import os
import re
import stat
import struct
import sys
from collections import deque
from pathlib import Path


def link_target(path, roots, *, directory=False):
    """Walk raw link components inside the same mounts the worker sees."""
    # A final slash or /. requires a directory. Path.readlink() would erase that
    # requirement. Never collapse sub/.. either: sub may be missing or a link.
    todo = deque(path.parts[1:])
    here = Path("/")
    parents = {parent for root in roots for parent in root.parents}
    links = 0
    while todo:
        part = todo.popleft()
        if part in ("", "."):
            continue
        if part == "..":
            here = here.parent
            continue
        entry = here / part
        # The sandbox creates empty ancestors of the mounted directories.
        if entry in parents:
            here = entry
            continue
        if not any(entry.is_relative_to(root) for root in roots):
            return None
        mode = entry.lstat().st_mode
        if stat.S_ISLNK(mode):
            links += 1
            if links > 40:
                return None
            raw = os.readlink(entry)
            if raw.startswith("/"):
                here = Path("/")
            todo.extendleft(reversed(raw.split("/")))
        elif stat.S_ISDIR(mode):
            here = entry
        else:
            return entry if not directory and not todo and stat.S_ISREG(mode) else None
    return here if directory and any(here.is_relative_to(root) for root in roots) else None


def executable(path, roots):
    # The original spelling must also work for the kernel, including search
    # permissions and its own path and link limits.
    target = link_target(path, roots)
    if target is not None and path.samefile(target) and os.access(path, os.R_OK | os.X_OK):
        return target
    return None


def managed_python(program):
    """Hermes also ships its own CPython, which need not match the system version."""
    machine = {"aarch64": 183, "arm64": 183, "x86_64": 62}.get(os.uname().machine)
    with program.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        header = stream.read(64)
        if len(header) != 64 or not header.startswith(b"\x7fELF\x02\x01\x01"):
            return False
        kind, cpu, version, entry, offset, sections, _, length, step, count, width, total, _ = struct.unpack_from(
            "<HHIQQQIHHHHHH", header, 16
        )
        if kind not in (2, 3) or cpu != machine or version != 1 or length != 64 or step != 56:
            return False
        if not 0 < count <= 256 or offset + step * count > size or sections + width * total > size:
            return False
        stream.seek(offset)
        runnable = False
        for _ in range(count):
            segment = stream.read(step)
            if len(segment) != step:
                return False
            tag, flags, start, address, _, length, memory, _ = struct.unpack("<IIQQQQQQ", segment)
            if start + length > size:
                return False
            if tag == 1 and flags & 1 and address <= entry < address + min(length, memory):
                runnable = True
        # A native executable such as /usr/bin/true is not a Python launcher.
        stream.seek(0)
        return runnable and b"Py_BytesMain" in stream.read(1024 * 1024)


def matches(program, reference):
    if program.samefile(reference):
        return True
    if program.stat().st_size != reference.stat().st_size:
        return False
    with program.open("rb") as copy, reference.open("rb") as original:
        while chunk := original.read(65536):
            if copy.read(len(chunk)) != chunk:
                return False
        return not copy.read(1)


def usable(python, home, name):
    """Accept system Python links and byte-for-byte copies, or a mounted Hermes toolchain."""
    env = python.parent.parent
    cfg = env / "pyvenv.cfg"
    if env.resolve(strict=True) != env or not stat.S_ISREG(cfg.lstat().st_mode):
        return False
    with cfg.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        return False
    other = python.parent / "pyvenv.cfg"
    if os.path.lexists(other):
        # Python can consult either location. Do not rely on conflicting settings.
        if not stat.S_ISREG(other.lstat().st_mode) or not matches(other, cfg):
            return False
    homes = re.findall(r"^[ \t]*home[ \t]*=(.*)$", data.decode(), re.MULTILINE | re.IGNORECASE)
    if len(homes) != 1:
        return False
    base = Path(homes[0].strip())
    system = Path(sys.executable).resolve(strict=True)
    managed = []
    if name == "hermes":
        # sandbox.command binds the resolved directory, not an alias to it.
        managed = [home / part for part in ("tools", "runtime") if not (home / part).is_symlink()]
    program = executable(python, [env, Path("/usr"), Path("/bin"), *managed])
    if program is None:
        return False
    if base == system.parent or (base == Path("/bin") and base.resolve(strict=True) == system.parent):
        return matches(program, system)
    if any(base.is_relative_to(root) for root in managed):
        # Validate each hop before even listing a version-only toolchain.
        folder = link_target(base, managed, directory=True)
        if folder is None or not base.samefile(folder):
            return False
        reference = base / "python3"
        if not os.path.lexists(reference):
            # Some installations ship only python3.X. Do not guess between versions.
            versions = [item for item in folder.iterdir() if re.fullmatch(r"python3[.]\d+", item.name)]
            if len(versions) != 1:
                return False
            reference = base / versions[0].name
        reference = executable(reference, managed)
        return bool(reference and managed_python(reference) and matches(program, reference))
    return False
