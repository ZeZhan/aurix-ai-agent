"""Keep a failed, interrupted or concurrent build from authorizing old binaries."""

import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


def _directory(root: Path) -> Path:
    return root / ".aurix-ai" / "flash-build"


def generation(root: Path) -> str:
    directory = _directory(root)
    receipt = directory / "last"
    if not receipt.exists():  # Projects built before this feature, or outside build_run.
        return ""
    value = receipt.read_text(encoding="ascii")
    if not value.startswith("ok:"):
        raise ValueError("Build running, interrupted or unsuccessful. Run a complete root build before flashing.")
    return value


def record(directory: Path, status: str) -> None:
    tmp = directory / uuid4().hex
    try:
        tmp.write_text(f"{status}:{uuid4().hex}", encoding="ascii")
        os.replace(tmp, directory / "last")
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def guard(root: Path):
    """Non-blocking process lock released by the OS even if the server is killed."""
    directory = _directory(root)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("Cannot lock project for build/flash (another operation may be active).") from error
        yield directory
