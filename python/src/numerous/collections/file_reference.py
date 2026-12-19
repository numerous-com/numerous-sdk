"""Class for working with numerous files."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, BinaryIO

from numerous.collections._client import Tag
from numerous.collections.range_file import RangeFile


if TYPE_CHECKING:
    from io import TextIOWrapper

    from numerous.collections._client import Client

NO_FILE_ERROR_MSG = "File does not exist."


@dataclass
class FileReference:
    """Represents a file in a collection."""

    id: str
    key: str
    _client: Client

    @property
    def exists(self) -> bool:
        """
        Indicate whether the file exists.

        Returns:
            True if the file exists; False otherwise.

        """
        return self._client.file_exists(self.id)

    @property
    def tags(self) -> dict[str, str]:
        """
        Return the tags associated with the file.

        Returns:
            A dictionary of tag key-value pairs.

        """
        tags = self._client.file_tags(self.id)
        if tags is None:
            raise ValueError(NO_FILE_ERROR_MSG)
        return tags

    def read_text(self) -> str:
        """
        Read the file's content as text.

        Returns:
            The text content of the file.

        """
        return self._client.file_read_text(self.id)

    def read_bytes(self) -> bytes:
        """
        Read the file's content as bytes.

        Returns:
            The byte content of the file.

        """
        return self._client.file_read_bytes(self.id)

    @property
    def size_bytes(self) -> int | None:
        """
        Return the uploaded object's size in bytes, or None if unavailable.

        Returns:
            Size in bytes, or None if the file has no uploaded content or its
            size metadata is temporarily unavailable.

        """
        meta = self._client.file_metadata(self.id)
        return meta.size_bytes if meta is not None else None

    @property
    def etag(self) -> str | None:
        """
        Return the uploaded object's ETag, or None if unavailable.

        Returns:
            Opaque ETag string, or None if the file has no uploaded content or
            its metadata is temporarily unavailable.

        """
        meta = self._client.file_metadata(self.id)
        return meta.etag if meta is not None else None

    def presigned_url(self, download_filename: str | None = None) -> str | None:
        """
        Return a presigned download URL for this file, or None if unavailable.

        Args:
            download_filename: Optional attachment filename to set via
                ``Content-Disposition`` so browsers save direct downloads with a
                clean name instead of the internal storage UUID.

        Returns:
            A presigned download URL (or file URI in local mode), or None.

        """
        if download_filename is None:
            return self._client.file_download_url(self.id)
        return self._client.file_download_url(
            self.id, download_filename=download_filename
        )

    def read_range(self, start: int, end: int | None = None) -> bytes:
        """
        Read an inclusive byte range `[start, end]` from the file.

        Args:
            start: Starting byte offset (0-based, inclusive).
            end: Ending byte offset (inclusive). If omitted, reads to EOF.

        Returns:
            The requested byte slice.

        """
        return self._client.file_read_range(self.id, start, end)

    def open_range(self, *, size_bytes: int | None = None) -> RangeFile:
        """
        Open a seekable binary stream backed by HTTP ``Range`` reads.

        Resolves ``size_bytes`` (and reuses a single presigned URL with HTTP
        keep-alive when backed by the platform GraphQL client) so libraries like
        ``pyarrow.parquet.ParquetFile`` and Zarr readers can read footers and
        slices without issuing ``HEAD`` requests or downloading the whole file.

        Args:
            size_bytes: Optional known size in bytes to skip metadata lookup.

        Returns:
            A seekable ``RangeFile`` context manager.

        """
        etag: str | None = None
        download_url: str | None = None
        if size_bytes is None:
            meta = self._client.file_metadata(self.id)
            if meta is not None:
                size_bytes = meta.size_bytes
                etag = meta.etag
                download_url = meta.download_url

        if size_bytes is None:
            msg = (
                f"File {self.key!r} has no uploaded content or its size metadata is "
                "temporarily unavailable; retry if already uploaded."
            )
            raise FileNotFoundError(msg)

        read_range_fn, close_fn = self._client.file_range_reader(
            self.id, download_url, etag
        )
        return RangeFile(
            self,
            size_bytes=size_bytes,
            etag=etag,
            read_range_fn=read_range_fn,
            close_fn=close_fn,
        )

    def open(self) -> BinaryIO:
        """
        Open the file for reading in binary mode.

        Returns:
            A binary file-like object for reading the file.

        """
        return self._client.file_open(self.id)

    def save(self, data: bytes | str) -> None:
        """
        Upload and saves data to the file on the server.

        Args:
            data: The content to save to the file, either as bytes or string.

        """
        self._client.file_save(self.id, data)

    def save_file(self, data: TextIOWrapper) -> None:
        """
        Upload and saves a text file to the server.

        Args:
            data: A file-like object containing the text content to upload.

        """
        self._client.file_save(self.id, data.read())

    def delete(self) -> None:
        """Delete the file from the server."""
        self._client.file_delete(self.id)

    def tag(self, key: str, value: str) -> None:
        """
        Add a tag to the file.

        Args:
            key: The tag key.
            value: The tag value.

        """
        self._client.file_tag_add(self.id, Tag(key=key, value=value))

    def tag_delete(self, tag_key: str) -> None:
        """
        Delete a tag from the file.

        Args:
            tag_key: The key of the tag to delete.

        Raises:
            ValueError: If the file does not exist.

        """
        self._client.file_delete_tag(self.id, tag_key)
