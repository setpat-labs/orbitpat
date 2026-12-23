"""Settings. Built-in defaults, then config.toml, then environment variables."""

import fcntl
import os
import re
import shutil
import stat
import sysconfig
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from . import APP_NAME, APP_SLUG, ENV_PREFIX, interpreter, lines
from .skins import SKINS

TIERS = ("quick", "everyday", "deep")
BACKENDS = ("auto", "llama", "colibri")
SWITCHES = ("notes", "remember", "wikipedia", "push_to_talk", "fullscreen")
SETTINGS = (
    "data_dir",
    "backend",
    "threads",
    "gpu_layers",
    "voice",
    "recogniser",
    "skin",
    "vault",
    "personality",
    *SWITCHES,
)
# Speech to text. Parakeet makes fewer mistakes and needs more memory. Whisper steps in when Parakeet is not there.
RECOGNISERS = ("whisper", "parakeet")
# Below this much memory in all, Whisper is the default: Parakeet holds up to 1.5 GB, Whisper 0.7 GB.
PARAKEET_MEMORY_GB = 6
PARAKEET_FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
# Menu name -> (Piper voice, region). Only installed voices are offered.
VOICES = {
    "joe": ("en_US-joe-medium", "US"),
    "alba": ("en_GB-alba-medium", "UK"),
}
MODEL_LABELS = {
    "quick": "Qwen 0.8B",
    "everyday": "Qwen 4B",
    "deep": "Qwen 9B",
    "creative": "Your model",
}

NATIVE_DIRS = {"llama", "llama-vulkan", "colibri", "speech", "hermes", "espeak-ng", "libzim"}
ARCHITECTURE_PENDING = " pending"
SETUP_MARKERS = {"speech": ".speech-setup", "hermes": ".hermes-setup"}
SETUP_COMPONENTS = {"speech": "speech-packages", "hermes": "hermes-agent"}


class ConfigError(ValueError):
    """The config file or an environment variable holds something unusable."""


class SetupSelectorError(ConfigError):
    """A selected build needs to be replaced through the installer."""


def architecture():
    machine = os.uname().machine
    return "aarch64" if machine == "arm64" else machine


def setup_folder(data_dir, name):
    """Resolve the selected build, falling back only for pre-generation installations."""
    selector = data_dir / f".{name}-current"
    try:
        mode = selector.lstat().st_mode
    except FileNotFoundError:
        return data_dir / name
    repair = setup_repair(name)
    if stat.S_ISDIR(mode):
        raise ConfigError(
            f"{selector} is a directory. Move it out of the data folder before starting Orbitpat. {repair}"
        )
    try:
        selected = selector.read_text(encoding="utf-8").strip() if stat.S_ISREG(mode) else ""
    except (OSError, UnicodeError) as error:
        raise SetupSelectorError(f"Cannot read the selected build in {selector}. {repair}") from error
    if not re.fullmatch(rf"\.{name}-build-[a-zA-Z0-9_]+", selected):
        raise SetupSelectorError(f"Invalid selected build in {selector}. {repair}")
    folder = data_dir / selected
    try:
        mode = folder.lstat().st_mode
    except FileNotFoundError as error:
        raise SetupSelectorError(f"Missing selected build {folder}. {repair}") from error
    except OSError as error:
        raise SetupSelectorError(f"Invalid selected build in {selector}. {repair}") from error
    if not stat.S_ISDIR(mode):
        raise SetupSelectorError(f"Invalid selected build in {selector}. {repair}")
    return folder


def setup_repair(name):
    return f"Run ./install.sh --only {SETUP_COMPONENTS[name]} in the Orbitpat source folder to rebuild it."


def missing_setup(folder, name):
    return ConfigError(f"Missing {folder}. {setup_repair(name)}")


def setup_runtime(folder, name):
    """Find a usable environment without starting its interpreter."""
    repair = setup_repair(name)

    def directory(path):
        try:
            mode = path.stat().st_mode
        except FileNotFoundError as error:
            raise SetupSelectorError(f"Missing {path}. {repair}") from error
        except OSError as error:
            raise SetupSelectorError(f"Cannot access {path}. {repair}") from error
        if not stat.S_ISDIR(mode) or not os.access(path, os.R_OK | os.X_OK):
            raise SetupSelectorError(f"Cannot use setup directory {path}. {repair}")

    directory(folder)
    home = folder
    pattern = "bin/python"
    if name == "hermes":
        home = folder / ".hermes"
        directory(home)
        home = home.resolve()
        directory(home / "installs")
        pattern = "installs/*/environments/*/venv/bin/python"
    candidates = home.glob(pattern) if name == "hermes" else [home / pattern]
    for python in candidates:
        try:
            mounted = home.resolve(strict=True)
            if interpreter.usable(mounted / python.relative_to(home), mounted, name):
                return home, python
        except (OSError, RuntimeError, UnicodeError, ValueError):
            continue
    raise SetupSelectorError(f"No usable environment Python at {home / pattern}. {repair}")


