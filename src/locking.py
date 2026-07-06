"""Single-instance guard so two concurrent runs can't double-spend on Claude,
write duplicate rows, or race each other's archive moves (which on Windows can
overwrite an archived original). An O_EXCL lock file; a lock older than
stale_seconds is assumed abandoned and reclaimed.
"""

import os
import time
from contextlib import contextmanager
from pathlib import Path


class AlreadyRunning(RuntimeError):
    pass


@contextmanager
def single_instance(lock_path: Path, stale_seconds: float = 3600.0):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.exists():
        try:
            if time.time() - lock_path.stat().st_mtime > stale_seconds:
                lock_path.unlink()
        except OSError:
            pass
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise AlreadyRunning(
            f"another pipeline run is already active ({lock_path}); "
            "skipping this pass to avoid double-processing."
        )
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        try:
            lock_path.unlink()
        except OSError:
            pass
