"""One writer at a time: a thread lock plus a lock file shared between processes."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from decigraph.service.errors import RepositoryBusy

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

LOCK_FILENAME = ".lock"


class ActionLock:
    """Re-entrant in one thread; blocks other threads and other processes."""

    def __init__(self, base_dir: str | Path, timeout: float = 10.0) -> None:
        self._path = Path(base_dir) / LOCK_FILENAME
        self._timeout = timeout
        self._thread_lock = threading.RLock()
        self._depth = 0
        self._handle = None

    def __enter__(self) -> "ActionLock":
        self._thread_lock.acquire()
        try:
            if self._depth == 0:
                self._acquire_file()
            self._depth += 1
        except BaseException:
            self._thread_lock.release()
            raise
        return self

    def __exit__(self, *exc_info) -> None:
        self._depth -= 1
        if self._depth == 0:
            self._release_file()
        self._thread_lock.release()

    def _acquire_file(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self._path, "a+")
        deadline = time.monotonic() + self._timeout
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    handle.close()
                    raise RepositoryBusy(
                        f"Another process is writing to {self._path.parent}; try again in a moment") from None
                time.sleep(0.05)
        self._handle = handle

    def _release_file(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            else:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            handle.close()