def has_native_install(data_dir):
    # A native installer can publish files before writing its component stamp.
    try:
        entries = os.listdir(data_dir)
    except FileNotFoundError:
        return False
    native = NATIVE_DIRS.intersection(entries)
    if native == {"hermes"} and (data_dir / "hermes").is_dir():
        # A failed transfer can leave the directory and an unpublished script.
        try:
            native = set(os.listdir(data_dir / "hermes")) - {"install.sh.part"}
        except FileNotFoundError:
            native = set()
    # An interrupted builder's descendants can write even after closing the setup lease.
    if native or any(entry.startswith((".speech-build-", ".hermes-build-")) for entry in entries):
        return True
    # Setup may have stopped before publishing a destination. An empty folder
    # stays portable unless a process can still write that destination.
    for name in SETUP_MARKERS.values():
        if name in entries:
            fd = os.open(data_dir / name, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            finally:
                os.close(fd)
    return False


@contextmanager
def data_lock(data_dir, *, exclusive=False):
    """Serialize native publishing against native readers, including the first install."""
    try:
        directory = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        if exclusive:
            raise
        yield None
        return
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ConfigError(f"{data_dir} is being installed. Try again when installation finishes.") from error
        yield directory
    finally:
        os.close(directory)


def check_architecture(data_dir, machine):
    with data_lock(data_dir) as directory:
        if directory is not None:
            return architecture_under_lock(data_dir, machine)


def architecture_under_lock(data_dir, machine, *, occupied=None):
    """Reject foreign native installs and return any marker while holding the directory lock."""
    marker = data_dir / ".architecture"
    try:
        recorded = marker.read_text().strip()
    except FileNotFoundError:
        recorded = None
    except (OSError, UnicodeError) as error:
        raise ConfigError(f"Cannot read the installed architecture in {marker}: {error}") from error
    if occupied is None and (recorded is None or recorded.endswith(ARCHITECTURE_PENDING)):
        occupied = has_native_install(data_dir)
    if recorded is None:
        # Interrupted pre-marker installs were also x86-64, even without component stamps.
        installed = "x86_64" if occupied else machine
    else:
        installed = recorded.removesuffix(ARCHITECTURE_PENDING)
        if installed != recorded and installed in {"aarch64", "x86_64"} and not occupied:
            # A stopped installer may have reserved the folder without publishing any native files.
            installed = machine
    if installed != machine:
        raise ConfigError(f"{data_dir} was installed for {installed}. Use a separate data_dir and reinstall.")
    return recorded


@contextmanager
def native_access(data_dir, *, optional=False, setup=None):
    """Hold ownership stable while resolving paths and starting or running native code."""
    with data_lock(data_dir) as directory:
        if directory is not None:
            occupied = has_native_install(data_dir)
            recorded = architecture_under_lock(data_dir, architecture(), occupied=occupied)
            if setup is not None and os.path.lexists(data_dir / SETUP_MARKERS[setup]):
                raise ConfigError(f"{data_dir / setup} has an unfinished setup. Run its installer again.")
            if recorded is not None and recorded.endswith(ARCHITECTURE_PENDING):
                if occupied:
                    # An orphaned installer can still write to its destination.
                    raise ConfigError(f"{data_dir} has an unfinished native installation. Run the installer again.")
            elif recorded is not None or occupied:
                # A writer can only preserve a committed marker or claim occupied legacy data for x86-64.
                yield True
                return
        if not optional:
            if setup is not None:
                raise missing_setup(data_dir / setup, setup)
            raise FileNotFoundError(f"No native installation in {data_dir}.")
        yield False


def _xdg(variable, fallback):
    # The XDG specification says a relative value must be ignored.
    value = os.environ.get(variable, "")
    return Path(value) if value.startswith("/") else Path.home() / fallback


def default_config_file():
    return _xdg("XDG_CONFIG_HOME", ".config") / APP_SLUG / "config.toml"


def default_data_dir():
    return _xdg("XDG_DATA_HOME", ".local/share") / APP_SLUG


def default_vault():
    return Path.home() / "Documents" / f"{APP_NAME} Vault"


def memory_gb(file=Path("/proc/meminfo"), kind="MemTotal"):
    """All the memory of this computer in GB, or None when the system does not say. "MemAvailable" is the free part."""
    try:
        return int(re.search(rf"^{kind}:\s+(\d+) kB", file.read_text(), re.MULTILINE)[1]) / 1e6
    except (OSError, TypeError):
        return None


def vulkan_ready(root=Path("/")):
    """True when models can use a graphics chip in the sandbox: a render node, its driver and the Vulkan library.

    NVIDIA's driver needs more devices than the sandbox shows, so its chips do not count.
    """
    nodes = (root / "dev/dri").glob("renderD*")
    chips = [(root / "sys/class/drm" / node.name / "device/driver").resolve().name for node in nodes]
    folders = ("lib", "lib64", f"lib/{sysconfig.get_config_var('MULTIARCH')}")
    return (
        any(chip != "nvidia" for chip in chips)
        and any((root / "usr/share/vulkan/icd.d").glob("*.json"))
        and any((root / "usr" / folder / "libvulkan.so.1").exists() for folder in folders)
    )


@dataclass(frozen=True)
class Config:
    data_dir: Path = field(default_factory=default_data_dir)
    backend: str = "auto"
    threads: int = 4
    gpu_layers: int = 99
    voice: str = "joe"
    recogniser: str = "parakeet"
    little_memory: bool = False  # Whisper was chosen for this computer, not by the user.
    wikipedia: bool = True
    notes: bool = True
    vault: Path = field(default_factory=default_vault)
    remember: bool = True  # keeps lasting facts about the user in a note, without being asked
    push_to_talk: bool = False  # Hermes waits for the button before each question, instead of a conversation
    fullscreen: bool = True  # Opens in full screen, else in a window.
    skin: str = "orbit"
    personality: str = lines.DEFAULT  # which version of its own lines Orbit says
    file: Path | None = None  # where the window saves the skin; nothing is saved without it
    models: dict = field(default_factory=dict)
    labels: dict = field(default_factory=dict)

    def model_path(self, name):
        """Path of a model file, or None when the slot is empty (only Creative can be)."""
        value = self.models.get(name, "" if name == "creative" else name + ".gguf")
        return self.data_dir / "models" / Path(value).expanduser() if value else None

    def label(self, name):
        return self.labels.get(name) or MODEL_LABELS[name]

    @property
    def speech_dir(self):
        return setup_folder(self.data_dir, "speech")

    @property
    def speech_python(self):
        return self.speech_dir / "bin/python"

    @property
    def whisper_dir(self):
        return self.data_dir / "whisper"

    @property
    def parakeet_dir(self):
        return self.data_dir / "parakeet"

    def hearing(self):
        """(name, folder) of the recogniser to start: the chosen one, or Whisper while that is not all there."""
        files = [self.parakeet_dir / name for name in PARAKEET_FILES]
        if self.recogniser == "parakeet" and all(file.is_file() and file.stat().st_size for file in files):
            return "parakeet", self.parakeet_dir
        return "whisper", self.whisper_dir

    @property
    def vad_model(self):
        return self.data_dir / "vad/silero_vad.onnx"

    @property
    def espeak_dir(self):
        return self.data_dir / "espeak-ng"

    @property
    def gpu(self):
        """True when the Vulkan build is installed, can work here, and gpu_layers does not switch it off."""
        program = self.data_dir / "llama-vulkan/llama-server"
        return self.gpu_layers > 0 and program.is_file() and vulkan_ready()

    @property
    def llama_dir(self):
        return self.data_dir / ("llama-vulkan" if self.gpu else "llama")

    @property
    def colibri_dir(self):
        return self.data_dir / "colibri"

    @property
    def libzim_dir(self):
        return self.data_dir / "libzim"

    @property
    def wikipedia_dir(self):
        return self.data_dir / "wikipedia"

    @property
    def map_file(self):
        return self.data_dir / "map/world.txt"

    @property
    def hermes_home(self):
        return setup_folder(self.data_dir, "hermes") / ".hermes"

    def voice_dir(self, name):
        return self.data_dir / "voices" / VOICES[name][0]

    def installed_voices(self):
        found = [v for v in VOICES if (self.voice_dir(v) / (VOICES[v][0] + ".onnx")).is_file()]
        return found or [self.voice]


def _read_file(path, required):
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        if required:
            raise ConfigError(f"Config file not found: {path}") from None
        return {}
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path}: {error}") from None


