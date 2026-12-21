from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from numerous._client.fs_client import FileSystemClient
from numerous._client.graphql.client import Client as GQLClient
from numerous._client.graphql.collection_file import CollectionFile
from numerous._client.graphql.collection_file_by_key import CollectionFileByKey
from numerous._client.graphql.collection_files import CollectionFiles
from numerous._client.graphql.collection_files_by_key_prefix import (
    CollectionFilesByKeyPrefix,
)
from numerous._client.graphql.input_types import TagInput
from numerous._client.graphql_client import GraphQLClient
from numerous.collections import CollectionReference
from numerous.collections._client import ByteSpan, CollectionFileIdentifier, Tag
from numerous.collections.exceptions import ParentCollectionNotFoundError


if TYPE_CHECKING:
    from pathlib import Path


ORGANIZATION_ID = "org-1"
COLLECTION_ID = "col-1"
TOKEN = "token"  # noqa: S105
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
PAYLOAD = b"0123456789"
KEY_PREFIX_PAGE_SIZE = 500


def _fs_collection(tmp_path: Path) -> tuple[FileSystemClient, CollectionReference]:
    client = FileSystemClient(tmp_path)
    ref = client.collection_reference("runs")
    return client, CollectionReference(ref.id, ref.key, client)


def _fs_snapshot(base: Path) -> set[str]:
    return {str(p.relative_to(base)) for p in base.rglob("*")}


def test_fs_file_lookup_finds_existing_key(tmp_path: Path) -> None:
    client, col = _fs_collection(tmp_path)
    created = col.file("temperature/zarr.json")

    found = client.file_lookup(col.id, "temperature/zarr.json")

    assert found == CollectionFileIdentifier(id=created.id, key=created.key)


def test_fs_file_lookup_missing_key_returns_none_and_writes_nothing(
    tmp_path: Path,
) -> None:
    client, col = _fs_collection(tmp_path)
    col.file("existing").save(PAYLOAD)
    before = _fs_snapshot(tmp_path)

    assert client.file_lookup(col.id, "temperature/c/0/0") is None

    assert _fs_snapshot(tmp_path) == before


def test_fs_file_lookup_missing_collection_raises(tmp_path: Path) -> None:
    client = FileSystemClient(tmp_path)

    with pytest.raises(ParentCollectionNotFoundError):
        client.file_lookup("no-such-collection", "zarr.json")


def test_fs_file_lookup_finds_legacy_escaped_file(tmp_path: Path) -> None:
    client, col = _fs_collection(tmp_path)
    col_dir = tmp_path / col.id
    (col_dir / "a__b.file.meta.json").write_text(
        '{"file_id": "legacy-id", "file_key": "a/b", "tags": []}'
    )

    found = client.file_lookup(col.id, "a/b")

    assert found == CollectionFileIdentifier(id="legacy-id", key="a/b")


def test_fs_collection_files_key_prefix_is_exact_and_case_sensitive(
    tmp_path: Path,
) -> None:
    client, col = _fs_collection(tmp_path)
    for key in [
        "temperature/zarr.json",
        "temperature/c/0/0",
        "temperature-v2/zarr.json",
        "Temperature/x",
        "a%",
        "ab",
        "a_",
    ]:
        col.file(key)

    def keys(prefix: str) -> list[str]:
        files, has_next, _ = client.collection_files(
            col.id, "", None, key_prefix=prefix
        )
        assert has_next is False
        return sorted(f.key for f in files)

    assert keys("temperature/") == ["temperature/c/0/0", "temperature/zarr.json"]
    assert keys("a%") == ["a%"]
    assert keys("a_") == ["a_"]
    all_files, _, _ = client.collection_files(col.id, "", None)
    assert len(all_files) == 7  # noqa: PLR2004


def test_fs_collection_files_key_prefix_combines_with_tag(tmp_path: Path) -> None:
    client, col = _fs_collection(tmp_path)
    col.file("p/tagged").tag("kind", "shard")
    col.file("p/untagged")
    col.file("q/tagged").tag("kind", "shard")

    files, _, _ = client.collection_files(
        col.id, "", Tag(key="kind", value="shard"), key_prefix="p/"
    )

    assert [f.key for f in files] == ["p/tagged"]


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        (ByteSpan(), PAYLOAD),
        (ByteSpan(1, 4), b"123"),
        (ByteSpan(5), b"56789"),
        (ByteSpan(suffix=3), b"789"),
        (ByteSpan(suffix=100), PAYLOAD),
        (ByteSpan(suffix=0), b""),
        (ByteSpan(8, 100), b"89"),
        (ByteSpan(20, 30), b""),
    ],
)
def test_fs_file_read_span(tmp_path: Path, span: ByteSpan, expected: bytes) -> None:
    client, col = _fs_collection(tmp_path)
    col.file("data").save(PAYLOAD)
    ident = client.file_lookup(col.id, "data")
    assert ident is not None

    assert client.file_read_span(ident, span) == expected


