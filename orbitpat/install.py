"""Downloads the models, voices and programs listed in components.toml.

Nothing is fetched until the user has seen that component's licence and agreed to it. Every file is
checked against its sha256 before it is used. No root rights are needed or accepted.
"""

import argparse
import ctypes
import datetime
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess as sp
import sys
import sysconfig
import tarfile
import tempfile
import tomllib
import zipfile
from contextlib import contextmanager, suppress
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
ELF_MACHINES = {"x86_64": 62, "aarch64": 183}


class InstallError(RuntimeError):
    pass


def review_record(item, component_id, *, hosted=False):
    field, use = ("hosted_test_review", "hosted-test") if hosted else ("review", "local-install")
    review = item.get(field)
    invalid = {"status": "invalid or missing", "reviewer": "", "date": ""}
    if not isinstance(review, dict) or not all(
        isinstance(review.get(key), str) for key in ("status", "reviewer", "date", "sha256", "scope")
    ):
        return invalid
    expected_scope = f"{item['machine']}:{component_id}:{use}"
    sha = item["sha256"]
    if review["scope"] != expected_scope or review["sha256"] != sha or not re.fullmatch(r"[a-f0-9]{64}", sha):
        return invalid
    if review["status"] == "pending" and not (review["reviewer"] or review["date"]):
        return review
    if review["status"] != "approved" or not review["reviewer"].strip():
        return invalid
    try:
        if datetime.date.fromisoformat(review["date"]).isoformat() == review["date"]:
            return review
    except ValueError:
        pass
    return invalid


def load_manifest(path=MANIFEST, *, machine=None):
    """Resolve native files before listing, calculating space, checking stamps or asking consent."""
    machine = machine or config.architecture()
    with path.open("rb") as handle:
        components = tomllib.load(handle)["component"]
    for component in components:
        for item in component.get("file", ()):
            if "build" not in item:
                continue
            builds = item.pop("build")
            if machine not in ELF_MACHINES or machine not in builds:
                raise InstallError(f"No {machine} build of {component['name']}. Supported Linux CPUs: x86_64, aarch64.")
            build = builds[machine]
            if not item.get("elf") or not {"url", "sha256", "size"} <= build.keys():
                raise InstallError(f"Incomplete {machine} build of {component['name']}.")
            item.update(build, machine=machine)
            if machine == "aarch64":
                review = review_record(item, component["id"])
                component["cleared"] = review["status"] == "approved"
                component["decision"] = f"{review['status']} ({review['reviewer']}, {review['date']})"
    return components


def hosted_libzim_item():
    (item,) = next(c for c in load_manifest() if c["id"] == "libzim")["file"]
    if item["machine"] == "aarch64":
        status = review_record(item, "libzim", hosted=True)["status"]
        if status != "approved":
            raise InstallError(f"Hosted ARM64 libzim test use review is {status}. Use a verified local test fixture.")
    return item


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
    for item in component.get("file", ()):
        if "machine" in item:
            lines.append(f"  Linux build:  {item['machine']}")
        if item.get("machine") == "aarch64":
            lines.append(f"  Build SHA256: {item['sha256']}")
            reviews = [("Build review", review_record(item, component["id"]))]
            if component["id"] == "libzim":
                reviews.append(("Hosted ARM64 test review", review_record(item, component["id"], hosted=True)))
            for label, review in reviews:
                lines.append(
                    f"  {label}: {review['status']}"
                    f" | Reviewer: {review['reviewer'] or '(empty)'} | Date: {review['date'] or '(empty)'}"
                )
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


def correct_build(folder, item):
    """Check the ELF class, byte order and machine without executing downloaded code."""
    if "elf" not in item:
        return True
    path = folder / item["elf"]
    if not path.is_file():
        return False
    with path.open("rb") as handle:
        header = handle.read(65)
    return (
        len(header) == 65
        and header.startswith(b"\x7fELF\x02\x01\x01")
        and int.from_bytes(header[18:20], "little") == ELF_MACHINES[item["machine"]]
    )


def stamp_text(folder):
    mark = stamp(folder)
    try:
        if stat.S_ISREG(mark.lstat().st_mode):
            return mark.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        pass
    return ""