def load(environ=None):
    env = os.environ if environ is None else environ
    chosen = env.get(ENV_PREFIX + "CONFIG")
    path = Path(chosen).expanduser() if chosen else default_config_file()
    data = _read_file(path, required=bool(chosen))

    unknown = set(data) - {*SETTINGS, "models", "labels"}
    if unknown:
        raise ConfigError(f"{path}: unknown setting {', '.join(sorted(unknown))}")
    slots = (*TIERS, "creative")
    for table in ("models", "labels"):
        values = data.setdefault(table, {})
        if not isinstance(values, dict) or set(values) - set(slots):
            raise ConfigError(f"{path}: [{table}] accepts only {', '.join(slots)}")
        if not all(isinstance(value, str) for value in values.values()):
            raise ConfigError(f"{path}: values in [{table}] must be text")

    for key in SETTINGS:
        if env.get(ENV_PREFIX + key.upper()):
            data[key] = env[ENV_PREFIX + key.upper()]
    for slot in slots:
        # An empty variable is meaningful here: it switches Creative off.
        if ENV_PREFIX + "MODEL_" + slot.upper() in env:
            data["models"][slot] = env[ENV_PREFIX + "MODEL_" + slot.upper()]

    for key in ("data_dir", "vault"):
        if key in data:
            data[key] = Path(str(data[key])).expanduser()
            if not data[key].is_absolute():
                raise ConfigError(f"{key} must be an absolute path")
    for key in SWITCHES:
        value = str(data.get(key, key != "push_to_talk")).lower()
        if value not in ("true", "false"):
            raise ConfigError(f"{key} must be true or false")
        data[key] = value == "true"
    for key, default, lowest, highest in (("threads", 4, 1, 256), ("gpu_layers", 99, 0, 999)):
        try:
            data[key] = int(data.get(key, default))
        except (TypeError, ValueError):
            raise ConfigError(f"{key} must be a number") from None
        if not lowest <= data[key] <= highest:
            raise ConfigError(f"{key} must be between {lowest} and {highest}")
    if data.get("backend", "auto") not in BACKENDS:
        raise ConfigError(f"backend must be one of {', '.join(BACKENDS)}")
    if data.get("voice", "joe") not in VOICES:
        raise ConfigError(f"voice must be one of {', '.join(VOICES)}")
    if data.get("recogniser", "parakeet") not in RECOGNISERS:
        raise ConfigError(f"recogniser must be one of {', '.join(RECOGNISERS)}")
    if "recogniser" not in data and (memory_gb() or PARAKEET_MEMORY_GB) < PARAKEET_MEMORY_GB:
        data.update(recogniser="whisper", little_memory=True)  # A setting of "parakeet" is respected.
    if data.get("skin", "orbit") not in SKINS:
        raise ConfigError(f"skin must be one of {', '.join(SKINS)}")
    if data.get("personality", lines.DEFAULT) not in lines.STEPS:
        data["personality"] = lines.DEFAULT  # Not worth refusing to start for.
    for tier in TIERS:
        if data["models"].get(tier) == "":
            raise ConfigError(f"models.{tier} cannot be empty")
    settings = Config(**data, file=path)
    # Never launch a foreign binary through binfmt when a drive moves between machines.
    check_architecture(settings.data_dir, architecture())
    return settings


