"""The one place a child process is started.

Every tool we run (git, claude, gh, rg, ruff, ...) prints UTF-8, but `text=True` alone
decodes with the locale code page, which is cp1252 on Windows. That turned any non-ASCII
byte in a diff into a "no textual diff" file. Going through here also finds the binary
through PATH and PATHEXT, so an npm `.cmd` shim resolves the way a shell would resolve it.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import Any


def resolve(name: str) -> str:
    """The full path of `name` on PATH, or `name` itself when it is not found.

    Falling back to the bare name keeps a missing binary failing in `subprocess` with the
    same `FileNotFoundError` callers already handle.
    """
    return shutil.which(name) or name


def run_text(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    """`subprocess.run` with UTF-8 text in and out and the binary resolved.

    Undecodable bytes become U+FFFD instead of raising. Other keyword arguments pass
    through, so this works as a drop-in `runner` for the places that inject one.
    """
    kwargs.setdefault("encoding", "utf-8")
    kwargs.setdefault("errors", "replace")
    kwargs.setdefault("text", True)
    # The one seam for child processes: argv lists only, never shell=True; callers pass fixed
    # tool names, and any user-supplied part is an argument, not a command.
    return subprocess.run([resolve(cmd[0]), *cmd[1:]], **kwargs)  # noqa: S603


def run_bytes(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    """`subprocess.run` in binary mode, for input that must reach the child byte for byte.

    Text mode would turn each "\n" on stdin into "\r\n" on Windows.
    """
    # The one seam for child processes: argv lists only, never shell=True; callers pass fixed
    # tool names, and any user-supplied part is an argument, not a command.
    return subprocess.run([resolve(cmd[0]), *cmd[1:]], **kwargs)  # noqa: S603
