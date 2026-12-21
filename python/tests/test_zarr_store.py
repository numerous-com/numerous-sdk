# ruff: noqa: D102
from __future__ import annotations

import pickle
import threading
import uuid
from typing import TYPE_CHECKING, Any

import pytest


pytest.importorskip("zarr", minversion="3.1.3")

import numpy as np  # noqa: E402
import zarr  # noqa: E402
from zarr.core.buffer import cpu  # noqa: E402
from zarr.testing.store import StoreTests  # noqa: E402

from numerous._client.exceptions import (  # noqa: E402
    APIAccessTokenMissingError,
    OrganizationIDMissingError,
)
from numerous._client.fs_client import FileSystemClient  # noqa: E402
from numerous.collections import CollectionReference  # noqa: E402
from numerous.collections import _get_client as get_client_module  # noqa: E402
from numerous.collections._client import (  # noqa: E402
    ByteSpan,
    CollectionFileIdentifier,
    CollectionFileMetadata,
    Tag,
)
from numerous.collections.zarr_store import CollectionZarrStore  # noqa: E402


if TYPE_CHECKING:
    from pathlib import Path

    from zarr.core.buffer import Buffer

    from numerous.collections._client import Client


def _fs_collection(tmp_path: Path, key: str = "zarr") -> CollectionReference:
    client = FileSystemClient(tmp_path)
    ref = client.collection_reference(key)
    return CollectionReference(ref.id, ref.key, client)


def _backend(store: CollectionZarrStore, key: str) -> tuple[Client, str, str]:
    full_key = f"{store.prefix}/{key}" if store.prefix else key
    return store._api(), store._collection_id, full_key  # noqa: SLF001


class TestCollectionZarrStore(StoreTests[CollectionZarrStore, cpu.Buffer]):  # type: ignore[type-arg]
    store_cls = CollectionZarrStore
    buffer_cls = cpu.Buffer

    @pytest.fixture(params=["", "p"])
    def store_kwargs(self, request: pytest.FixtureRequest, tmp_path: Path) -> Any:  # noqa: ANN401
        return {"collection": _fs_collection(tmp_path), "prefix": request.param}

    async def set(self, store: CollectionZarrStore, key: str, value: Buffer) -> None:
        client, collection_id, full_key = _backend(store, key)
        ident = client.file_reference(collection_id, full_key)
        assert ident is not None
        client.file_save(ident.id, value.to_bytes())

    async def get(self, store: CollectionZarrStore, key: str) -> Buffer:
        client, collection_id, full_key = _backend(store, key)
        ident = client.file_lookup(collection_id, full_key)
        assert ident is not None
        data = client.file_read_span(ident, ByteSpan())
        assert data is not None
        return self.buffer_cls.from_bytes(data)

    def test_store_repr(self, store: CollectionZarrStore) -> None:
        assert repr(store) == (
            f"CollectionZarrStore(collection='zarr', prefix='{store.prefix}')"
        )

    def test_store_supports_writes(self, store: CollectionZarrStore) -> None:
        assert store.supports_writes

    def test_store_supports_listing(self, store: CollectionZarrStore) -> None:
        assert store.supports_listing