def save_skin(path, name):
    save_setting(path, "skin", name)


def start_file(path):
    """Makes the config file, so that the next start knows that this one was not the first."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("# The settings of Orbitpat. config.example.toml lists them all.\n", encoding="utf-8")


def save_setting(path, key, value):
    """Sets a text or a switch in the config file. Every other line, comments included, stays as it is."""
    written = str(value).lower() if isinstance(value, bool) else f'"{value}"'
    path = path.resolve()  # A linked file stays a link.
    text = path.read_bytes().decode() if path.exists() else ""
    table = re.search(r"^[ \t]*\[", text, re.MULTILINE)
    cut = table.start() if table else len(text)
    setting = rf"""^([ \t]*{key}[ \t]*=[ \t]*)(?:"[^"\n]*"|'[^'\n]*'|true|false)"""
    head, found = re.subn(setting, rf"\g<1>{written}", text[:cut], count=1, flags=re.MULTILINE)
    changed = ("" if found else f"{key} = {written}\n") + head + text[cut:]
    if tomllib.loads(changed) != {**tomllib.loads(text), key: value}:
        raise ConfigError(f"{path}: could not set {key}")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".config-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(changed.encode())
        if path.exists():
            shutil.copymode(path, temporary)
        os.replace(temporary, path)
    except OSError:
        os.unlink(temporary)
        raise
