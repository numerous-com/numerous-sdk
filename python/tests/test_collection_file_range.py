from __future__ import annotations

import io
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from numerous._client.fs_client import FileSystemClient
from numerous._client.graphql.client import Client as GQLClient
from numerous._client.graphql.collection_file_download_url import (
    CollectionFileDownloadURL,
)
from numerous._client.graphql.collection_file_metadata import CollectionFileMetadata
from numerous._client.graphql_client import GraphQLClient
from numerous.collections import CollectionReference, FileReference


if TYPE_CHECKING:
    from pathlib import Path

EXPECTED_FIRST_POS = 4
EXPECTED_CUR_POS = 6
EXPECTED_END_POS = 15
EXPECTED_BUF_LEN = 3
EXPECTED_META_SIZE = 3 * 1024 * 1024 * 1024  # > 2 GiB to exercise Int64 scalar
EXPECTED_HTTP_GET_CALLS = 3
PARQUET_ROW_GROUPS = 3
PARQUET_ROWS_PER_GROUP = 2000
MIN_PARQUET_RANGE_CALLS = 2


def test_fs_client_file_metadata_and_range_file(tmp_path: Path) -> None:
    client = FileSystemClient(tmp_path)
    col_id = client.collection_reference("runs")
    col = CollectionReference(id=col_id.id, key=col_id.key, _client=client)

    f = col.file("r1/results.bin")
    # Before upload, size_bytes and etag are None and open_range raises
    assert f.size_bytes is None
    assert f.etag is None
    with pytest.raises(FileNotFoundError):
        f.open_range()

    payload = b"0123456789abcdefghij"
    f.save(payload)

    assert f.size_bytes == len(payload)
    assert f.etag is not None
    assert f.presigned_url(download_filename="results.bin") is not None

    with f.open_range() as rf:
        assert isinstance(rf, io.RawIOBase)
        assert rf.readable()
        assert rf.seekable()
        assert not rf.writable()
        assert rf.size_bytes == len(payload)
        assert rf.etag == f.etag
        assert rf.tell() == 0

        assert rf.read(EXPECTED_FIRST_POS) == b"0123"
        assert rf.tell() == EXPECTED_FIRST_POS

        assert rf.seek(2, io.SEEK_CUR) == EXPECTED_CUR_POS
        assert rf.read(EXPECTED_FIRST_POS) == b"6789"

        assert rf.seek(-5, io.SEEK_END) == EXPECTED_END_POS
        buf = bytearray(EXPECTED_BUF_LEN)
        assert rf.readinto(buf) == EXPECTED_BUF_LEN
        assert bytes(buf) == b"fgh"

        assert rf.read() == b"ij"
        assert rf.read(10) == b""

        with pytest.raises(ValueError, match="Negative seek position"):
            rf.seek(-1, io.SEEK_SET)

    with pytest.raises(ValueError, match="closed file"):
        rf.read(1)


def test_range_file_with_pyarrow_parquet_column_and_row_group_pruning(
    tmp_path: Path,
) -> None:
    # Write a 3-row-group, 40-column Parquet file (> 500 KB so PyArrow's 64 KB
    # footer probe does not cover the whole file) into a local CollectionFile.
    n_rows = PARQUET_ROW_GROUPS * PARQUET_ROWS_PER_GROUP
    data = {"start_times": [float(i) for i in range(n_rows)]}
    for col_idx in range(40):
        data[f"var_{col_idx:02d}"] = [
            float((i * 17 + col_idx * 31) % 997) + (i * 0.001) for i in range(n_rows)
        ]
    table = pa.table(data)

    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        row_group_size=PARQUET_ROWS_PER_GROUP,
        compression="zstd",
    )
    parquet_bytes = sink.getvalue().to_pybytes()

    client = FileSystemClient(tmp_path)
    col_id = client.collection_reference("beta-runs")
    col = CollectionReference(id=col_id.id, key=col_id.key, _client=client)
    file_ref = col.file("run-1/results.parquet")
    file_ref.save(parquet_bytes)

    bytes_read = 0
    range_calls = 0
    original_read_range = client.file_read_range

    def tracked_read_range(file_id: str, start: int, end: int | None = None) -> bytes:
        nonlocal bytes_read, range_calls
        range_calls += 1
        chunk = original_read_range(file_id, start, end)
        bytes_read += len(chunk)
        return chunk

    with (
        patch.object(client, "file_read_range", side_effect=tracked_read_range),
        file_ref.open_range() as rf,
    ):
        pf = pq.ParquetFile(rf)
        assert pf.metadata.num_row_groups == PARQUET_ROW_GROUPS
        # Read only 1 row group and 2 out of 41 columns
        sliced = pf.read_row_group(1, columns=["start_times", "var_07"])

    assert sliced.num_rows == PARQUET_ROWS_PER_GROUP
    assert sliced.column_names == ["start_times", "var_07"]
    assert sliced["start_times"].to_pylist()[0] == float(PARQUET_ROWS_PER_GROUP)
    assert sliced["var_07"].to_pylist()[0] == pytest.approx(
        float((PARQUET_ROWS_PER_GROUP * 17 + 7 * 31) % 997) + 2.0
    )
    assert range_calls >= MIN_PARQUET_RANGE_CALLS
    assert bytes_read < len(parquet_bytes) / 4


