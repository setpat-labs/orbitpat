"""Downloads the models, voices and programs listed in components.toml.

Nothing is fetched until the user has seen that component's licence and agreed to it. Every file is
checked against its sha256 before it is used. No root rights are needed or accepted.
"""

import argparse
import hashlib
import os
import shlex
import shutil
import subprocess as sp
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

from . import APP_NAME, APP_SLUG, config, sandbox

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "components.toml"
REQUIREMENTS = ROOT / "requirements-speech.txt"
ICONS = Path(__file__).resolve().parent / "icons"
ICON_SIZES = (48, 256)  # PNG copies, for the window and for desktops that cannot draw the SVG
MARKER = f"# Created by the {APP_NAME} installer"
SYSTEM_PROGRAMS = {
    "bwrap": "bubblewrap",
    "curl": "curl",
    "ffmpeg": "ffmpeg",
    "git": "git (for Hermes)",
    "pactl": "PulseAudio tools",
    "paplay": "PulseAudio tools",
    "parec": "PulseAudio tools",
}


class InstallError(RuntimeError):
    pass


def load_manifest(path=MANIFEST):
    with path.open("rb") as handle:
        return tomllib.load(handle)["component"]


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def megabytes(component):
    return sum(item["size"] for item in component.get("file", ())) / 1e6


def describe(component):
    status = "checked, " + component["decision"] if component["cleared"] else "NOT CONFIRMED by this project"
    size = megabytes(component)
    lines = [
        f"{component['name']}  ({component['id']})",
        f"  Use:          {component['purpose']}",
        f"  Licence:      {component['licence']}  [{status}]",
        f"                {component['licence_url']}",
        f"  Source:       {component['homepage']}",
        f"  Version:      {component['revision']}",
        f"  Credit:       {component['attribution']}",
    ]
    if size:
        lines.append(f"  Download:     {size:,.1f} MB")
    if component.get("note"):
        lines.append(f"  Note:         {component['note']}")
    return "\n".join(lines)


def agreed(component, accept_all, ask=input):
    print("\n" + describe(component))
    if accept_all:
        print("  Accepted with --accept-licenses")
        return True
    if not sys.stdin.isatty():
        raise InstallError("No terminal to ask for agreement. Read the licences, then use --accept-licenses.")
    return ask("Accept this licence and download? Type yes to agree: ").strip().lower() == "yes"


def target(data_dir, item):
    path = data_dir / item["path"]
    if not path.resolve().is_relative_to(data_dir.resolve()):
        raise InstallError(f"Unsafe path in the manifest: {item['path']}")
    return path


def stamp(path):
    return path / ".installed"


def present(data_dir, item):
    path = target(data_dir, item)
    if "unpack" in item:
        return stamp(path).is_file() and stamp(path).read_text().strip() == item["sha256"]
    return path.is_file() and path.stat().st_size == item["size"] and sha256(path) == item["sha256"]


