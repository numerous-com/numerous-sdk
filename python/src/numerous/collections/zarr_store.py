"""
A Zarr v3 store backed by the files of a collection.

Requires the ``zarr`` extra, which needs Python 3.11 or later::

    pip install 'numerous[zarr]'
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any


try:
    from zarr.abc.store import (
        OffsetByteRequest,
        RangeByteRequest,
        Store,
        SuffixByteRequest,
    )
except ImportError as exc:
    msg = (
        "CollectionZarrStore requires zarr>=3.1.3 on Python >= 3.11: "
        "pip install 'numerous[zarr]'"
    )
    raise ImportError(msg) from exc

from numerous._client.fs_client import FileSystemClient
from numerous.collections._client import ByteSpan
from numerous.collections.collection_reference import CollectionReference
from numerous.collections.exceptions import ParentCollectionNotFoundError


if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterable

    from zarr.abc.store import ByteRequest
    from zarr.core.buffer import Buffer, BufferPrototype

    from numerous.collections._client import Client, CollectionFileIdentifier


_MAX_CONCURRENT_REQUESTS = 16


class CollectionZarrStore(Store):
    """
    A Zarr v3 store that keeps each Zarr key as a file in a collection.

    Reads fetch only the byte ranges Zarr asks for, so slicing a sharded array
    downloads each shard's index and the chunks the slice touches.
    Reads never create files: a key with no file, or a file with no uploaded
    content, reads as missing and Zarr fills it with the array's fill value.
    Any other failure raises.

    Dedicate a collection, or a key prefix in one, to each store: clearing the
    store deletes every file under its prefix.

    Args:
        collection: The collection that holds the files.
        prefix: An optional key prefix for every file of the store.
        read_only: Whether to refuse writes and deletes.

    Examples:
        >>> import zarr
        >>> from numerous.collections import collection
        >>> from numerous.collections.zarr_store import CollectionZarrStore
        >>> run = collection("simulations").collection("run-42")
        >>> store = CollectionZarrStore(run)
        >>> arr = zarr.create_array(
        ...     store, name="temperature", shape=(8760, 512, 512),
        ...     chunks=(24, 128, 128), shards=(720, 512, 512), dtype="float32",
        ... )

    """

    supports_writes: bool = True
    supports_deletes: bool = True
    supports_listing: bool = True

    def __init__(
        self,
        collection: CollectionReference,
        *,
        prefix: str = "",
        read_only: bool = False,
    ) -> None:
        super().__init__(read_only=read_only)
        self._collection_id = collection.id
        self._collection_key = collection.key
        self._client: Client | None = collection._client  # noqa: SLF001
        self._local = isinstance(self._client, FileSystemClient)
        self._prefix = prefix.strip("/")
        self._init_state()

    def _init_state(self) -> None:
        # Hits only: a miss must stay visible to a writer that creates it later.
        self._entries: dict[str, CollectionFileIdentifier] = {}
        self._sem: asyncio.Semaphore | None = None
        self._sem_loop: asyncio.AbstractEventLoop | None = None

    @property
    def prefix(self) -> str:
        """The key prefix of the store's files, without slashes at either end."""
        return self._prefix

    def _api(self) -> Client:
        if self._client is None:
            from numerous.collections._get_client import get_client

            client = get_client()
            if not self._local and isinstance(client, FileSystemClient):
                # Without credentials, get_client falls back to local files; a
                # platform store must fail instead of writing there.
                from numerous._client.factory import graphql_client_from_env

                client = graphql_client_from_env()
            self._client = client
        return self._client

    def _semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._sem is None or self._sem_loop is not loop:
            self._sem = asyncio.Semaphore(_MAX_CONCURRENT_REQUESTS)
            self._sem_loop = loop
        return self._sem

    def _full_key(self, key: str) -> str:
        return f"{self._prefix}/{key}" if self._prefix else key

    def _relative_key(self, full_key: str) -> str:
        return full_key[len(self._prefix) + 1 :] if self._prefix else full_key

    def __eq__(self, other: object) -> bool:
        """Compare by collection and prefix, ignoring read-only mode."""
        return (
            isinstance(other, CollectionZarrStore)
            and self._collection_id == other._collection_id
            and self._prefix == other._prefix
        )

    def __repr__(self) -> str:
        """Return the collection key and prefix of the store."""
        return (
            f"CollectionZarrStore(collection={self._collection_key!r}, "
            f"prefix={self._prefix!r})"
        )

    def __getstate__(self) -> dict[str, Any]:
        """Pickle without the client, which is resolved again on first use."""
        return {
            "collection_id": self._collection_id,
            "collection_key": self._collection_key,
            "prefix": self._prefix,
            "read_only": self._read_only,
            "local": self._local,
        }

    def __setstate__(self, state: dict[str, Any]) -> None:
        """Restore a pickled store, with no client and an empty cache."""
        self._collection_id = state["collection_id"]
        self._collection_key = state["collection_key"]
        self._prefix = state["prefix"]
        self._read_only = state["read_only"]
        self._local = state["local"]
        self._is_open = False
        self._client = None
        self._init_state()

    def with_read_only(self, read_only: bool = False) -> CollectionZarrStore:  # noqa: FBT001, FBT002
        """Return an unopened store of the same files with the given mode."""
        collection = CollectionReference(
            self._collection_id, self._collection_key, self._api()
        )
        return type(self)(collection, prefix=self._prefix, read_only=read_only)

    async def _lookup(self, full_key: str) -> CollectionFileIdentifier | None:
        return await asyncio.to_thread(
            self._api().file_lookup, self._collection_id, full_key
        )

    async def _read_span(
        self, file: CollectionFileIdentifier, span: ByteSpan
    ) -> bytes | None:
        return await asyncio.to_thread(self._api().file_read_span, file, span)

    async def _read(self, full_key: str, span: ByteSpan) -> bytes | None:
        cached = self._entries.get(full_key)
        if cached is not None:
            # The file may have been deleted, and maybe created again with a new
            # ID: reading by a deleted ID gives None or an error, depending on the
            # client. Either way, look the key up again, where real errors raise.
            try:
                data = await self._read_span(cached, span)
            except Exception:  # noqa: BLE001
                data = None
            if data is not None:
                return data
            if self._entries.get(full_key) is cached:
                del self._entries[full_key]

        entry = await self._lookup(full_key)
        if entry is None:
            return None
        data = await self._read_span(entry, span)
        if data is not None:
            self._entries[full_key] = entry
        return data

    async def get(
        self,
        key: str,
        prototype: BufferPrototype,
        byte_range: ByteRequest | None = None,
    ) -> Buffer | None:
        """Read a key, or a byte range of it, or return None if it is missing."""
        await self._ensure_open()
        data = await self._read(self._full_key(key), _byte_span(byte_range))
        if data is None:
            return None
        return prototype.buffer.from_bytes(data)

    async def get_partial_values(
        self,
        prototype: BufferPrototype,
        key_ranges: Iterable[tuple[str, ByteRequest | None]],
    ) -> list[Buffer | None]:
        """Read byte ranges of keys concurrently, in the order given."""
        sem = self._semaphore()

        async def get_one(key: str, byte_range: ByteRequest | None) -> Buffer | None:
            async with sem:
                return await self.get(key, prototype, byte_range)

        return list(await asyncio.gather(*(get_one(k, r) for k, r in key_ranges)))

    async def exists(self, key: str) -> bool:
        """Return whether a key has a file with uploaded content."""
        return await self._read(self._full_key(key), ByteSpan(0, 1)) is not None

    async def set(self, key: str, value: Buffer) -> None:
        """Write a key, creating its file if needed."""
        self._check_writable()
        await self._ensure_open()
        full_key = self._full_key(key)
        # Not from the cache: saving to the ID of a deleted file does nothing.
        entry = await asyncio.to_thread(
            self._api().file_reference, self._collection_id, full_key
        )
        if entry is None:
            raise ParentCollectionNotFoundError(collection_id=self._collection_id)
        await asyncio.to_thread(self._api().file_save, entry.id, value.to_bytes())
        self._entries.pop(full_key, None)

    async def delete(self, key: str) -> None:
        """Delete a key's file. Deleting a missing key does nothing."""
        self._check_writable()
        full_key = self._full_key(key)
        self._entries.pop(full_key, None)
        entry = await self._lookup(full_key)
        if entry is not None:
            await asyncio.to_thread(self._api().file_delete, entry.id)

    async def delete_dir(self, prefix: str) -> None:
        """Delete every key under a prefix, concurrently."""
        self._check_writable()
        if prefix and not prefix.endswith("/"):
            prefix += "/"
        files = [f async for f in self._list_files(prefix)]
        sem = self._semaphore()

        async def delete_one(file: CollectionFileIdentifier) -> None:
            async with sem:
                self._entries.pop(file.key, None)
                await asyncio.to_thread(self._api().file_delete, file.id)

        await asyncio.gather(*(delete_one(f) for f in files))

    async def _list_files(self, prefix: str) -> AsyncIterator[CollectionFileIdentifier]:
        key_prefix = self._full_key(prefix)
        end_cursor = ""
        has_next_page = True
        while has_next_page:
            files, has_next_page, end_cursor = await asyncio.to_thread(
                self._api().collection_files,
                self._collection_id,
                end_cursor,
                None,
                key_prefix=key_prefix,
            )
            for file in files:
                yield file

    async def list(self) -> AsyncIterator[str]:
        """Yield every key of the store."""
        async for file in self._list_files(""):
            yield self._relative_key(file.key)

    async def list_prefix(self, prefix: str) -> AsyncIterator[str]:
        """Yield every key that starts with the prefix."""
        async for file in self._list_files(prefix):
            yield self._relative_key(file.key)

    async def list_dir(self, prefix: str) -> AsyncIterator[str]:
        """Yield the distinct first path segments of the keys under a prefix."""
        prefix = prefix.rstrip("/")
        dir_prefix = f"{prefix}/" if prefix else ""
        seen: set[str] = set()
        async for key in self.list_prefix(dir_prefix):
            child = key[len(dir_prefix) :].split("/", 1)[0]
            if child and child not in seen:
                seen.add(child)
                yield child

    async def getsize(self, key: str) -> int:
        """Return the size of a key's content in bytes, without reading it."""
        entry = await self._lookup(self._full_key(key))
        metadata = (
            None
            if entry is None
            else await asyncio.to_thread(self._api().file_metadata, entry.id)
        )
        if metadata is None or metadata.size_bytes is None:
            raise FileNotFoundError(key)
        return metadata.size_bytes


def _byte_span(byte_range: ByteRequest | None) -> ByteSpan:
    if byte_range is None:
        return ByteSpan()
    if isinstance(byte_range, RangeByteRequest):
        return ByteSpan(byte_range.start, byte_range.end)
    if isinstance(byte_range, OffsetByteRequest):
        return ByteSpan(byte_range.offset)
    if isinstance(byte_range, SuffixByteRequest):
        return ByteSpan(suffix=byte_range.suffix)
    msg = f"Unexpected byte_range, got {byte_range}."
    raise TypeError(msg)