class _MemoryClient:
    """
    In-memory collection file client with platform semantics.

    Recreating a deleted key gives a new file ID, saving to an unknown ID does
    nothing, and a record without saved content reads as missing. Reading by
    the ID of a deleted file raises, as the platform's by-ID URL refresh does,
    unless ``deleted_reads_missing`` is set, as on the local file system.
    """

    def __init__(self) -> None:
        self.records: dict[str, str] = {}
        self.objects: dict[str, bytes] = {}
        self.spans: list[tuple[str, ByteSpan]] = []
        self.calls: list[str] = []
        self.fail_reads = False
        self.deleted_reads_missing = False
        self._lock = threading.Lock()

    def _key_of(self, file_id: str) -> str | None:
        return next((k for k, i in self.records.items() if i == file_id), None)

    def file_reference(
        self,
        collection_id: str,  # noqa: ARG002
        file_key: str,
    ) -> CollectionFileIdentifier:
        with self._lock:
            self.calls.append(f"file_reference:{file_key}")
            file_id = self.records.setdefault(file_key, str(uuid.uuid4()))
        return CollectionFileIdentifier(file_id, file_key)

    def file_lookup(
        self,
        collection_id: str,  # noqa: ARG002
        file_key: str,
    ) -> CollectionFileIdentifier | None:
        with self._lock:
            self.calls.append(f"file_lookup:{file_key}")
            file_id = self.records.get(file_key)
        return None if file_id is None else CollectionFileIdentifier(file_id, file_key)

    def file_read_span(
        self, file: CollectionFileIdentifier, span: ByteSpan
    ) -> bytes | None:
        with self._lock:
            self.spans.append((file.key, span))
            if self.fail_reads:
                msg = "simulated transport failure"
                raise OSError(msg)
            if self._key_of(file.id) is None and not self.deleted_reads_missing:
                msg = "access denied"
                raise RuntimeError(msg)
            data = self.objects.get(file.id)
        if data is None:
            return None
        if span.suffix is not None:
            return data[max(0, len(data) - span.suffix) :]
        return data[span.start : span.end]

    def file_save(self, file_id: str, data: bytes | str) -> None:
        with self._lock:
            if self._key_of(file_id) is not None:
                self.objects[file_id] = (
                    data if isinstance(data, bytes) else data.encode()
                )

    def file_delete(self, file_id: str) -> None:
        with self._lock:
            key = self._key_of(file_id)
            if key is not None:
                del self.records[key]
            self.objects.pop(file_id, None)

    def file_metadata(self, file_id: str) -> CollectionFileMetadata | None:
        with self._lock:
            self.calls.append(f"file_metadata:{file_id}")
            if self._key_of(file_id) is None:
                return None
            data = self.objects.get(file_id)
        return CollectionFileMetadata(size_bytes=None if data is None else len(data))

    def collection_files(
        self,
        collection_id: str,  # noqa: ARG002
        end_cursor: str,  # noqa: ARG002
        tag: Tag | None,  # noqa: ARG002
        *,
        key_prefix: str | None = None,
    ) -> tuple[list[CollectionFileIdentifier], bool, str]:
        with self._lock:
            files = [
                CollectionFileIdentifier(i, k)
                for k, i in sorted(self.records.items())
                if k.startswith(key_prefix or "")
            ]
        return files, False, ""


@pytest.fixture
def memory_client() -> _MemoryClient:
    return _MemoryClient()


@pytest.fixture
def memory_collection(memory_client: _MemoryClient) -> CollectionReference:
    return CollectionReference("run-42", "run-42", memory_client)  # type: ignore[arg-type]


def _write_sharded_block(
    store: CollectionZarrStore, index_location: str = "end"
) -> np.ndarray[Any, Any]:
    arr = zarr.create_array(
        store,
        name="temperature",
        shape=(16, 16),
        chunks=(4, 4),
        shards={"shape": (8, 8), "index_location": index_location},
        dtype="float32",
        fill_value=float("nan"),
    )
    block = np.reshape(np.arange(64, dtype="float32"), (8, 8))
    arr[0:8, 0:8] = block
    return block


@pytest.mark.parametrize("index_location", ["end", "start"])
def test_partial_read_never_fetches_whole_shard(
    memory_client: _MemoryClient,
    memory_collection: CollectionReference,
    index_location: str,
) -> None:
    store = CollectionZarrStore(memory_collection)
    block = _write_sharded_block(store, index_location)
    shard_key = "temperature/c/0/0"
    assert shard_key in memory_client.records
    assert [k for k, _ in memory_client.spans if k == shard_key] == []

    memory_client.spans.clear()
    reader = zarr.open_array(
        CollectionZarrStore(memory_collection, read_only=True),
        path="temperature",
        mode="r",
    )
    np.testing.assert_array_equal(reader[1:3, 1:3], block[1:3, 1:3])

    shard_spans = [s for k, s in memory_client.spans if k == shard_key]
    assert ByteSpan() not in shard_spans
    assert len(shard_spans) == 2  # noqa: PLR2004
    index_span, chunk_span = shard_spans
    if index_location == "end":
        assert index_span.suffix is not None
    else:
        assert index_span.start == 0
        assert index_span.end is not None
    assert chunk_span.suffix is None
    assert chunk_span.end is not None