def download(item, destination):
    """Fetches one file. An interrupted download continues where it stopped."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    if not (part.is_file() and part.stat().st_size == item["size"]):
        cmd = ["curl", "-q", "--proto", "=https", "--proto-redir", "=https", "--fail", "--location"]
        cmd += ["--retry", "3", "--continue-at", "-", "--output", str(part), item["url"]]
        if sp.run(cmd).returncode:
            raise InstallError(f"Download failed: {item['url']}")
    found = sha256(part)
    if found != item["sha256"]:
        part.unlink()
        raise InstallError(
            f"Wrong checksum for {item['url']}\n  expected {item['sha256']}\n  received {found}\nThe file was deleted."
        )
    os.replace(part, destination)


def unpack(archive, item, folder):
    """Unpacks into a new folder first, so a failure never leaves half an installation."""
    with tempfile.TemporaryDirectory(dir=folder.parent) as temporary:
        raw, ready = Path(temporary) / "raw", Path(temporary) / "ready"
        if item["unpack"] == "tar":
            with tarfile.open(archive) as bundle:
                bundle.extractall(raw, filter="data")
        else:
            with zipfile.ZipFile(archive) as bundle:
                names = [n for n in bundle.namelist() if n.startswith(item.get("member", ""))]
                bundle.extractall(raw, names)  # noqa: S202 - checked by sha256 first
        source = raw
        for _ in range(item.get("strip", 0)):
            inside = list(source.iterdir())
            if len(inside) != 1:
                raise InstallError(f"Unexpected archive layout: {item['url']}")
            source = inside[0]
        os.rename(source, ready)
        stamp(ready).write_text(item["sha256"] + "\n")
        if folder.exists():
            shutil.rmtree(folder)
        os.rename(ready, folder)


def fetch(data_dir, item):
    path = target(data_dir, item)
    if "unpack" not in item:
        download(item, path)
        return
    archive = data_dir / "downloads" / item["url"].rsplit("/", 1)[1]
    download(item, archive)
    unpack(archive, item, path)
    archive.unlink()


def speech_ready(settings):
    mark = stamp(settings.data_dir / "speech")
    return settings.speech_python.exists() and mark.is_file() and mark.read_text() == sha256(REQUIREMENTS) + sys.version


def install_speech(settings):
    venv = settings.data_dir / "speech"
    sp.run([sys.executable, "-m", "venv", "--clear", str(venv)], check=True)
    cmd = [str(settings.speech_python), "-m", "pip", "--isolated", "install", "--no-cache-dir"]
    cmd += ["--disable-pip-version-check", "--require-hashes", "--only-binary", ":all:"]
    sp.run([*cmd, "-r", str(REQUIREMENTS)], check=True)
    stamp(venv).write_text(sha256(REQUIREMENTS) + sys.version)


def hermes_ready(settings, revision):
    mark = stamp(settings.hermes_home.parent)
    return mark.is_file() and mark.read_text().strip() == revision


def install_hermes(settings, revision):
    """Hermes' own installer, in a home folder of its own so it never touches another Hermes."""
    home = settings.hermes_home.parent
    keep = ("PATH", "LANG", "TERM", "SSL_CERT_FILE", "HTTPS_PROXY", "https_proxy")
    env = {name: os.environ[name] for name in keep if name in os.environ}
    env |= {"HOME": str(home), "HERMES_HOME": str(settings.hermes_home)}
    cmd = ["bash", str(home / "install.sh"), "--commit", revision, "--skip-setup", "--skip-browser"]
    cmd += ["--skip-computer-use", "--no-gateway-service"]
    if sp.run(cmd, cwd=home, env=env).returncode:
        raise InstallError("The Hermes installer failed. Its messages are above.")
    stamp(home).write_text(revision + "\n")


def import_models(settings):
    """Lets Colibri read the GGUF files. Runs in the sandbox and can write only its own new folder."""
    coli = settings.colibri_dir / "coli"
    if not coli.is_file():
        return
    for slot in (*config.TIERS, "creative"):
        model = settings.model_path(slot)
        if model is None or not model.is_file():
            continue
        bundle = model.with_suffix(".colibri")
        if bundle.exists():
            continue
        bundle.mkdir()
        try:
            box = sandbox.command([settings.colibri_dir, model], writable=[bundle], threads=settings.threads)
            cmd = [*box, str(coli.resolve()), "import", str(model.resolve()), "--out", str(bundle.resolve())]
            worked = sp.run(cmd).returncode == 0
        except BaseException:
            shutil.rmtree(bundle)
            raise
        if not worked:
            shutil.rmtree(bundle)
            print(f"Colibri cannot read {model.name}. {APP_NAME} will use llama.cpp for it.")


def launcher_paths():
    data_home = config.default_data_dir().parent
    command = Path.home() / ".local/bin" / APP_SLUG
    entry = data_home / "applications" / f"{APP_SLUG}.desktop"
    return command, entry, data_home / "icons/hicolor"


def icon_files(theme):
    """Each icon in this folder, and its place in the user's icon folder."""
    yield ICONS / f"{APP_SLUG}.svg", theme / "scalable/apps" / f"{APP_SLUG}.svg"
    for size in ICON_SIZES:
        yield ICONS / f"{APP_SLUG}-{size}.png", theme / f"{size}x{size}/apps" / f"{APP_SLUG}.png"


def made_here(path):
    return MARKER in path.read_text(errors="replace")


def write_launcher():
    command, entry, theme = launcher_paths()
    if command.exists() and not made_here(command):
        raise InstallError(f"{command} exists and was not made by this installer. Nothing was changed.")
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_text(
        f'#!/bin/sh\n{MARKER}\nPYTHONPATH={shlex.quote(str(ROOT))} exec /usr/bin/python3 -m orbitpat "$@"\n'
    )
    command.chmod(0o755)
    for source, icon in icon_files(theme):
        icon.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, icon)
    os.utime(theme)  # The desktop looks at this date to notice a new icon.
    entry.parent.mkdir(parents=True, exist_ok=True)
    # The window's class is the app's name, so the task bar finds this entry and its icon.
    entry.write_text(
        f"[Desktop Entry]\n{MARKER}\nType=Application\nName={APP_NAME}\n"
        f'Comment=Offline voice assistant\nExec="{command}"\nIcon={APP_SLUG}\nStartupWMClass={APP_NAME}\n'
        "Categories=Utility;\nTerminal=false\n"
    )
    print(f"\nInstalled. Start it with: {command}")