def test_graphql_client_metadata_download_filename_and_open_range() -> None:
    gql = Mock(GQLClient)
    gql.collection_file_metadata = AsyncMock(
        return_value=CollectionFileMetadata.model_validate(
            {
                "collectionFile": {
                    "__typename": "CollectionFile",
                    "id": "file-1",
                    "key": "runs/r1/results.parquet",
                    "sizeBytes": EXPECTED_META_SIZE,
                    "etag": "etag-abc123",
                    "downloadURL": "https://s3.example/presigned-1",
                }
            }
        )
    )
    gql.collection_file_download_url = AsyncMock(
        return_value=CollectionFileDownloadURL.model_validate(
            {
                "collectionFile": {
                    "__typename": "CollectionFile",
                    "id": "file-1",
                    "downloadURL": "https://s3.example/presigned-attachment",
                }
            }
        )
    )

    client = GraphQLClient(gql, "org-1", "token")
    f = FileReference(id="file-1", key="runs/r1/results.parquet", _client=client)

    assert f.size_bytes == EXPECTED_META_SIZE
    assert f.etag == "etag-abc123"

    att_url = f.presigned_url(download_filename="scenario-1.parquet")
    assert att_url == "https://s3.example/presigned-attachment"
    gql.collection_file_download_url.assert_awaited_once()
    assert (
        gql.collection_file_download_url.call_args.kwargs["download_filename"]
        == "scenario-1.parquet"
    )

    gql.collection_file_metadata.reset_mock()
    refreshed_file_resp = MagicMock()
    refreshed_file_resp.collection_file.download_url = "https://s3.example/presigned-2"
    gql.collection_file = AsyncMock(return_value=refreshed_file_resp)

    session_instance = MagicMock()
    session_instance.get.side_effect = [
        MagicMock(status_code=206, content=b"0123"),
        MagicMock(status_code=403, content=b"expired"),
        MagicMock(status_code=206, content=b"6789"),
    ]

    with (
        patch(
            "numerous._client.graphql_client.requests.Session",
            return_value=session_instance,
        ),
        f.open_range() as rf,
    ):
        assert rf.read(EXPECTED_FIRST_POS) == b"0123"
        rf.seek(EXPECTED_CUR_POS)
        assert rf.read(EXPECTED_FIRST_POS) == b"6789"

    gql.collection_file_metadata.assert_awaited_once()
    gql.collection_file.assert_awaited_once()
    assert session_instance.get.call_count == EXPECTED_HTTP_GET_CALLS
    first_call = session_instance.get.call_args_list[0]
    third_call = session_instance.get.call_args_list[2]
    assert first_call.args[0] == "https://s3.example/presigned-1"
    assert first_call.kwargs["headers"] == {
        "Range": "bytes=0-3",
        "If-Match": '"etag-abc123"',
    }
    assert third_call.args[0] == "https://s3.example/presigned-2"
    assert third_call.kwargs["headers"] == {
        "Range": "bytes=6-9",
        "If-Match": '"etag-abc123"',
    }
    session_instance.close.assert_called_once()