def test_fs_file_read_span_without_data_returns_none(tmp_path: Path) -> None:
    client, col = _fs_collection(tmp_path)
    col.file("record-only")
    ident = client.file_lookup(col.id, "record-only")
    assert ident is not None

    assert client.file_read_span(ident, ByteSpan()) is None


def test_fs_file_read_span_unknown_id_returns_none(tmp_path: Path) -> None:
    client, _ = _fs_collection(tmp_path)

    assert (
        client.file_read_span(CollectionFileIdentifier("nope", "k"), ByteSpan()) is None
    )


def test_fs_file_read_span_empty_object_is_not_missing(tmp_path: Path) -> None:
    client, col = _fs_collection(tmp_path)
    col.file("empty").save(b"")
    ident = client.file_lookup(col.id, "empty")
    assert ident is not None

    assert client.file_read_span(ident, ByteSpan(0, 1)) == b""


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start": -1},
        {"start": 4, "end": 4},
        {"start": 4, "end": 2},
        {"suffix": -1},
        {"start": 1, "suffix": 2},
        {"end": 2, "suffix": 2},
    ],
)
def test_byte_span_rejects_invalid_spans(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="span"):
        ByteSpan(**kwargs)


def test_find_file_is_read_only(tmp_path: Path) -> None:
    _, col = _fs_collection(tmp_path)
    col.file("present").save(PAYLOAD)
    before = _fs_snapshot(tmp_path)

    assert col.find_file("absent") is None
    found = col.find_file("present")

    assert found is not None
    assert found.key == "present"
    assert found.read_bytes() == PAYLOAD
    assert _fs_snapshot(tmp_path) == before


def test_collection_reference_files_key_prefix(tmp_path: Path) -> None:
    _, col = _fs_collection(tmp_path)
    for key in ["a/1", "a/2", "a2/1", "b"]:
        col.file(key)

    assert sorted(f.key for f in col.files(key_prefix="a/")) == ["a/1", "a/2"]
    assert sorted(f.key for f in col.files()) == ["a/1", "a/2", "a2/1", "b"]


def _by_key_response(file: dict[str, Any] | None) -> CollectionFileByKey:
    return CollectionFileByKey.model_validate(
        {"collection": {"__typename": "Collection", "file": file}}
    )


def _gql_client(gql: Mock) -> GraphQLClient:
    return GraphQLClient(gql, ORGANIZATION_ID, TOKEN)


def test_graphql_file_lookup_hit() -> None:
    gql = Mock(GQLClient)
    gql.collection_file_by_key = AsyncMock(
        return_value=_by_key_response(
            {"id": "f-1", "key": "t/zarr.json", "downloadURL": "https://s3/f-1"}
        )
    )

    found = _gql_client(gql).file_lookup(COLLECTION_ID, "t/zarr.json")

    assert found == CollectionFileIdentifier(id="f-1", key="t/zarr.json")
    assert found is not None
    assert found.download_url == "https://s3/f-1"
    gql.collection_file_by_key.assert_awaited_once_with(
        COLLECTION_ID, "t/zarr.json", headers=HEADERS
    )


def test_graphql_file_lookup_null_file_returns_none() -> None:
    gql = Mock(GQLClient)
    gql.collection_file_by_key = AsyncMock(return_value=_by_key_response(None))

    assert _gql_client(gql).file_lookup(COLLECTION_ID, "missing") is None


def test_graphql_file_lookup_collection_not_found_raises() -> None:
    gql = Mock(GQLClient)
    gql.collection_file_by_key = AsyncMock(
        return_value=CollectionFileByKey.model_validate(
            {"collection": {"__typename": "CollectionNotFound", "id": COLLECTION_ID}}
        )
    )

    with pytest.raises(ParentCollectionNotFoundError) as exc:
        _gql_client(gql).file_lookup(COLLECTION_ID, "zarr.json")
    assert exc.value.collection_id == COLLECTION_ID


def test_graphql_file_lookup_propagates_errors() -> None:
    gql = Mock(GQLClient)
    gql.collection_file_by_key = AsyncMock(side_effect=RuntimeError("access denied"))

    with pytest.raises(RuntimeError, match="access denied"):
        _gql_client(gql).file_lookup(COLLECTION_ID, "zarr.json")


def _prefix_page(
    keys: list[str], *, has_next: bool, cursor: str | None
) -> CollectionFilesByKeyPrefix:
    return CollectionFilesByKeyPrefix.model_validate(
        {
            "collection": {
                "__typename": "Collection",
                "files": {
                    "edges": [
                        {
                            "node": {
                                "__typename": "CollectionFile",
                                "id": f"id-{k}",
                                "key": k,
                                "downloadURL": f"https://s3/{k}",
                            }
                        }
                        for k in keys
                    ],
                    "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
                },
            }
        }
    )