def archive_entry(path, mode):
    if stat.S_ISLNK(mode):
        return ["link", os.readlink(path)]
    if stat.S_ISDIR(mode):
        return ["directory", stat.S_IMODE(mode)]
    if stat.S_ISREG(mode):
        return [stat.S_IMODE(mode), sha256(path)]
    raise ValueError(f"Unexpected archive entry: {path}")


def archive_inventory(folder, expected=None):
    """Fingerprint extracted files and link destinations without following directory symlinks."""
    inventory = {}

    def scan(directory):
        for path in directory.iterdir():
            relative = path.relative_to(folder).as_posix()
            if relative == ".installed" or (expected is not None and relative not in expected):
                continue
            mode = path.lstat().st_mode
            inventory[relative] = archive_entry(path, mode)
            if stat.S_ISDIR(mode):
                scan(path)

    scan(folder)
    return inventory


def inventory_checksum(digest, entries):
    # Detect accidental omissions even when the remaining files all match.
    return hashlib.sha256((digest + "\n" + json.dumps(entries, sort_keys=True)).encode()).hexdigest()


def checked_inventory(digest, raw):
    try:
        entries = json.loads(raw)
        if isinstance(entries, dict):
            checksum = entries.pop(".installed", None)
            if checksum == inventory_checksum(digest, entries):
                return entries
    except (ValueError, RecursionError):
        pass
    return {}


def archive_present(path, item):
    if path.is_symlink():
        return False
    recorded, _, inventory = stamp_text(path).partition("\n")
    if recorded != item["sha256"]:
        return False
    if "elf" not in item:
        return not inventory.strip()
    expected = checked_inventory(recorded, inventory)
    try:
        return item["elf"] in expected and archive_inventory(path, expected) == expected and correct_build(path, item)
    except (OSError, ValueError):
        return False


def verified_file(path, item):
    try:
        info = path.lstat()
        return stat.S_ISREG(info.st_mode) and info.st_size == item["size"] and sha256(path) == item["sha256"]
    except OSError:
        return False


def present(data_dir, item):
    path = target(data_dir, item)
    if "unpack" in item:
        return archive_present(path, item)
    return verified_file(path, item)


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
    size = part.stat().st_size
    if found != item["sha256"] or size != item["size"]:
        part.unlink()
        raise InstallError(
            f"Wrong checksum or size for {item['url']}\n  expected {item['sha256']} ({item['size']} bytes)"
            f"\n  received {found} ({size} bytes)\nThe file was deleted."
        )
    os.replace(part, destination)


def publish_archive(ready, folder):
    if not os.path.lexists(folder):
        os.rename(ready, folder)
        return
    # Linux can exchange nonempty directories while keeping the installed path continuously available.
    # On a filesystem without exchange support the operation fails with the old directory in place.
    renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if renameat2 is None:
        raise InstallError(f"Atomic replacement is unavailable for {folder}. Use another Linux data folder.")
    at_fdcwd, rename_exchange = -100, 2
    if renameat2(at_fdcwd, os.fsencode(ready), at_fdcwd, os.fsencode(folder), rename_exchange):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(folder))


@contextmanager
def archive_stage(folder):
    """Clean up either the unpublished stage or the old tree after exchange."""
    temporary = Path(tempfile.mkdtemp(dir=folder.parent, prefix=f".{folder.name}-stage-"))
    try:
        yield temporary
    finally:
        # TemporaryDirectory retries failed unlinks by chmod'ing the child too.
        # It can have hard links outside the stage. Only change private directories.
        try:
            shutil.rmtree(temporary)
        except PermissionError:
            for _, _, _, fd in os.fwalk(temporary, follow_symlinks=False):
                if os.fstat(fd).st_mode & 0o700 != 0o700:
                    os.fchmod(fd, 0o700)
            shutil.rmtree(temporary)


def unpack(archive, item, folder, *, stage=None):
    """Unpacks into a new folder first, so a failure never leaves half an installation."""
    with archive_stage(folder) as temporary:
        raw, ready = temporary / "raw", temporary / "ready"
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
        if not correct_build(ready, item):
            raise InstallError(f"Expected a 64-bit {item['machine']} ELF file at {item['path']}/{item['elf']}.")
        if os.path.lexists(stamp(ready)):
            raise InstallError(f"Unexpected installation stamp in archive: {item['url']}")
        recorded = item["sha256"] + "\n"
        if "elf" in item:
            entries = archive_inventory(ready)
            # The archive itself cannot contain this reserved name.
            entries[".installed"] = inventory_checksum(item["sha256"], entries)
            recorded += json.dumps(entries, sort_keys=True) + "\n"
        stamp(ready).write_text(recorded, encoding="utf-8")
        if stage is not None:
            stage(ready)
        publish_archive(ready, folder)