def remove_launcher():
    """Takes away what write_launcher() made. Models, settings and notes stay."""
    command, entry, theme = launcher_paths()
    for path in (command, entry):
        if path.exists() and not made_here(path):
            print(f"Kept {path}, which was not made by this installer.")
        else:
            path.unlink(missing_ok=True)
    for _, icon in icon_files(theme):
        icon.unlink(missing_ok=True)
    if theme.is_dir():
        os.utime(theme)
    print(f"Removed what the installer added: the {APP_SLUG} command, the menu entry and the icon.")
    print(f"Your models are still in {config.default_data_dir()}.")
    print(f"Your settings are still in {config.default_config_file().parent}.")


def select(components, only, extra, skip):
    known = {component["id"] for component in components}
    unknown = {*only, *extra, *skip} - known
    if unknown:
        raise InstallError(f"Unknown component: {', '.join(sorted(unknown))}. See --list.")
    chosen = set(only) or {c["id"] for c in components if c["default"]}
    chosen |= set(extra)
    chosen |= {need for c in components if c["id"] in chosen for need in c.get("needs", ())}
    return [c for c in components if c["id"] in chosen - set(skip)]


def is_ready(settings, component):
    if not all(present(settings.data_dir, item) for item in component.get("file", ())):
        return False
    if component["id"] == "speech-packages":
        return speech_ready(settings)
    if component["id"] == "hermes-agent":
        return hermes_ready(settings, component["revision"])
    return True


def install(settings, component):
    for item in component.get("file", ()):
        if not present(settings.data_dir, item):
            fetch(settings.data_dir, item)
    if component["id"] == "speech-packages":
        install_speech(settings)
    elif component["id"] == "hermes-agent":
        install_hermes(settings, component["revision"])


def check_system():
    if sys.platform != "linux" or os.uname().machine != "x86_64":
        raise InstallError("The pinned downloads are for 64-bit x86 Linux only.")
    if os.geteuid() == 0:
        raise InstallError("Run this as your normal user, not as root.")
    missing = {package for program, package in SYSTEM_PROGRAMS.items() if not shutil.which(program)}
    try:
        import tkinter  # noqa: F401
    except ImportError:
        missing.add("Python's tkinter")
    if not shutil.which("python3", path="/usr/bin"):
        missing.add("a system Python in /usr/bin")
    if missing:
        raise InstallError("Install these with your system's package manager first: " + ", ".join(sorted(missing)))


def check_space(settings, components):
    needed = sum(megabytes(c) for c in components if not is_ready(settings, c))
    download = needed
    needed += 3500 if any(c["id"] == "hermes-agent" for c in components) else 500
    free = shutil.disk_usage(settings.data_dir).free / 1e6
    if free < needed:
        raise InstallError(f"Not enough space in {settings.data_dir}: {needed:,.0f} MB needed, {free:,.0f} MB free.")
    print(f"To download: {download:,.0f} MB. Free in {settings.data_dir}: {free:,.0f} MB.")


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="install.sh", description=f"Download what {APP_NAME} needs.")
    parser.add_argument("--list", action="store_true", help="show every component and its licence, then stop")
    parser.add_argument("--accept-licenses", action="store_true", help="agree to every selected licence at once")
    parser.add_argument("--only", action="append", default=[], metavar="ID", help="install just this component")
    parser.add_argument("--with", action="append", default=[], metavar="ID", dest="extra", help="add an optional one")
    parser.add_argument("--no-launcher", action="store_true", help="add no command and no menu entry")
    parser.add_argument("--skip", action="append", default=[], metavar="ID", help="leave this component out")
    parser.add_argument("--uninstall", action="store_true", help="remove the command, the menu entry and the icon")
    options = parser.parse_args(arguments)
    try:
        if options.uninstall:
            remove_launcher()
            return 0
        components = load_manifest()
        if options.list:
            for component in components:
                print("\n" + describe(component) + ("" if component["default"] else "\n  Optional:     yes"))
            return 0
        settings = config.load()
        chosen = select(components, options.only, options.extra, options.skip)
        check_system()
        os.umask(0o077)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        check_space(settings, chosen)
        declined = []
        for component in chosen:
            if is_ready(settings, component):
                print(f"{component['name']}: already installed")
            elif agreed(component, options.accept_licenses):
                install(settings, component)
            else:
                declined.append(component["name"])
        import_models(settings)
        if options.no_launcher:
            print("\nInstalled without a command or menu entry.")
        else:
            write_launcher()
        if declined:
            print("Not installed, because you did not agree: " + ", ".join(declined))
        return 0
    except (InstallError, config.ConfigError, OSError, sp.CalledProcessError) as error:
        print(f"\nInstallation stopped: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nInstallation stopped. Run it again to continue.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
