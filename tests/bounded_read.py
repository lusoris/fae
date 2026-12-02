# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Bounded UTF-8 file read helper with an explicit deadline and byte ceiling."""

from __future__ import annotations

import os
import pathlib
import threading

DEFAULT_DEADLINE_S = 10.0
DEFAULT_MAX_BYTES = 1024 * 1024


def read_text_within(
    path: pathlib.Path,
    deadline_s: float = DEFAULT_DEADLINE_S,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> str:
    """Return the UTF-8 text of `path`, read within `deadline_s` seconds and at most `max_bytes` bytes."""
    if max_bytes < 0:
        raise ValueError(f"max_bytes must be non-negative, got {max_bytes}")
    result: dict[str, bytes] = {}
    errors: list[OSError] = []

    def read() -> None:
        try:
            with path.open("rb") as handle:
                result["data"] = handle.read(max_bytes + 1)
        except OSError as error:
            errors.append(error)

    reader = threading.Thread(target=read, name=f"read {path.name}", daemon=True)
    reader.start()
    reader.join(deadline_s)
    if reader.is_alive():
        raise TimeoutError(f"{path.name}: read did not finish within {deadline_s} s")
    if errors:
        raise errors[0]
    data = result["data"]
    if len(data) > max_bytes:
        raise ValueError(f"{path.name}: more than {max_bytes} bytes")
    return data.decode("utf-8")


def drain_fifo_reader(pipe: pathlib.Path) -> None:
    """Open `pipe` non-blockingly for write and close it so a timed-out FIFO reader thread can exit."""
    try:
        os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
    except OSError:
        pass