def stage_companion(data_dir, folder, ready, item):
    original = data_dir / item["path"]
    relative = original.relative_to(folder)
    staged = target(ready, {"path": relative})
    if os.path.lexists(staged) or staged.resolve() != ready.resolve() / relative:
        raise InstallError(f"Archive entry conflicts with companion file: {item['path']}")
    if os.path.lexists(original) and not stat.S_ISREG(original.lstat().st_mode):
        raise InstallError(f"Move the conflicting path {original} aside before repairing the companion file.")
    staged.parent.mkdir(parents=True, exist_ok=True)
    partial = original.with_name(original.name + ".part")
    cache = data_dir / "downloads" / f"companion-{item['sha256']}"
    for source in (original, partial, cache):
        with suppress(OSError, RuntimeError):
            if (
                not source.is_symlink()
                and source.resolve().is_relative_to(data_dir.resolve())
                and verified_file(source, item)
            ):
                break
    else:
        # A transfer may survive a killed installer. Keep its writes in this attempt's staging area.
        source = ready.parent / "companion-transfer"
        download(item, source)
        with suppress(OSError, RuntimeError):
            if cache.parent.resolve().is_relative_to(data_dir.resolve()):
                cache.parent.mkdir(parents=True, exist_ok=True)
                os.link(source, cache)
    shutil.copy2(source, staged)
    if not verified_file(staged, item):
        raise InstallError(f"Companion changed while staging: {item['path']}")


def preserve_partial(path, destination):
    # Keep even an unreadable, possibly user-owned partial. Never chmod it or
    # use it as the new notice. An exchange failure leaves its original name.
    for parent in (path.parent, destination.parent):
        if not os.access(parent, os.W_OK | os.X_OK):
            raise InstallError(f"Cannot preserve {path}. Restore write access to {path.parent} and retry.")
    try:
        os.link(path, destination, follow_symlinks=False)
    except OSError as error:
        raise InstallError(
            f"Cannot preserve partial {path}. Move it to a backup outside the data folder and retry."
        ) from error


def keep_component_files(folder, ready, omit, managed=()):
    """Merge additions without following links or overwriting unknown content."""
    partials = {name + ".part" for name in omit if name != ".installed"}

    def copy_extras(old, new):
        for path in old.iterdir():
            relative = path.relative_to(folder).as_posix()
            if relative in omit:
                continue
            destination = new / path.name
            mode = path.lstat().st_mode
            exists = os.path.lexists(destination)
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
                raise InstallError(f"Cannot preserve special file {path}. Move it aside before retrying.")
            # A changed entry that disappeared upstream might be a personal
            # replacement. Only retire it when it still matches the old record.
            if not exists and relative in managed and archive_entry(path, mode) != managed[relative]:
                raise InstallError(
                    f"Cannot preserve changed {path}. Move it to a backup outside the data folder and retry."
                )
            if exists:
                staged_mode = destination.lstat().st_mode
                if stat.S_ISDIR(mode) != stat.S_ISDIR(staged_mode):
                    raise InstallError(f"Cannot preserve {path}. Move it aside before retrying.")
                # A legacy or damaged inventory cannot establish ownership.
                # Only coalesce identical entries, including mode and link text.
                if relative not in managed:
                    if managed and not stat.S_ISDIR(mode):
                        raise InstallError(f"Cannot preserve file {path}. Move it aside before retrying.")
                    if archive_entry(path, mode) != archive_entry(destination, staged_mode):
                        raise InstallError(
                            f"Cannot preserve {path}. Move it to a backup outside the data folder and retry."
                        )
            if stat.S_ISDIR(mode):
                if not exists:
                    destination.mkdir()
                copy_extras(path, destination)
                if not exists:
                    if relative in managed and not any(destination.iterdir()):
                        destination.rmdir()
                    else:
                        shutil.copystat(path, destination)
            elif not exists and relative not in managed:
                if stat.S_ISLNK(mode):
                    destination.symlink_to(os.readlink(path))
                elif relative in partials and not os.access(path, os.R_OK):
                    preserve_partial(path, destination)
                else:
                    shutil.copy2(path, destination, follow_symlinks=False)

    if os.path.lexists(folder):
        if folder.is_symlink() or not folder.is_dir():
            raise InstallError(f"Move the conflicting component path {folder} aside before retrying.")
        try:
            copy_extras(folder, ready)
            shutil.copystat(folder, ready)
        except PermissionError as error:
            raise InstallError(
                f"Cannot preserve {error.filename or folder}. Check access or move {folder} to a backup "
                "outside the data folder and retry."
            ) from error


