"""Uses every part of Orbitpat once and reports each attempt to reach a network.

    python3 -m tests.offline LOG

Runs the real window with the installation that ORBITPAT_CONFIG names: small stand-ins in
test_offline.py, the real models on a Steam Deck. Two guards watch:

* A Python audit hook in Orbitpat's own process. It also sees attempts whose error is ignored.
* strace, which sees the system calls of every other program, sandboxed or not.

The private loopback and Unix sockets (screen, sound) are allowed. A name lookup is not, not even at
a resolver on the loopback: it would ask about an address outside.
"""

import ipaddress
import re
import shutil
import socket
import subprocess as sp
import sys
import time
import traceback
from pathlib import Path

DNS = 53
CALLS = "connect,bind,sendto,sendmsg,sendmmsg"
ADDRESS = re.compile(r'sin6?_port=htons\((\d+)\).*?(?:inet_addr\(|inet_pton\(AF_INET6, )"([^"]+)"')
attempts = []


def outside(host, port=0):
    """True unless this is the device itself. Every name but localhost counts as outside."""
    if port == DNS:
        return True
    try:
        address = ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return host not in (None, "", "localhost", b"localhost")
    return not (getattr(address, "ipv4_mapped", None) or address).is_loopback


def watch(event, arguments):
    """The audit hook. It only records, so a caught exception cannot hide an attempt."""
    if event in ("socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg"):
        sock, address = arguments
        if sock.family not in (socket.AF_INET, socket.AF_INET6) or not address or not outside(*address[:2]):
            return
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        address = arguments[0]
        if not outside(address):
            return
    else:
        return
    caller = next((f for f in reversed(traceback.extract_stack()[:-1]) if "orbitpat" in f.filename), None)
    attempts.append(f"{event} {address!r}" + (f" from {Path(caller.filename).name}:{caller.lineno}" if caller else ""))


def traced(cmd, log):
    """The command with every network call of it and its children written to `log`."""
    return ["strace", "-f", "-qq", "--seccomp-bpf", "--decode-pids=comm", "-e", f"trace={CALLS}", "-o", str(log), *cmd]


def outside_calls(log):
    """The lines of an strace log that name an address outside this device."""
    lines = Path(log).read_text(errors="replace").splitlines()
    return [line for line in lines if any(outside(host, int(port)) for port, host in ADDRESS.findall(line))]


def routes():
    """How many ways out the kernel offers. A fresh network namespace has none."""
    ipv4 = Path("/proc/net/route").read_text().splitlines()[1:]
    ipv6 = Path("/proc/net/ipv6_route")  # Missing when IPv6 is switched off.
    ipv6 = ipv6.read_text().splitlines() if ipv6.exists() else []
    return len(ipv4) + sum(not line.endswith(" lo") for line in ipv6)


class Session:
    """Operates the window like a user."""

    def __init__(self, settings):
        from orbitpat import ui

        self.app = ui.App(settings)
        self.app.root.focus_force()
        self.wait("idle")
        print("ok  the window opens", flush=True)

    def wait(self, *states, seconds=240):
        deadline = time.monotonic() + seconds
        while self.app.state not in states:
            if self.app.state == "error" or time.monotonic() > deadline:
                raise RuntimeError(f"expected {states}, got {self.app.state}: {self.app.view}")
            self.app.root.update()
            time.sleep(0.005)

    def answer(self, what, found=""):
        """Sends the words on screen and waits until the reply has been spoken."""
        self.app.ask()
        self.wait("done")
        turn = self.app.turns[-1]
        print(f"ok  {what}: {turn.words!r} -> {turn.answer!r}  {turn.found}", flush=True)
        if not self.app.wav:
            raise RuntimeError("the reply was not spoken")
        if found not in turn.found:
            raise RuntimeError(f"{found} was not searched")

    def ask(self, what, words, found=""):
        self.app.words, self.app.source = words, "mic"
        self.app.show("review", "You asked", words)
        self.answer(what, found)

    def learn(self):
        """Waits until Orbit has remembered a fact by itself."""
        deadline = time.monotonic() + 120
        while not self.app.remembered:
            if time.monotonic() > deadline:
                raise RuntimeError("the fact was not remembered")
            self.app.root.update()
            time.sleep(0.005)
        print(f"ok  remembered without being asked: {self.app.remembered}", flush=True)

    def summarise(self):
        """Keep the ordinary guards running while Quick folds the older exchanges."""
        from orbitpat.transcript import FULL, RECENT

        app = self.app
        if not app.summariser.ready():
            raise RuntimeError("Quick is needed for the conversation summary")
        for number in range(FULL + 1):
            if len(app.transcript.turns) > FULL:
                break
            self.ask("a longer conversation", f"Tell me about planet number {number + 1}.")
        if len(app.transcript.turns) <= FULL:
            raise RuntimeError("too few exchanges for a summary")
        deadline = time.monotonic() + 120
        while len(app.transcript.turns) > RECENT:
            if time.monotonic() > deadline or app.state == "error":
                raise RuntimeError("the conversation was not summarised")
            app.root.update()
            time.sleep(0.005)
        if len(app.transcript.turns) != RECENT or not any(text.strip() for text in app.transcript.summary):
            raise RuntimeError("empty conversation summary")
        print("ok  the conversation summary is filled", flush=True)

    def run(self):
        app = self.app
        app.sample_start()
        self.wait("review")
        self.answer("a spoken question to Hermes")
        self.ask("a note is saved", "Remember that my locker is number 42.")
        self.ask("a note is found", "What is the number of my locker?", "Note")
        self.ask("a fact about the user", "My name is Ana.")
        self.learn()
        fact = "How many moons does Mars have?"
        if app.wiki.file():
            self.ask("Wikipedia is searched", fact, "Wikipedia")
        self.summarise()
        for slot in ("quick", "everyday", "deep"):
            if app.config.model_path(slot).is_file():
                app.set_mode(slot)
                self.ask(f"{slot} answers once", fact)
                app.clear()
        app.set_mode("hermes")
        app.toggle_auto()
        self.wait("recording")
        app.stop_auto()
        print("ok  a conversation listens", flush=True)


def main(log):
    sys.addaudithook(watch)
    from orbitpat import config, processes

    processes.open_log(log)
    print(f"{routes()} network routes", flush=True)
    session = Session(config.load())
    try:
        session.run()
    finally:
        session.app.close()
        for attempt in attempts:
            print("NETWORK", attempt, flush=True)
    print(f"{len(attempts)} attempts to reach a network from Orbitpat's own process", flush=True)
    return bool(attempts)


def trace(log):
    """The whole session under strace. This is how to run it by hand."""
    calls = Path(log).with_suffix(".strace")
    failed = sp.run(traced([sys.executable, "-B", "-m", "tests.offline", log, "--inside"], calls)).returncode
    found = outside_calls(calls)
    print(*(f"NETWORK {line}" for line in found), sep="\n", end="\n" if found else "")
    print(f"{len(found)} attempts to reach a network from any program, in {calls.name}", flush=True)
    return bool(failed or found)


if __name__ == "__main__":
    if not shutil.which("strace"):
        sys.exit("strace is missing")
    sys.exit(main(sys.argv[1]) if sys.argv[2:] == ["--inside"] else trace(sys.argv[1]))
