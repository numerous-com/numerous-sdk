"""
Collections client for managing collections, files, and documents.

This module defines a client protocol, which specifies all required methods needed to
manage collections, documents, and files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, BinaryIO, Protocol


if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime


@dataclass
class Tag:
    key: str
    value: str


@dataclass
class CollectionDocumentIdentifier:
    id: str
    key: str
    data: str | None = None
    tags: dict[str, str] | None = None
    created_at: datetime | None = field(default=None, compare=False)
    updated_at: datetime | None = field(default=None, compare=False)


@dataclass
class CollectionIdentifier:
    id: str
    key: str


@dataclass
class CollectionFileIdentifier:
    id: str
    key: str
    # Presigned GET, if known. GraphQLClient refreshes it in place on 403.
    download_url: str | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ByteSpan:
    """
    A span of bytes of a file object.

    Either ``[start, end)`` with ``end`` exclusive (``None`` reads to the end of
    the object), or the last ``suffix`` bytes.
    """

    start: int = 0
    end: int | None = None
    suffix: int | None = None

    def __post_init__(self) -> None:
        if self.suffix is not None:
            if self.suffix < 0 or self.start != 0 or self.end is not None:
                msg = f"Invalid suffix span: {self}"
                raise ValueError(msg)
            return
        if self.start < 0 or (self.end is not None and self.end <= self.start):
            msg = f"Invalid byte span: {self}"
            raise ValueError(msg)


@dataclass
class CollectionFileMetadata:
    size_bytes: int | None = None
    etag: str | None = None
    download_url: str | None = None


class Client(Protocol):
    def collection_reference(
        self, collection_key: str, parent_collection_id: str | None = None
    ) -> CollectionIdentifier: ...

    def collection_delete(self, collection_id: str) -> None: ...

    def collection_tags(self, collection_id: str) -> list[Tag]: ...

    def collection_collections(
        self, collection_key: str, end_cursor: str, tag: Tag | None
    ) -> tuple[list[CollectionIdentifier] | None, bool, str]: ...

    def collection_documents(  # noqa: PLR0913
        self,
        collection_id: str,
        end_cursor: str,
        tag: Tag | None,
        *,
        include_data: bool = False,
        include_tags: bool = False,
        fields: list[str] | None = None,
        exclude_fields: list[str] | None = None,
        order_by: str | None = None,
        keys: list[str] | None = None,
        tags: list[Tag] | None = None,
        page_size: int | None = None,
    ) -> tuple[list[CollectionDocumentIdentifier] | None, bool, str]: ...

    def collection_files(
        self,
        collection_id: str,
        end_cursor: str,
        tag: Tag | None,
        *,
        key_prefix: str | None = None,
    ) -> tuple[list[CollectionFileIdentifier], bool, str]: ...

    def collection_tag_add(self, collection_id: str, tag: Tag) -> None: ...

    def collection_tag_delete(self, collection_id: str, tag_key: str) -> None: ...

    def document_reference(
        self, collection_id: str, document_key: str
    ) -> CollectionDocumentIdentifier | None: ...

    def document_get(
        self,
        document_id: str,
        *,
        fields: list[str] | None = None,
        exclude_fields: list[str] | None = None,
    ) -> str | None: ...

    def document_timestamps(
        self, document_id: str
    ) -> tuple[datetime | None, datetime | None] | None: ...

    def document_exists(self, document_id: str) -> bool: ...

    def document_tags(self, document_id: str) -> dict[str, str] | None: ...

    def document_set(
        self, collection_id: str, document_key: str, document_data: str
    ) -> None: ...

    def document_patch(
        self, collection_id: str, document_key: str, patch_data: str
    ) -> CollectionDocumentIdentifier | None: ...

    def document_delete(self, document_id: str) -> None: ...

    def document_tag_add(self, document_id: str, tag: Tag) -> None: ...

    def document_tag_delete(self, document_id: str, tag_key: str) -> None: ...

    def file_reference(
        self, collection_id: str, file_key: str
    ) -> CollectionFileIdentifier | None: ...

    def file_lookup(
        self, collection_id: str, file_key: str
    ) -> CollectionFileIdentifier | None:
        """
        Find a file by key without creating it.

        Returns None if no file has the key. Raises ParentCollectionNotFoundError
        if the collection does not exist, and propagates any other failure.
        """

    def file_read_span(
        self, file: CollectionFileIdentifier, span: ByteSpan
    ) -> bytes | None:
        """
        Read a span of a file's object.

        Returns None if the file or its object does not exist, and b"" for a
        span past the end of the object. Raises on any other failure. Reading
        by the ID of a deleted file can also raise, so callers that cache IDs
        must look the key up again before trusting an error.
        """

    def file_tags(self, file_id: str) -> dict[str, str] | None: ...

    def file_delete(self, file_id: str) -> None: ...

    def file_tag_add(self, file_id: str, tag: Tag) -> None: ...

    def file_delete_tag(self, file_id: str, tag_key: str) -> None: ...

    def file_read_text(self, file_id: str) -> str: ...

    def file_read_bytes(self, file_id: str) -> bytes: ...

    def file_download_url(
        self, file_id: str, download_filename: str | None = None
    ) -> str | None: ...

    def file_metadata(self, file_id: str) -> CollectionFileMetadata | None: ...

    def file_read_range(
        self, file_id: str, start: int, end: int | None = None
    ) -> bytes: ...

    def file_range_reader(
        self,
        file_id: str,
        initial_url: str | None = None,
        etag: str | None = None,
    ) -> tuple[Callable[[int, int | None], bytes], Callable[[], None]]: ...

    def file_save(self, file_id: str, data: bytes | str) -> None: ...

    def file_open(self, file_id: str) -> BinaryIO: ...

    def file_exists(self, file_id: str) -> bool: ...