def test_reading_unwritten_region_returns_fill_and_creates_nothing(
    memory_client: _MemoryClient, memory_collection: CollectionReference
) -> None:
    store = CollectionZarrStore(memory_collection)
    _write_sharded_block(store)
    records_before = dict(memory_client.records)
    memory_client.calls.clear()

    reader = zarr.open_array(
        CollectionZarrStore(memory_collection, read_only=True),
        path="temperature",
        mode="r",
    )

    assert np.isnan(reader[8:16, 8:16]).all()
    assert "file_lookup:temperature/c/1/1" in memory_client.calls
    assert not [c for c in memory_client.calls if c.startswith("file_reference")]
    assert memory_client.records == records_before


@pytest.mark.parametrize("deleted_reads_missing", [False, True])
@pytest.mark.parametrize("read_first", [True, False])
async def test_read_after_key_recreated_with_new_id(
    memory_client: _MemoryClient,
    memory_collection: CollectionReference,
    deleted_reads_missing: bool,  # noqa: FBT001
    read_first: bool,  # noqa: FBT001
) -> None:
    memory_client.deleted_reads_missing = deleted_reads_missing
    store = CollectionZarrStore(memory_collection)
    proto = cpu.buffer_prototype
    await store.set("k", cpu.Buffer.from_bytes(b"old"))
    if read_first:
        old = await store.get("k", proto)
        assert old is not None
        assert old.to_bytes() == b"old"

    old_id = memory_client.records["k"]
    memory_client.file_delete(old_id)
    new = memory_client.file_reference("run-42", "k")
    memory_client.file_save(new.id, b"new")
    assert new.id != old_id

    for _ in range(2):
        observed = await store.get("k", proto)
        assert observed is not None
        assert observed.to_bytes() == b"new"


@pytest.mark.parametrize("deleted_reads_missing", [False, True])
async def test_read_after_key_deleted_is_missing(
    memory_client: _MemoryClient,
    memory_collection: CollectionReference,
    deleted_reads_missing: bool,  # noqa: FBT001
) -> None:
    memory_client.deleted_reads_missing = deleted_reads_missing
    store = CollectionZarrStore(memory_collection)
    await store.set("k", cpu.Buffer.from_bytes(b"old"))
    assert await store.get("k", cpu.buffer_prototype) is not None

    memory_client.file_delete(memory_client.records["k"])

    assert await store.get("k", cpu.buffer_prototype) is None
    assert not await store.exists("k")


async def test_write_after_key_recreated_reaches_the_live_record(
    memory_client: _MemoryClient, memory_collection: CollectionReference
) -> None:
    store = CollectionZarrStore(memory_collection)
    await store.set("k", cpu.Buffer.from_bytes(b"v1"))
    assert await store.exists("k")

    memory_client.file_delete(memory_client.records["k"])
    memory_client.file_reference("run-42", "k")
    await store.set("k", cpu.Buffer.from_bytes(b"v2"))

    assert memory_client.objects[memory_client.records["k"]] == b"v2"


async def test_record_without_content_does_not_exist(
    memory_client: _MemoryClient, memory_collection: CollectionReference
) -> None:
    store = CollectionZarrStore(memory_collection)
    memory_client.file_reference("run-42", "zarr.json")

    assert not await store.exists("zarr.json")
    assert await store.get("zarr.json", cpu.buffer_prototype) is None
    with pytest.raises(FileNotFoundError):
        await store.getsize("zarr.json")


async def test_getsize_does_not_read_the_object(
    memory_client: _MemoryClient, memory_collection: CollectionReference
) -> None:
    store = CollectionZarrStore(memory_collection)
    await store.set("c/0", cpu.Buffer.from_bytes(b"12345"))
    memory_client.spans.clear()

    assert await store.getsize("c/0") == 5  # noqa: PLR2004
    assert memory_client.spans == []


@pytest.mark.parametrize("warm_cache", [False, True])
def test_read_errors_raise_instead_of_becoming_fill_values(
    memory_client: _MemoryClient,
    memory_collection: CollectionReference,
    warm_cache: bool,  # noqa: FBT001
) -> None:
    store = CollectionZarrStore(memory_collection)
    block = _write_sharded_block(store)
    reader = zarr.open_array(store, path="temperature", mode="r")
    if warm_cache:
        np.testing.assert_array_equal(reader[0:2, 0:2], block[0:2, 0:2])

    memory_client.fail_reads = True
    with pytest.raises(OSError, match="simulated transport failure"):
        reader[0:2, 0:2]


