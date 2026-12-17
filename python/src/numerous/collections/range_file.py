"""Seekable binary stream over HTTP Range reads for Collection files."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Callable


if TYPE_CHECKING:
    from _typeshed import WriteableBuffer

    from numerous.collections.file_reference import FileReference


class RangeFile(io.RawIOBase):
    """
    Seekable, read-only binary stream backed by inclusive byte-range reads.

    Designed for random-access columnar and array readers (such as
    ``pyarrow.parquet.ParquetFile`` and Zarr v3 sharded stores) so they can
    seek to footers and read individual column chunks or shards via S3 HTTP
    ``Range`` GETs without issuing ``HEAD`` requests or downloading the whole
    file.
    """

    def __init__(
        self,
        file_ref: FileReference,
        *,
        size_bytes: int | None = None,
        etag: str | None = None,
        read_range_fn: Callable[[int, int | None], bytes] | None = None,
        close_fn: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._close_fn = close_fn
        resolved_size = size_bytes
        resolved_etag = etag
        if resolved_size is None:
            resolved_size = file_ref.size_bytes
        if resolved_size is None:
            msg = f"File {file_ref.key!r} does not exist or has no uploaded content."
            raise FileNotFoundError(msg)
        if resolved_size < 0:
            msg = f"size_bytes must be >= 0, got {resolved_size}"
            raise ValueError(msg)

        self._file = file_ref
        self._size = resolved_size
        self._etag = resolved_etag
        self._pos = 0
        self._read_range = read_range_fn or file_ref.read_range

    @property
    def size_bytes(self) -> int:
        """Total size of the underlying file in bytes."""
        return self._size

    @property
    def etag(self) -> str | None:
        """Opaque object ETag if known when the handle was opened."""
        return self._etag

    def readable(self) -> bool:
        """Return True because the stream supports reading."""
        return True

    def seekable(self) -> bool:
        """Return True because the stream supports random-access seeking."""
        return True

    def writable(self) -> bool:
        """Return False because the stream is read-only."""
        return False

    def tell(self) -> int:
        """Return the current byte offset within the file."""
        self._check_open()
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        """Move the stream position and return the new absolute byte offset."""
        self._check_open()
        if whence == io.SEEK_SET:
            new_pos = offset
        elif whence == io.SEEK_CUR:
            new_pos = self._pos + offset
        elif whence == io.SEEK_END:
            new_pos = self._size + offset
        else:
            msg = f"Invalid whence value: {whence}"
            raise ValueError(msg)

        if new_pos < 0:
            msg = f"Negative seek position: {new_pos}"
            raise ValueError(msg)

        self._pos = new_pos
        return self._pos

    def read(self, size: int | None = -1) -> bytes:
        """Read up to ``size`` bytes (or to EOF if negative/None) via a Range read."""
        self._check_open()
        if size == 0 or self._pos >= self._size:
            return b""

        if size is None or size < 0:
            end = self._size - 1
        else:
            end = min(self._pos + size - 1, self._size - 1)

        data = self._read_range(self._pos, end)
        self._pos += len(data)
        return data

    def readinto(self, b: WriteableBuffer) -> int:
        """Read bytes into a pre-allocated writable buffer and return bytes read."""
        self._check_open()
        view = memoryview(b).cast("B")
        if len(view) == 0:
            return 0
        data = self.read(len(view))
        count = len(data)
        view[:count] = data
        return count

    def close(self) -> None:
        """Close the stream and release any underlying HTTP session."""
        if not self.closed:
            try:
                if self._close_fn is not None:
                    self._close_fn()
            finally:
                super().close()

    def _check_open(self) -> None:
        if self.closed:
            msg = "I/O operation on closed file."
            raise ValueError(msg)
