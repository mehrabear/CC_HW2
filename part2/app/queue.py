"""Queue stored as one name per line with fcntl locking and atomic replacement.

The HTTP server calls these functions. Tests also call them directly
with a temporary directory and do not start Docker.
"""

from __future__ import annotations

import fcntl
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MAX_NAME_LENGTH = 40


def _validate_name(name: str) -> str:
    """Validate and normalize a student name before touching the queue file."""
    if not isinstance(name, str):
        raise ValueError("name must be a string")  # noqa: TRY004
    if "\n" in name or "\r" in name:
        raise ValueError("name must not contain newlines")
    cleaned = name.strip()
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise ValueError("name must be between 1 and 40 characters")
    return cleaned


@contextmanager
def _queue_lock(queue_path: Path) -> Iterator[None]:
    """Acquire an exclusive lock on a stable lock file beside the queue file.

    A dedicated lock file (queue.lock) is used instead of locking queue.txt
    directly because take() replaces queue.txt via os.replace(). Locking a
    replaced file would allow another request to lock the newly created inode.
    Each invocation opens its own file descriptor so multi-threaded servers
    and multi-container replicas on the same volume serialize properly.
    """
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = queue_path.parent / "queue.lock"
    with open(lock_path, "a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _atomic_write_lines(queue_path: Path, lines: list[str]) -> None:
    """Write lines to a unique temporary file in the same directory and replace."""
    content = "".join(f"{line}\n" for line in lines)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=queue_path.parent,
            prefix=".queue_",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = tmp_file.name
            tmp_file.write(content)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, queue_path)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def join(path: str | Path, name: str) -> int:
    """Append one person and return the ticket number.

    The ticket number is how many names are in the file after this join.
    Strip spaces around the name before storing it.
    Raise ValueError, and do not create or change the file, when the
    stripped name is empty, longer than 40 characters, or the original
    name contains a newline.
    """
    cleaned = _validate_name(name)
    queue_path = Path(path)

    with _queue_lock(queue_path):
        lines: list[str] = []
        if queue_path.exists():
            lines = [
                line
                for line in queue_path.read_text(encoding="utf-8").splitlines()
                if line
            ]
        lines.append(cleaned)
        _atomic_write_lines(queue_path, lines)
        return len(lines)


def take(path: str | Path) -> str:
    """Remove and return the first name.

    Raise LookupError when the file is missing or has no names.
    """
    queue_path = Path(path)

    with _queue_lock(queue_path):
        if not queue_path.exists():
            raise LookupError("queue is empty")
        lines = [
            line
            for line in queue_path.read_text(encoding="utf-8").splitlines()
            if line
        ]
        if not lines:
            raise LookupError("queue is empty")
        first = lines[0]
        _atomic_write_lines(queue_path, lines[1:])
        return first