def fetch(data_dir, item, *, companions=()):
    path = target(data_dir, item)
    if "unpack" not in item:
        download(item, path)
        return
    if companions or "elf" in item:
        if path.is_symlink():
            raise InstallError(f"Move the conflicting component path {path} aside before retrying.")
        if os.path.lexists(stamp(path)) and not stat.S_ISREG(stamp(path).lstat().st_mode):
            raise InstallError(f"Cannot preserve {stamp(path)}. Move it aside before retrying.")
        omit = {str(Path(companion["path"]).relative_to(item["path"])) for companion in companions}

        def stage(ready):
            for companion in companions:
                stage_companion(data_dir, path, ready, companion)

        if companions and archive_present(path, item):
            with archive_stage(path) as temporary:
                ready = temporary / "ready"
                ready.mkdir()
                stage(ready)
                keep_component_files(path, ready, omit)
                if not archive_present(ready, item):
                    raise InstallError(f"The archive files changed while staging {path}. Retry the installation.")
                publish_archive(ready, path)
            return

        def stage_replacement(ready):
            stage(ready)
            digest, _, raw = stamp_text(path).partition("\n")
            managed = checked_inventory(digest, raw)
            keep_component_files(path, ready, omit | {".installed"}, managed)
    else:
        stage_replacement = None
    archive = data_dir / "downloads" / item["url"].rsplit("/", 1)[1]
    if not verified_file(archive, item):
        download(item, archive)
    if stage_replacement is None:
        unpack(archive, item, path)
    else:
        unpack(archive, item, path, stage=stage_replacement)
    archive.unlink()


def check_build(folder, name, revision):
    """Use the same requirements for publication and later reuse."""
    config.setup_runtime(folder, name)
    recorded = stamp_text(folder)
    if not revision or (recorded != revision and not (name == "hermes" and recorded == revision + "\n")):
        raise config.SetupSelectorError(f"Missing or stale setup stamp at {folder}. {config.setup_repair(name)}")


def setup_ready(settings, name, revision, folder=None, *, explain=False):
    if os.path.lexists(settings.data_dir / config.SETUP_MARKERS[name]):
        return False
    try:
        folder = config.setup_folder(settings.data_dir, name) if folder is None else folder
        check_build(folder, name, revision)
    except config.SetupSelectorError as error:
        if explain:
            print(error)
        return False
    return True


def speech_ready(settings, venv=None, *, explain=False):
    return setup_ready(settings, "speech", sha256(REQUIREMENTS) + sys.version, venv, explain=explain)


def restore_staged_script(data_dir, staged):
    """Undo only this attempt's publication. Reading the copy source can change its access time."""
    script = data_dir / "hermes/install.sh"
    part = script.with_name("install.sh.part")
    current = script.lstat()
    if (
        os.path.samestat(current, staged)
        and current.st_ctime_ns == staged.st_ctime_ns
        and current.st_size == staged.st_size
        and not os.path.lexists(part)
    ):
        script.rename(part)