def test_open_range_raises_once_when_size_bytes_is_null_with_download_url() -> None:
    gql = Mock(GQLClient)
    gql.collection_file_metadata = AsyncMock(
        return_value=CollectionFileMetadata.model_validate(
            {
                "collectionFile": {
                    "__typename": "CollectionFile",
                    "id": "file-1",
                    "key": "runs/r1/results.parquet",
                    "sizeBytes": None,
                    "etag": None,
                    "downloadURL": "https://s3.example/presigned-1",
                }
            }
        )
    )

    client = GraphQLClient(gql, "org-1", "token")
    f = FileReference(id="file-1", key="runs/r1/results.parquet", _client=client)

    with pytest.raises(
        FileNotFoundError,
        match=r"size metadata is temporarily unavailable; retry",
    ):
        f.open_range()

    gql.collection_file_metadata.assert_awaited_once()


def test_open_range_if_match_omitted_without_etag_and_raises_on_412(
    tmp_path: Path,
) -> None:
    # 1. When etag is None, If-Match is omitted from Range GET headers
    gql = Mock(GQLClient)
    gql.collection_file_metadata = AsyncMock(
        return_value=CollectionFileMetadata.model_validate(
            {
                "collectionFile": {
                    "__typename": "CollectionFile",
                    "id": "file-no-etag",
                    "key": "runs/r1/results.parquet",
                    "sizeBytes": 16,
                    "etag": None,
                    "downloadURL": "https://s3.example/presigned-no-etag",
                }
            }
        )
    )
    client = GraphQLClient(gql, "org-1", "token")
    f_no_etag = FileReference(
        id="file-no-etag", key="runs/r1/results.parquet", _client=client
    )

    session_no_etag = MagicMock()
    session_no_etag.get.return_value = MagicMock(status_code=206, content=b"AAAA")
    with (
        patch(
            "numerous._client.graphql_client.requests.Session",
            return_value=session_no_etag,
        ),
        f_no_etag.open_range() as rf,
    ):
        assert rf.read(EXPECTED_FIRST_POS) == b"AAAA"

    assert session_no_etag.get.call_args.kwargs["headers"] == {"Range": "bytes=0-3"}

    # 2. When object changes mid-read and S3/server returns 412, raise OSError
    gql_etag = Mock(GQLClient)
    gql_etag.collection_file_metadata = AsyncMock(
        return_value=CollectionFileMetadata.model_validate(
            {
                "collectionFile": {
                    "__typename": "CollectionFile",
                    "id": "file-etag",
                    "key": "runs/r1/results.parquet",
                    "sizeBytes": 16,
                    "etag": '"already-quoted-etag"',
                    "downloadURL": "https://s3.example/presigned-etag",
                }
            }
        )
    )
    client_etag = GraphQLClient(gql_etag, "org-1", "token")
    f_etag = FileReference(
        id="file-etag", key="runs/r1/results.parquet", _client=client_etag
    )

    session_412 = MagicMock()
    session_412.get.side_effect = [
        MagicMock(status_code=206, content=b"AAAA"),
        MagicMock(status_code=412, content=b"Precondition Failed"),
    ]
    with (
        patch(
            "numerous._client.graphql_client.requests.Session",
            return_value=session_412,
        ),
        f_etag.open_range() as rf,
    ):
        assert rf.read(EXPECTED_FIRST_POS) == b"AAAA"
        with pytest.raises(OSError, match="changed while reading"):
            rf.read(EXPECTED_FIRST_POS)

    assert session_412.get.call_args_list[0].kwargs["headers"] == {
        "Range": "bytes=0-3",
        "If-Match": '"already-quoted-etag"',
    }

    # 3. FileSystemClient parity: overwriting file mid-read raises OSError
    fs_client = FileSystemClient(tmp_path)
    col_id = fs_client.collection_reference("runs")
    col = CollectionReference(id=col_id.id, key=col_id.key, _client=fs_client)
    local_file = col.file("r1/results.bin")
    local_file.save(b"0123456789")
    with local_file.open_range() as rf:
        assert rf.read(EXPECTED_FIRST_POS) == b"0123"
        local_file.save(b"abcdefghijklmno")
        with pytest.raises(OSError, match="changed while reading"):
            rf.read(EXPECTED_FIRST_POS)
