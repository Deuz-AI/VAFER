"""One command at a time in a checkout, through a lock of the operating system that ends with its process."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep
import os
import subprocess

if os.name == "nt":
    import msvcrt
else:
    import fcntl

RUNNING = "another gate, package or start is still running in this checkout"
PATIENCE = 5  # seconds for another git process to finish with the index
_mine = set()  # the lock files that this process holds


class Refuse(Exception):
    """A refusal or bad input: exit 2 with {"ok": false, "error": ...}."""


def git_file(repo, name) -> Path:
    """The path of a file in the git folder of this checkout. A linked worktree has a folder of its own."""
    p = subprocess.run(["git", "rev-parse", "--git-path", name], cwd=repo, capture_output=True)
    if p.returncode:
        raise Refuse("git rev-parse failed: " + p.stderr.decode("utf-8", "replace").strip())
    return Path(repo, p.stdout.decode("utf-8").rstrip("\r\n"))


def take(fh) -> bool:
    try:
        if os.name == "nt":
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except (PermissionError, BlockingIOError):
        return False


@contextmanager
def alone(repo, seconds):
    """Hold the checkout. Waits for another holder, at most this long, and refuses then. The file stays: without it two
    processes could hold two files of the same name. No child process inherits the lock."""
    path, end = git_file(repo, "vafer.lock"), monotonic() + seconds
    with path.open("a+b", buffering=0) as fh:  # closing the file ends the lock
        while not take(fh):
            if monotonic() >= end:
                raise Refuse(f"{RUNNING}, and it did not end within {seconds} seconds; run this command again later")
            sleep(0.2)
        _mine.add(path)
        try:
            yield
        finally:
            _mine.discard(path)
            if os.name == "nt":
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


def running(repo) -> bool:
    """Another process holds the checkout. Looks only, so two readers never take each other for a gate."""
    path = git_file(repo, "vafer.lock")
    if path in _mine:
        return False
    try:
        with path.open("rb", buffering=0) as fh:
            if os.name == "nt":
                fh.read(1)  # Windows refuses to read a byte that another handle has locked
            else:
                fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except (PermissionError, BlockingIOError):
        return True
    return False


def await_index(repo):
    """Wait until no other git process holds the index, and refuse when it stays locked."""
    index, end = git_file(repo, "index"), monotonic() + PATIENCE
    lock = index.with_name(index.name + ".lock")
    while os.path.lexists(lock):
        if monotonic() >= end:
            raise Refuse(f"git's index is locked by {lock}: wait for the git command that holds it, or delete the file when "
                         "none is running, then run this command again")
        sleep(0.2)