@contextmanager
def setup_attempt(settings, component, directory, destination):
    """Keep the destination unavailable until its own setup has completed."""
    data_dir = settings.data_dir
    marker = data_dir / config.SETUP_MARKERS[destination]
    flags = os.O_RDWR | os.O_NOFOLLOW
    try:
        lease = os.open(marker, flags | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
    except FileExistsError:
        lease = os.open(marker, flags)
        created = False
    started, completed = False, False
    build = staged_script = None

    def run(cmd, **options):
        nonlocal started
        previous = started
        started = True
        try:
            # The setup process retains the lease if its installer parent dies.
            child = sp.Popen(cmd, pass_fds=(lease,), **options)
        except OSError:
            started = previous
            raise
        with child:
            return child.wait()

    def lock(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise InstallError(f"{data_dir / destination} setup is still running. Retry after it exits.") from error

    try:
        lock(lease)
        if created:
            os.fsync(directory)
        # A partial script download alone leaves a portable folder.
        staged_script = install_files(settings, component)
        # venv, pip and Hermes spawn helpers which may close every inherited descriptor.
        # Never reuse, move or delete their working tree. Even after SIGKILL a helper may
        # still open files by absolute name, as do the scripts installed by a successful venv.
        build = Path(tempfile.mkdtemp(dir=data_dir.resolve(), prefix=f".{destination}-build-"))
        yield run, build
        completed = True
    finally:
        os.close(lease)
        if not started and not completed:
            # Allocation and copying can fail before Popen. If restoration fails, the
            # published script still counts as occupied and keeps its CPU reservation.
            if staged_script is not None:
                with suppress(OSError):
                    restore_staged_script(data_dir, staged_script)
            if build is not None:
                (build / "install.sh").unlink(missing_ok=True)
                build.rmdir()
            if created:
                marker.unlink()
    if completed:
        # A descendant that inherited the lease may still be writing after the launcher exited.
        probe = os.open(marker, flags)
        try:
            lock(probe)
            revision = sha256(REQUIREMENTS) + sys.version if destination == "speech" else component["revision"]
            check_build(build, destination, revision)
            if not all(present(data_dir, item) for item in component.get("file", ())):
                raise config.SetupSelectorError(f"Setup files changed. {config.setup_repair(destination)}")
            write_marker(data_dir / f".{destination}-current", directory, build.name)
            marker.unlink()
            os.fsync(directory)
        finally:
            os.close(probe)


def install_speech(venv, run):
    cmd = [sys.executable, "-m", "venv", "--clear", str(venv)]
    if code := run(cmd):
        raise sp.CalledProcessError(code, cmd)
    cmd = [str(venv / "bin/python"), "-m", "pip", "--isolated", "install", "--no-cache-dir"]
    cmd += ["--disable-pip-version-check", "--require-hashes", "--only-binary", ":all:"]
    cmd += ["-r", str(REQUIREMENTS)]
    if code := run(cmd):
        raise sp.CalledProcessError(code, cmd)
    stamp(venv).write_text(sha256(REQUIREMENTS) + sys.version)


def hermes_ready(settings, revision, folder=None, *, explain=False):
    return setup_ready(settings, "hermes", revision, folder, explain=explain)


def install_hermes(home, revision, run):
    """Hermes' own installer, in a home folder of its own so it never touches another Hermes."""
    script = home.parent / "hermes/install.sh"
    shutil.copyfile(script, home / "install.sh")
    keep = ("PATH", "LANG", "TERM", "SSL_CERT_FILE", "HTTPS_PROXY", "https_proxy")
    env = {name: os.environ[name] for name in keep if name in os.environ}
    env |= {"HOME": str(home), "HERMES_HOME": str(home / ".hermes")}
    cmd = ["bash", str(home / "install.sh"), "--commit", revision, "--skip-setup", "--skip-browser"]
    cmd += ["--skip-computer-use", "--no-gateway-service"]

    if run(cmd, cwd=home, env=env):
        raise InstallError("The Hermes installer failed. Its messages are above.")
    stamp(home).write_text(revision + "\n")


def import_models(settings):
    """Lets Colibri read the GGUF files. Runs in the sandbox and can write only its own new folder."""
    with config.native_access(settings.data_dir, optional=True) as owned:
        if owned:
            import_colibri_models(settings)


def import_colibri_models(settings):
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


SETUP_DESTINATIONS = {component: name for name, component in config.SETUP_COMPONENTS.items()}


def is_ready(settings, component, *, explain=False):
    destination = SETUP_DESTINATIONS.get(component["id"])
    try:
        if destination is not None:
            folder = config.setup_folder(settings.data_dir, destination)
    except config.SetupSelectorError as error:
        if explain:
            print(error)
        return False
    if not all(present(settings.data_dir, item) for item in component.get("file", ())):
        return False
    if destination == "speech":
        return speech_ready(settings, folder, explain=explain)
    if destination == "hermes":
        return hermes_ready(settings, component["revision"], folder, explain=explain)
    return True


def write_architecture(data_dir, directory, recorded):
    write_marker(data_dir / ".architecture", directory, recorded)


def write_marker(path, directory, recorded):
    handle = tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=path.name + "-", delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(recorded + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        os.fsync(directory)
    finally:
        temporary.unlink(missing_ok=True)


def installs_native(component):
    return component["id"] in SETUP_DESTINATIONS or any("elf" in item for item in component.get("file", ()))


def check_writable(data_dir):
    if not os.access(data_dir, os.W_OK | os.X_OK):
        raise InstallError(f"Cannot write to data folder {data_dir}. Choose a writable data_dir or restore its access.")


def install(settings, component):
    if not installs_native(component):
        install_files(settings, component)
        return
    data_dir = settings.data_dir
    machine = config.architecture()
    marker = data_dir / ".architecture"
    pending = machine + config.ARCHITECTURE_PENDING
    with config.data_lock(data_dir, exclusive=True) as directory:
        recorded = config.architecture_under_lock(data_dir, machine)
        check_writable(data_dir)
        destination = SETUP_DESTINATIONS.get(component["id"])
        if destination is not None:
            with suppress(config.SetupSelectorError):
                config.setup_folder(data_dir, destination)
        if recorded == machine:
            install_native_files(settings, component, directory)
            return
        if config.has_native_install(data_dir):
            # Preserve ownership through a retry that may replace a native directory.
            write_architecture(data_dir, directory, machine)
            install_native_files(settings, component, directory)
            return
        try:
            write_architecture(data_dir, directory, pending)
            install_native_files(settings, component, directory)
            write_architecture(data_dir, directory, machine)
        finally:
            if not config.has_native_install(data_dir):
                try:
                    if marker.read_text().strip() == pending:
                        marker.unlink()
                except FileNotFoundError:
                    pass


def install_native_files(settings, component, directory):
    destination = SETUP_DESTINATIONS.get(component["id"])
    if destination is None:
        install_files(settings, component)
    else:
        with setup_attempt(settings, component, directory, destination) as (run, build):
            if destination == "speech":
                install_speech(build, run)
            else:
                install_hermes(build, component["revision"], run)


def install_files(settings, component):
    script = settings.data_dir / "hermes/install.sh"
    staged_script = None
    files = component.get("file", ())
    for item in files:
        if "unpack" in item:
            folder = Path(item["path"])
            companions = [other for other in files if "unpack" not in other and folder in Path(other["path"]).parents]
            if companions:
                if not all(present(settings.data_dir, entry) for entry in (item, *companions)):
                    fetch(settings.data_dir, item, companions=companions)
                continue
        if not present(settings.data_dir, item):
            new_script = (
                component["id"] == "hermes-agent"
                and item["path"] == "hermes/install.sh"
                and not os.path.lexists(script)
            )
            fetch(settings.data_dir, item)
            if new_script:
                staged_script = script.lstat()
    return staged_script


def ready_for_install(settings, component):
    if not installs_native(component):
        return is_ready(settings, component)
    machine = config.architecture()
    data_dir = settings.data_dir
    with config.data_lock(data_dir, exclusive=True) as directory:
        recorded = config.architecture_under_lock(data_dir, machine)
        ready = is_ready(settings, component, explain=True)
        if not ready:
            check_writable(data_dir)
        # A previous installer may have stopped after publishing the complete component.
        if ready and recorded == machine + config.ARCHITECTURE_PENDING and config.has_native_install(data_dir):
            write_architecture(data_dir, directory, machine)
        return ready


def check_system():
    machine = config.architecture()
    if sys.platform != "linux" or machine not in ELF_MACHINES or sys.maxsize < 2**32 or sys.byteorder != "little":
        raise InstallError("The pinned downloads need 64-bit little-endian Linux on x86_64 or aarch64.")
    if sysconfig.get_config_var("MULTIARCH") != f"{machine}-linux-gnu":
        raise InstallError(f"Use a native {machine} system Python on glibc Linux.")
    if machine == "aarch64":
        if (
            sys.implementation.name != "cpython"
            or sysconfig.get_config_var("Py_GIL_DISABLED")
            or sys.version_info >= (3, 16)
        ):
            raise InstallError("The pinned ARM64 wheels need standard CPython 3.11 to 3.15 with the GIL.")
        try:
            libc = os.confstr("CS_GNU_LIBC_VERSION") or ""
            version = tuple(map(int, libc.removeprefix("glibc ").split(".")))
        except (OSError, ValueError):
            version = ()
        if version < (2, 38):
            raise InstallError("The ARM64 llama.cpp and Colibri builds need glibc 2.38 or newer.")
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
            if ready_for_install(settings, component):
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