def test_graphql_prefix_listing_pages_and_fills_download_url() -> None:
    gql = Mock(GQLClient)
    gql.collection_files_by_key_prefix = AsyncMock(
        side_effect=[
            _prefix_page(["t/a", "t/b"], has_next=True, cursor="id-t/b"),
            _prefix_page(["t/c"], has_next=False, cursor="id-t/c"),
            _prefix_page(["t/c"], has_next=False, cursor="id-t/c"),
        ]
    )
    gql.collection_files = AsyncMock()
    client = _gql_client(gql)
    col = CollectionReference(COLLECTION_ID, "runs", client)

    files = list(col.files("kind", "shard", key_prefix="t/"))

    assert [f.key for f in files] == ["t/a", "t/b", "t/c"]
    gql.collection_files.assert_not_awaited()
    calls = gql.collection_files_by_key_prefix.await_args_list
    assert len(calls) == 2  # noqa: PLR2004
    for call, after in zip(calls, ["", "id-t/b"]):
        assert call.args == (COLLECTION_ID, "t/")
        assert call.kwargs == {
            "tag": TagInput(key="kind", value="shard"),
            "after": after,
            "first": KEY_PREFIX_PAGE_SIZE,
            "headers": HEADERS,
        }

    page, has_next, cursor = client.collection_files(
        COLLECTION_ID, "id-t/b", None, key_prefix="t/"
    )
    assert has_next is False
    assert cursor == "id-t/c"
    assert [(f.id, f.download_url) for f in page] == [("id-t/c", "https://s3/t/c")]


