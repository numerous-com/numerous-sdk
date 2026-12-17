from __future__ import annotations

import io
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from numerous._client.fs_client import FileSystemClient
from numerous.collections import CollectionReference


if TYPE_CHECKING:
    from pathlib import Path

EXPECTED_FIRST_POS = 4
EXPECTED_CUR_POS = 6
EXPECTED_END_POS = 15
EXPECTED_BUF_LEN = 3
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
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")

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
