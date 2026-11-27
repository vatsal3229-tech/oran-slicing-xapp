"""Process + clock abstractions.

Everything that touches the OS goes through `Runner` and `Clock`, so the
orchestration logic can be unit-tested with fakes on any machine (including CI
and Windows), and the real implementations stay small.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import signal
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class SudoRequired(RuntimeError):
    """Raised when a command needs sudo but passwordless sudo is not available."""

    def __init__(self, commands: Sequence[str]):
        self.commands = list(commands)
        super().__init__("sudo needed:\n  " + "\n  ".join(self.commands))


class Runner(Protocol):
    def run(self, cmd: Sequence[str], *, sudo: bool = False, timeout: float | None = 60,
            cwd: Path | None = None) -> Result: ...

    def spawn(self, cmd: Sequence[str], *, log_path: Path, sudo: bool = False,
              cwd: Path | None = None) -> int: ...

    def alive(self, pid: int) -> bool: ...

    def stop(self, pid: int, *, sudo: bool = False, sig: int = signal.SIGINT) -> None: ...

    def sudo_ok(self) -> bool: ...


class Clock(Protocol):
    def now(self) -> float: ...

    def sleep(self, s: float) -> None: ...


class RealClock:
    def now(self) -> float:
        return time.time()

    def sleep(self, s: float) -> None:
        time.sleep(s)


def fmt_cmd(cmd: Sequence[str], sudo: bool = False) -> str:
    return ("sudo " if sudo else "") + " ".join(shlex.quote(c) for c in cmd)


class RealRunner:
    """subprocess-based runner. Uses `sudo -n` so it never prompts for a password."""

    def __init__(self) -> None:
        self._procs: dict[int, subprocess.Popen[bytes]] = {}
        self._sudo: bool | None = None

    def sudo_ok(self) -> bool:
        if self._sudo is None:
            if os.geteuid() == 0:  # type: ignore[attr-defined,unused-ignore]
                self._sudo = True
            else:
                r = subprocess.run(["sudo", "-n", "true"], capture_output=True)
                self._sudo = r.returncode == 0
        return self._sudo

    def _wrap(self, cmd: Sequence[str], sudo: bool) -> list[str]:
        if not sudo or os.geteuid() == 0:  # type: ignore[attr-defined,unused-ignore]
            return list(cmd)
        if not self.sudo_ok():
            raise SudoRequired([fmt_cmd(cmd, sudo=True)])
        return ["sudo", "-n", *cmd]

    def run(self, cmd: Sequence[str], *, sudo: bool = False, timeout: float | None = 60,
            cwd: Path | None = None) -> Result:
        try:
            p = subprocess.run(self._wrap(cmd, sudo), capture_output=True, text=True,
                               timeout=timeout, cwd=cwd)
        except FileNotFoundError as e:
            return Result(127, "", str(e))
        except subprocess.TimeoutExpired as e:
            return Result(124, (e.stdout or b"").decode() if isinstance(e.stdout, bytes)
                          else (e.stdout or ""), "timeout")
        return Result(p.returncode, p.stdout, p.stderr)

    def spawn(self, cmd: Sequence[str], *, log_path: Path, sudo: bool = False,
              cwd: Path | None = None) -> int:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        f = open(log_path, "ab")  # noqa: SIM115 - handle lives as long as the child
        p = subprocess.Popen(self._wrap(cmd, sudo), stdout=f, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, cwd=cwd, start_new_session=True)
        self._procs[p.pid] = p
        return p.pid

    def alive(self, pid: int) -> bool:
        p = self._procs.get(pid)
        if p is not None:
            return p.poll() is None
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True  # exists, owned by root (sudo child)
        return True

    def stop(self, pid: int, *, sudo: bool = False, sig: int = signal.SIGINT) -> None:
        if sudo and os.geteuid() != 0:  # type: ignore[attr-defined,unused-ignore]
            self.run(["kill", f"-{int(sig)}", str(pid)], sudo=True, timeout=10)
        else:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, sig)


def wait_until(pred: Callable[[], bool], timeout: float, clock: Clock,
               interval: float = 1.0) -> bool:
    """Poll `pred` until it is true or `timeout` seconds pass on `clock`."""
    deadline = clock.now() + timeout
    while True:
        if pred():
            return True
        if clock.now() >= deadline:
            return False
        clock.sleep(interval)


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""