def test_graphql_collection_files_without_prefix_uses_old_operation() -> None:
    gql = Mock(GQLClient)
    gql.collection_files = AsyncMock(
        return_value=CollectionFiles.model_validate(
            {
                "collection": {
                    "__typename": "Collection",
                    "id": COLLECTION_ID,
                    "key": "runs",
                    "files": {
                        "edges": [],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                }
            }
        )
    )
    gql.collection_files_by_key_prefix = AsyncMock()

    assert _gql_client(gql).collection_files(COLLECTION_ID, "", None) == (
        [],
        False,
        "",
    )

    gql.collection_files.assert_awaited_once()
    gql.collection_files_by_key_prefix.assert_not_awaited()


def _response(status: int, content: bytes = b"") -> MagicMock:
    response = MagicMock(status_code=status, content=content)
    if status >= 400:  # noqa: PLR2004
        response.raise_for_status.side_effect = RuntimeError(f"HTTP {status}")
    return response


RECORD_NOT_FOUND = "record-not-found"


def _collection_file(download_url: str | None) -> CollectionFile:
    if download_url == RECORD_NOT_FOUND:
        node: dict[str, Any] = {"__typename": "CollectionFileNotFound", "id": "f-1"}
    else:
        node = {
            "__typename": "CollectionFile",
            "id": "f-1",
            "key": "k",
            "downloadURL": download_url,
            "uploadURL": None,
            "tags": [],
        }
    return CollectionFile.model_validate({"collectionFile": node})


def _read_span(
    span: ByteSpan,
    responses: list[MagicMock],
    *,
    ident: CollectionFileIdentifier | None = None,
    refreshed_url: str | None = "https://s3/refreshed",
    refresh_error: Exception | None = None,
) -> tuple[bytes | None, MagicMock, Mock, CollectionFileIdentifier]:
    gql = Mock(GQLClient)
    gql.collection_file = AsyncMock(
        return_value=_collection_file(refreshed_url), side_effect=refresh_error
    )
    session = MagicMock()
    session.get.side_effect = responses
    ident = ident or CollectionFileIdentifier("f-1", "k", download_url="https://s3/f-1")
    with (
        patch("numerous._client.graphql_client.requests.Session", return_value=session),
        patch("numerous._client.graphql_client.time.sleep"),
    ):
        result = _gql_client(gql).file_read_span(ident, span)
    return result, session, gql, ident


@pytest.mark.parametrize(
    ("span", "headers"),
    [
        (ByteSpan(), {}),
        (ByteSpan(5), {"Range": "bytes=5-"}),
        (ByteSpan(1, 4), {"Range": "bytes=1-3"}),
        (ByteSpan(suffix=8), {"Range": "bytes=-8"}),
    ],
)
def test_graphql_file_read_span_range_headers(
    span: ByteSpan, headers: dict[str, str]
) -> None:
    result, session, gql, _ = _read_span(span, [_response(206, b"xyz")])

    assert result == b"xyz"
    session.get.assert_called_once()
    assert session.get.call_args.args == ("https://s3/f-1",)
    assert session.get.call_args.kwargs.get("headers", {}) == headers
    gql.collection_file.assert_not_awaited()


def test_graphql_file_read_span_404_is_missing() -> None:
    result, _, _, _ = _read_span(ByteSpan(suffix=8), [_response(404)])

    assert result is None


def test_graphql_file_read_span_416_is_empty() -> None:
    result, _, _, _ = _read_span(ByteSpan(0, 1), [_response(416)])

    assert result == b""


def test_graphql_file_read_span_refreshes_once_on_403() -> None:
    result, session, gql, ident = _read_span(
        ByteSpan(1, 4), [_response(403), _response(206, b"123")]
    )

    assert result == b"123"
    gql.collection_file.assert_awaited_once()
    assert [c.args[0] for c in session.get.call_args_list] == [
        "https://s3/f-1",
        "https://s3/refreshed",
    ]
    assert ident.download_url == "https://s3/refreshed"


def test_graphql_file_read_span_raises_on_second_403() -> None:
    with pytest.raises(RuntimeError, match="HTTP 403"):
        _read_span(ByteSpan(), [_response(403), _response(403)])


def test_graphql_file_read_span_403_for_deleted_record_is_missing() -> None:
    result, session, _, _ = _read_span(
        ByteSpan(), [_response(403)], refreshed_url=RECORD_NOT_FOUND
    )

    assert result is None
    session.get.assert_called_once()


def test_graphql_file_read_span_403_without_new_url_raises() -> None:
    with pytest.raises(OSError, match="No download URL"):
        _read_span(ByteSpan(), [_response(403)], refreshed_url=None)


def test_graphql_file_read_span_propagates_refresh_errors() -> None:
    with pytest.raises(RuntimeError, match="access denied"):
        _read_span(
            ByteSpan(),
            [_response(403)],
            refresh_error=RuntimeError("access denied"),
        )


def test_graphql_file_read_span_fetches_url_when_not_cached() -> None:
    ident = CollectionFileIdentifier("f-1", "k")
    result, session, gql, ident = _read_span(
        ByteSpan(), [_response(200, PAYLOAD)], ident=ident
    )

    assert result == PAYLOAD
    gql.collection_file.assert_awaited_once()
    assert session.get.call_args.args == ("https://s3/refreshed",)
    assert ident.download_url == "https://s3/refreshed"


def test_graphql_file_read_span_record_without_url_raises() -> None:
    ident = CollectionFileIdentifier("f-1", "k")

    with pytest.raises(OSError, match="No download URL"):
        _read_span(ByteSpan(), [], ident=ident, refreshed_url=None)


def test_graphql_file_read_span_without_url_or_record_is_missing() -> None:
    ident = CollectionFileIdentifier("f-1", "k")
    result, session, _, _ = _read_span(
        ByteSpan(), [], ident=ident, refreshed_url=RECORD_NOT_FOUND
    )

    assert result is None
    session.get.assert_not_called()


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        (ByteSpan(1, 4), b"123"),
        (ByteSpan(5), b"56789"),
        (ByteSpan(suffix=3), b"789"),
        (ByteSpan(suffix=0), b""),
        (ByteSpan(suffix=100), PAYLOAD),
    ],
)
def test_graphql_file_read_span_slices_200_to_ranged_request(
    span: ByteSpan, expected: bytes
) -> None:
    result, _, _, _ = _read_span(span, [_response(200, PAYLOAD)])

    assert result == expected


def test_graphql_file_read_span_retries_503() -> None:
    result, session, _, _ = _read_span(
        ByteSpan(suffix=2), [_response(503), _response(206, b"89")]
    )

    assert result == b"89"
    assert session.get.call_count == 2  # noqa: PLR2004


def test_graphql_file_read_span_raises_on_other_errors() -> None:
    with pytest.raises(RuntimeError, match="HTTP 500"):
        _read_span(ByteSpan(), [_response(500)] * 3)


def test_graphql_file_read_span_uses_one_session_per_thread() -> None:
    sessions: list[MagicMock] = []
    lock = threading.Lock()

    def new_session() -> MagicMock:
        session = MagicMock()
        session.get.return_value = _response(206, b"x")
        with lock:
            sessions.append(session)
        return session

    client = _gql_client(Mock(GQLClient))
    ident = CollectionFileIdentifier("f-1", "k", download_url="https://s3/f-1")
    barrier = threading.Barrier(2)

    def read_twice() -> None:
        barrier.wait()
        client.file_read_span(ident, ByteSpan(0, 1))
        client.file_read_span(ident, ByteSpan(1, 2))

    with patch(
        "numerous._client.graphql_client.requests.Session", side_effect=new_session
    ):
        threads = [threading.Thread(target=read_twice) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert len(sessions) == 2  # noqa: PLR2004
    assert [s.get.call_count for s in sessions] == [2, 2]
