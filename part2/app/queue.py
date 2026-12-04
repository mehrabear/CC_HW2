"""Queue stored as one name per line — unlocked version (race condition demo)."""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

MAX_NAME_LENGTH = 40


def _validate_name(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError("name must be a string")
    if "\n" in name or "\r" in name:
        raise ValueError("name must not contain newlines")
    cleaned = name.strip()
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise ValueError("name must be between 1 and 40 characters")
    return cleaned


def _atomic_write_lines(queue_path: Path, lines: list[str]) -> None:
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
    cleaned = _validate_name(name)
    queue_path = Path(path)
    queue_path.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = []
    if queue_path.exists():
        lines = [
            line
            for line in queue_path.read_text(encoding="utf-8").splitlines()
            if line
        ]
    time.sleep(0.02)
    lines.append(cleaned)
    _atomic_write_lines(queue_path, lines)
    return len(lines)


def take(path: str | Path) -> str:
    queue_path = Path(path)
    if not queue_path.exists():
        raise LookupError("queue is empty")
    lines = [
        line
        for line in queue_path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    if not lines:
        raise LookupError("queue is empty")
    time.sleep(0.02)
    first = lines[0]
    _atomic_write_lines(queue_path, lines[1:])
    return first
