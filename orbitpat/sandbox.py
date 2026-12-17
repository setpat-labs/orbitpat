"""Bubblewrap sandbox for everything that touches a model.

A sandboxed process has no network (only its own private loopback), an empty
environment, an empty home folder and no view of the user's files. It sees the
system libraries plus the exact paths it is given, all read-only.
"""

import os
from pathlib import Path


def _system_mounts():
    cmd = ["--ro-bind", "/usr", "/usr"]
    for name in ("bin", "sbin", "lib", "lib64"):
        path = "/" + name
        # Copy the host's layout: merged-/usr systems use links, and they differ per distro.
        if os.path.islink(path):
            cmd += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            cmd += ["--ro-bind", path, path]
    for path in ("/etc/ld.so.cache", "/sys/devices/system/cpu"):
        if os.path.exists(path):
            cmd += ["--ro-bind", path, path]
    return cmd


def gpu_mounts(root=Path("/")):
    """What Vulkan needs: render nodes, which compute but cannot control the screen, and their description."""
    cmd = []
    for node in sorted((root / "dev/dri").glob("renderD*")):
        cmd += ["--dev-bind", str(node), str(node)]
        device = (root / "sys/class/drm" / node.name / "device").resolve()
        if device.is_dir():
            cmd += ["--ro-bind", str(device), str(device)]
    links = root / "sys/dev/char"
    return cmd + ["--ro-bind", str(links), str(links)] if cmd and links.is_dir() else cmd


def command(paths, *, writable=(), tmpfs=(), environment=None, threads=4, gpu=False):
    """bwrap arguments that expose only `paths`, read-only, and `writable` (the installer needs one).

    `gpu` adds the graphics chip, for a model that runs on it.

    Each path is mounted at its own location. Parents are mounted first, so `tmpfs` can cover a
    folder with an empty one while `paths` shows selected items below it again.
    """
    mounts = [(str(p), "--tmpfs") for p in tmpfs]
    mounts += [(str(Path(p).resolve(strict=True)), "--ro-bind") for p in paths]
    mounts += [(str(Path(p).resolve(strict=True)), "--bind") for p in writable]
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", *_system_mounts()]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    if gpu:
        cmd += gpu_mounts()
    for path, kind in sorted(mounts, key=lambda item: (item[0].count("/"), item[0])):
        cmd += [kind, path] if kind == "--tmpfs" else [kind, path, path]
    variables = {
        "HOME": "/tmp",
        "PATH": "/usr/bin",
        "LANG": "C.UTF-8",
        "OMP_NUM_THREADS": str(threads),
        **(environment or {}),
    }
    cmd += ["--chdir", "/tmp", "--clearenv"]
    for name, value in variables.items():
        cmd += ["--setenv", name, value]
    return [*cmd, "--"]
