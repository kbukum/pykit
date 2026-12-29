"""Upload size limits shared by storage backends."""

from __future__ import annotations

from typing import BinaryIO

from pykit_errors import InvalidInputError

DEFAULT_MAX_FILE_SIZE = 100 * 1024 * 1024
_CHUNK_SIZE = 1024 * 1024


def check_size(size: int, limit: int) -> None:
    """Raise ``InvalidInputError`` if ``size`` bytes exceed ``limit``."""
    if size > limit:
        raise InvalidInputError(f"upload exceeds {limit} bytes", field="data")


class LimitedReader:
    """Binary stream wrapper that fails once it yields more than ``limit`` bytes."""

    def __init__(self, stream: BinaryIO, limit: int) -> None:
        self._stream = stream
        self._limit = limit
        self._count = 0

    def read(self, size: int = -1) -> bytes:
        """Read at most ``size`` bytes, never more than one byte past the limit."""
        remaining = self._limit - self._count + 1
        chunk = self._stream.read(remaining if size < 0 else min(size, remaining))
        self._count += len(chunk)
        check_size(self._count, self._limit)
        return chunk

    def read_all(self) -> bytes:
        """Read to end of stream, within the limit."""
        return b"".join(iter(lambda: self.read(_CHUNK_SIZE), b""))