async def test_prefixed_stores_are_isolated(tmp_path: Path) -> None:
    col = _fs_collection(tmp_path)
    a = CollectionZarrStore(col, prefix="a")
    a2 = CollectionZarrStore(col, prefix="/a2/")
    assert a2.prefix == "a2"
    buf = cpu.Buffer.from_bytes(b"x")
    for store in (a, a2):
        await store.set("zarr.json", buf)
        await store.set("g/c/0", buf)

    assert sorted([k async for k in a.list()]) == ["g/c/0", "zarr.json"]
    assert sorted([k async for k in a.list_dir("")]) == ["g", "zarr.json"]
    assert sorted([k async for k in a2.list_prefix("g/")]) == ["g/c/0"]

    await a.delete_dir("")

    assert [k async for k in a.list()] == []
    assert sorted([k async for k in a2.list()]) == ["g/c/0", "zarr.json"]
    files = col.files()
    assert sorted(f.key for f in files) == ["a2/g/c/0", "a2/zarr.json"]


def test_store_equality_ignores_read_only_and_client(tmp_path: Path) -> None:
    col = _fs_collection(tmp_path)
    other = _fs_collection(tmp_path, "other")

    assert CollectionZarrStore(col) == CollectionZarrStore(col, read_only=True)
    assert CollectionZarrStore(col, prefix="p") == CollectionZarrStore(col, prefix="p/")
    assert CollectionZarrStore(col) != CollectionZarrStore(col, prefix="p")
    assert CollectionZarrStore(col) != CollectionZarrStore(other)


async def test_unpickled_store_resolves_client_from_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NUMEROUS_COLLECTIONS_BASE_PATH", str(tmp_path))
    monkeypatch.delenv("NUMEROUS_API_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("NUMEROUS_ORGANIZATION_ID", raising=False)
    monkeypatch.setattr(get_client_module, "_client", None)
    store = CollectionZarrStore(_fs_collection(tmp_path), prefix="p", read_only=True)
    writer = store.with_read_only(read_only=False)
    await writer.set("c/0", cpu.Buffer.from_bytes(b"\x01\x02"))

    restored: CollectionZarrStore = pickle.loads(pickle.dumps(store))  # noqa: S301

    assert restored == store
    assert restored.read_only
    observed = await restored.get("c/0", cpu.buffer_prototype)
    assert observed is not None
    assert observed.to_bytes() == b"\x01\x02"


async def test_unpickled_platform_store_without_credentials_raises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    memory_collection: CollectionReference,
) -> None:
    local = tmp_path / "local"
    monkeypatch.setenv("NUMEROUS_COLLECTIONS_BASE_PATH", str(local))
    monkeypatch.delenv("NUMEROUS_API_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("NUMEROUS_ORGANIZATION_ID", raising=False)
    monkeypatch.setattr(get_client_module, "_client", None)
    store = CollectionZarrStore(memory_collection)

    restored: CollectionZarrStore = pickle.loads(pickle.dumps(store))  # noqa: S301

    with pytest.raises((APIAccessTokenMissingError, OrganizationIDMissingError)):
        await restored.set("c/0", cpu.Buffer.from_bytes(b"x"))
    assert not list(local.rglob("*.file.*"))


def test_xarray_round_trip_with_consolidated_metadata(tmp_path: Path) -> None:
    xr = pytest.importorskip("xarray")
    col = _fs_collection(tmp_path)
    ds = xr.Dataset(
        {"t": (("time", "x"), np.reshape(np.arange(12, dtype="float64"), (3, 4)))},
        coords={"time": [0, 1, 2], "x": [10, 20, 30, 40]},
    )

    with pytest.warns(match="[Cc]onsolidated metadata"):
        ds.to_zarr(CollectionZarrStore(col), mode="w", consolidated=True)
        loaded = xr.open_zarr(
            CollectionZarrStore(col, read_only=True), consolidated=True
        ).load()

    xr.testing.assert_identical(loaded, ds)
