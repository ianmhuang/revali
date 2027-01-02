"""The one way the fakes append to their call logs (REVALI_FAKE_LOG, REVALI_FAKE_WSL_CALLS):
under the OS lock on `<log>.lock`, the one revali.state.append_line takes, as the fake runner
thread does from inside revali. A plain `open(path, "a")` tears lines on Windows when writers
overlap, as that thread and a stub process do.

It does not import revali: the suite starts the fakes thousands of times, and importing
revali.state for this one line doubled the time of each start (tests/test_light_fakes.py)."""

import errno
import json
import os
import time

# as revali.state.FAKE_LOG_WINDOW_S: the lock is held for one write, so a writer still
# waiting this long writes
WINDOW_S = 10.0
# as revali.state._LOCK_HELD_ERRNOS: what a lock held by another process fails with
HELD_ERRNOS = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}


# credentials a test plants in revali's environment: a call's entry names those it was given.
# Under RepoCase only, which takes the machine's own out
PLANTED = ("GH_TOKEN", "VAULT_TOKEN")
PLANTED_ENV = "REVALI_FAKE_LOG_PLANTED"


def lock(fd):
    """Take the OS lock on `fd`, or raise the OSError that says why not."""
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(fd):
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:  # closing the descriptor releases it anyway
        pass


def wait_for_lock(fd):
    """True once the lock is taken, False when it is not to be had within WINDOW_S."""
    deadline = time.monotonic() + WINDOW_S
    pause = 0.01
    while True:
        try:
            lock(fd)
            return True
        except OSError as exc:
            if not isinstance(exc, BlockingIOError) and exc.errno not in HELD_ERRNOS:
                return False  # no lock support, say
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(pause, left))
        pause = min(pause * 2, 0.1)


def append(path, line):
    try:
        fd = os.open(path + ".lock", os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:  # no lock file to be had: the line is written all the same
        fd = None
    try:
        held = fd is not None and wait_for_lock(fd)
        try:
            with open(path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
        finally:
            if held:
                unlock(fd)
    finally:
        if fd is not None:
            os.close(fd)


def record(path, entry, env=os.environ):
    given = [name for name in PLANTED if name in env and PLANTED_ENV in env]
    append(path, json.dumps(dict(entry, planted=given) if given else entry))
