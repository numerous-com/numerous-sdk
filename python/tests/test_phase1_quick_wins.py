from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from numerous._client.fs_client import FileSystemClient
from numerous._client.graphql.client import Client as GQLClient
from numerous._client.graphql.collection_delete import CollectionDelete
from numerous._client.graphql.collection_documents_with_data import (
    CollectionDocumentsWithData,
)
from numerous._client.graphql.collection_documents_with_tags import (
    CollectionDocumentsWithTags,
)
from numerous._client.graphql.task_instance import TaskInstanceTaskInstance
from numerous._client.graphql.task_instance_logs import TaskInstanceLogs
from numerous._client.graphql_client import GraphQLClient
from numerous._utils.jsonbase64 import dict_to_base64
from numerous.collections.collection_reference import CollectionReference
from numerous.collections.exceptions import (
    CollectionNotEmptyError,
    ParentCollectionNotFoundError,
)
from numerous.tasks.context import _current_inputs, get_task_inputs
from numerous.tasks.controller import LocalTaskController, PlatformTaskController
from numerous.tasks.serialization import deserialize_task_inputs
from numerous.tasks.store import PlatformTaskStore
from numerous.tasks.types import TaskInstanceState, TaskStatus, TaskWorkload


if TYPE_CHECKING:
    from pathlib import Path

EXPECTED_LOCAL_PROGRESS = 0.4


def test_get_task_inputs_reads_numerous_input_data_raw_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = _current_inputs.set(None)
    try:
        monkeypatch.setenv(
            "NUMEROUS_INPUT_DATA", json.dumps({"scenario": "base", "n": 42})
        )
        monkeypatch.delenv("TASK_DATA_INPUT", raising=False)

        assert get_task_inputs() == {"scenario": "base", "n": 42}
    finally:
        _current_inputs.reset(token)


def test_deserialize_task_inputs_supports_raw_json_and_base64() -> None:
    payload = {"run_id": "abc", "steps": [1, 2, 3]}
    raw_json = json.dumps(payload)
    b64_json = base64.b64encode(raw_json.encode("utf-8")).decode("utf-8")

    assert deserialize_task_inputs(raw_json) == payload
    assert deserialize_task_inputs(b64_json) == payload
    assert deserialize_task_inputs("plain-text") == {"_raw": "plain-text"}


def test_fs_client_hardening_nested_keys_collision_free_and_index_cleanup(
    tmp_path: Path,
) -> None:
    fs = FileSystemClient(tmp_path)
    col = CollectionReference(
        id=fs.collection_reference("project").id, key="project", _client=fs
    )

    # Nested keys with '/' do not collide with '__' or appear as child collections
    col.document("runs/1/status").set({"kind": "slash"})
    col.document("runs__1__status").set({"kind": "underscore"})

    assert list(col.collections()) == []
    docs = {d.key: d.get() for d in col.documents(include_data=True, include_tags=True)}
    assert docs == {
        "runs/1/status": {"kind": "slash"},
        "runs__1__status": {"kind": "underscore"},
    }

    # Files with '/' vs '__' do not collide and clean up index on delete
    f_slash = col.file("results/a.bin")
    f_under = col.file("results__a.bin")
    f_slash.save(b"0123456789abcdef")
    f_under.save(b"other-bytes")

    assert f_slash.read_range(4, 9) == b"456789"
    assert f_slash.read_range(12) == b"cdef"
    assert f_slash.read_range(100) == b""
    assert f_slash.presigned_url() is not None
    assert f_under.read_bytes() == b"other-bytes"

    index_file = tmp_path / FileSystemClient.FILE_INDEX_DIR / f_slash.id
    assert index_file.exists()
    f_slash.delete()
    assert not index_file.exists()
    assert not f_slash.exists


def test_fs_client_migrates_legacy_encoded_documents_and_files(
    tmp_path: Path,
) -> None:
    fs = FileSystemClient(tmp_path)
    col = CollectionReference(
        id=fs.collection_reference("legacy").id, key="legacy", _client=fs
    )
    col_dir = tmp_path / "legacy"

    # Legacy document written with unencoded space in filename
    legacy_doc = col_dir / "my report.doc.json"
    legacy_doc.write_text(json.dumps({"data": {"v": 1}, "tags": []}))

    ref = col.document("my report")
    assert ref.get() == {"v": 1}
    assert not legacy_doc.exists()
    assert (col_dir / "my%20report.doc.json").exists()

    # Updating and listing must not duplicate the entry
    ref.set({"v": 2})
    listed = [(d.key, d.get()) for d in col.documents(include_data=True)]
    assert listed == [("my report", {"v": 2})]

    # Legacy file written with '__' escaping for '/' and raw space in filename
    index_dir = tmp_path / FileSystemClient.FILE_INDEX_DIR
    (index_dir / "legacy_sub__item.bin").write_text(
        json.dumps({"collection_id": "legacy", "file_key": "sub/item.bin"})
    )
    (col_dir / "sub__item.bin.file.meta.json").write_text(
        json.dumps(
            {
                "file_id": "legacy_sub__item.bin",
                "file_key": "sub/item.bin",
                "tags": [],
            }
        )
    )
    (col_dir / "sub__item.bin.file.data").write_bytes(b"legacy-slash")

    migrated = col.file("sub/item.bin")
    assert migrated.read_bytes() == b"legacy-slash"
    assert (col_dir / "sub%2Fitem.bin.file.data").exists()
    assert not (col_dir / "sub__item.bin.file.data").exists()

    # Creating a new file whose legacy escape matches an existing '__' key
    # must not steal the existing file.
    col.file("keep__me.bin").save(b"underscore-owner")
    other = col.file("keep/me.bin")
    assert not other.exists
    assert col.file("keep__me.bin").read_bytes() == b"underscore-owner"


def test_document_reference_set_does_not_serve_stale_cache(tmp_path: Path) -> None:
    fs = FileSystemClient(tmp_path)
    col = CollectionReference(
        id=fs.collection_reference("shared").id, key="shared", _client=fs
    )

    ref1 = col.document("doc")
    ref2 = col.document("doc")
    ref1.set({"v": 1})
    ref2.set({"v": 2})
    assert ref1.get() == {"v": 2}

    # A reference returned by a batched listing invalidates its snapshot on set()
    batched = next(col.documents(include_data=True))
    assert batched.get() == {"v": 2}
    batched.set({"v": 3})
    ref2.set({"v": 4})
    assert batched.get() == {"v": 4}


def test_graphql_client_batch_documents_avoids_n_plus_1() -> None:
    gql = Mock(GQLClient)
    gql.collection_documents_with_data = AsyncMock(
        return_value=CollectionDocumentsWithData.model_validate(
            {
                "collection": {
                    "__typename": "Collection",
                    "id": "col-1",
                    "key": "root",
                    "documents": {
                        "edges": [
                            {
                                "node": {
                                    "__typename": "CollectionDocument",
                                    "id": "doc-1",
                                    "key": "k1",
                                    "data": dict_to_base64({"x": 1}),
                                    "tags": [{"key": "env", "value": "prod"}],
                                }
                            }
                        ],
                        "pageInfo": {"hasNextPage": False, "endCursor": "doc-1"},
                    },
                }
            }
        )
    )
    gql.collection_documents_with_tags = AsyncMock(
        return_value=CollectionDocumentsWithTags.model_validate(
            {
                "collection": {
                    "__typename": "Collection",
                    "id": "col-1",
                    "key": "root",
                    "documents": {
                        "edges": [
                            {
                                "node": {
                                    "__typename": "CollectionDocument",
                                    "id": "doc-1",
                                    "key": "k1",
                                    "tags": [{"key": "env", "value": "prod"}],
                                }
                            }
                        ],
                        "pageInfo": {"hasNextPage": False, "endCursor": "doc-1"},
                    },
                }
            }
        )
    )

    client = GraphQLClient(gql, "org-1", "token")
    col = CollectionReference(id="col-1", key="root", _client=client)

    docs = list(col.documents(include_data=True, include_tags=True))
    assert len(docs) == 1
    assert docs[0].get() == {"x": 1}
    assert docs[0].tags == {"env": "prod"}
    gql.collection_document.assert_not_called()

    docs_tags_only = list(col.documents(include_tags=True))
    assert len(docs_tags_only) == 1
    assert docs_tags_only[0].tags == {"env": "prod"}
    gql.collection_documents_with_tags.assert_called_once()


def test_graphql_client_file_range_and_presigned_url() -> None:
    gql = Mock(GQLClient)
    file_resp = MagicMock()
    file_resp.collection_file.download_url = "https://s3.example/presigned"
    gql.collection_file = AsyncMock(return_value=file_resp)

    client = GraphQLClient(gql, "org-1", "token")
    assert client.file_download_url("file-1") == "https://s3.example/presigned"

    # 206 Partial Content returns the server-sliced body directly
    partial_resp = MagicMock(status_code=206, content=b"slice")
    with patch(
        "numerous._client.graphql_client.requests.get", return_value=partial_resp
    ) as mock_get:
        chunk = client.file_read_range("file-1", 10, 14)

    assert chunk == b"slice"
    mock_get.assert_called_once()
    assert mock_get.call_args.kwargs["headers"] == {"Range": "bytes=10-14"}

    # 200 OK (e.g. local file server ignoring Range) slices client-side
    full_resp = MagicMock(status_code=200, content=b"0123456789abcdefghij")
    with patch("numerous._client.graphql_client.requests.get", return_value=full_resp):
        assert client.file_read_range("file-1", 10, 14) == b"abcde"
        assert client.file_read_range("file-1", 15) == b"fghij"
        assert client.file_read_range("file-1", 500) == b""

    # 416 Range Not Satisfiable maps to b"" (matching FileSystemClient)
    eof_resp = MagicMock(status_code=416, content=b"")
    with patch("numerous._client.graphql_client.requests.get", return_value=eof_resp):
        assert client.file_read_range("file-1", 5000) == b""


def test_task_controller_progress_message_and_task_logs() -> None:
    state = TaskInstanceState(
        id="inst-1",
        task_id="sim",
        status=TaskStatus.RUNNING,
        progress=0.0,
        inputs={},
        workload=TaskWorkload.LOCAL,
        created_at=datetime.now(timezone.utc),
    )
    local_ctrl = LocalTaskController(state)
    local_ctrl.set_progress(EXPECTED_LOCAL_PROGRESS, message="Running EnergyPlus")
    assert state.progress == EXPECTED_LOCAL_PROGRESS
    assert state.progress_message == "Running EnergyPlus"

    gql = Mock(GQLClient)
    gql.task_instance_update_progress = AsyncMock()
    gql.task_instance_logs = AsyncMock(
        return_value=TaskInstanceLogs.model_validate(
            {
                "taskInstance": {
                    "workload": {
                        "logs": {
                            "edges": [
                                {
                                    "timestamp": "2026-01-01T12:00:01.1234Z",
                                    "text": "step 1",
                                },
                                {
                                    "timestamp": "2026-01-01T12:00:02.123456789+00:00",
                                    "text": "step 2",
                                },
                            ],
                            "pageInfo": {
                                "endCursor": "2026-01-01T12:00:02.123456789Z",
                                "hasNextPage": False,
                            },
                        }
                    }
                }
            }
        )
    )

    client = GraphQLClient(gql, "org-1", "token")
    platform_ctrl = PlatformTaskController(state, client)
    platform_ctrl.set_progress(0.75, message="Post-processing")
    gql.task_instance_update_progress.assert_called_once_with(
        task_instance_id="inst-1",
        value=75.0,
        message="Post-processing",
        headers={"Authorization": "Bearer token"},
    )

    page = client.task_instance_logs("inst-1", last=50)
    assert [e.text for e in page.entries] == ["step 1", "step 2"]
    assert page.entries[0].timestamp == datetime(
        2026, 1, 1, 12, 0, 1, 123400, tzinfo=timezone.utc
    )
    assert page.entries[1].timestamp == datetime(
        2026, 1, 1, 12, 0, 2, 123456, tzinfo=timezone.utc
    )
    assert page.end_cursor == "2026-01-01T12:00:02.123456789Z"
    gql.task_instance_logs.assert_called_with(
        task_instance_id="inst-1",
        last=50,
        after=None,
        headers={"Authorization": "Bearer token"},
    )

    # Passing end_cursor string or datetime forwards `after` to GraphQL
    partial_page = client.task_instance_logs("inst-1", last=25, after=page.end_cursor)
    assert partial_page.has_next_page is False
    gql.task_instance_logs.assert_called_with(
        task_instance_id="inst-1",
        last=25,
        after="2026-01-01T12:00:02.123456789Z",
        headers={"Authorization": "Bearer token"},
    )

    # Full page after cursor sets has_next_page=True even when backend returns False
    full_page = client.task_instance_logs("inst-1", last=2, after=page.end_cursor)
    assert full_page.has_next_page is True

    # Without `after`, filling `last` does not set has_next_page
    tail_page = client.task_instance_logs("inst-1", last=2)
    assert tail_page.has_next_page is False

    after_dt = datetime(2026, 1, 1, 12, 0, 5, tzinfo=timezone.utc)
    client.task_instance_logs("inst-1", after=after_dt)
    gql.task_instance_logs.assert_called_with(
        task_instance_id="inst-1",
        last=None,
        after="2026-01-01T12:00:05+00:00",
        headers={"Authorization": "Bearer token"},
    )

    # Naive datetime gets local timezone offset attached for Go RFC3339Nano parsing
    naive_dt = datetime(2026, 12, 2, 10, 0, 0)  # noqa: DTZ001
    client.task_instance_logs("inst-1", after=naive_dt)
    forwarded_after = gql.task_instance_logs.call_args.kwargs["after"]
    assert forwarded_after == naive_dt.astimezone().isoformat()
    assert (
        forwarded_after.endswith("Z")
        or "+" in forwarded_after
        or "-" in forwarded_after[10:]
    )

    # PlatformTaskStore._parse_created_at handles variable-length RFC3339Nano too
    store = PlatformTaskStore(client, "org", "deploy-1")
    parsed = store._parse_created_at("2026-12-02T05:58:31.0389Z")  # noqa: SLF001
    assert parsed == datetime(2026, 12, 2, 5, 58, 31, 38900, tzinfo=timezone.utc)

    # PlatformTaskStore._backend_to_state populates stopped_reason from workload
    backend_inst = TaskInstanceTaskInstance.model_validate(
        {
            "id": "inst-oom",
            "task": {"id": "sim"},
            "createdAt": "2026-12-02T05:58:31.0389Z",
            "input": None,
            "output": None,
            "progress": {"value": None},
            "workload": {
                "status": "ERROR",
                "exitCode": 137,
                "stoppedReason": "OutOfMemoryError: Container killed",
            },
        }
    )
    oom_state = store._backend_to_state(backend_inst)  # noqa: SLF001
    assert oom_state.status == TaskStatus.FAILED
    assert oom_state.stopped_reason == "OutOfMemoryError: Container killed"


def test_collection_delete_filesystem_client(tmp_path: Path) -> None:
    client = FileSystemClient(tmp_path)
    root_id = client.collection_reference("root")
    root = CollectionReference(root_id.key, root_id.id, client)

    empty_child = root.collection("empty-child")
    empty_child.tag("env", "test")
    empty_child.delete()
    assert not (tmp_path / empty_child.id).exists()

    with pytest.raises(ParentCollectionNotFoundError) as not_found_exc:
        empty_child.delete()
    assert not_found_exc.value.collection_id == empty_child.id

    non_empty_doc = root.collection("with-doc")
    non_empty_doc.document("d1").set({"a": 1})
    with pytest.raises(CollectionNotEmptyError) as not_empty_exc:
        non_empty_doc.delete()
    assert not_empty_exc.value.collection_id == non_empty_doc.id

    non_empty_doc.document("d1").delete()
    non_empty_doc.delete()
    assert not (tmp_path / non_empty_doc.id).exists()

    non_empty_parent = root.collection("with-child")
    nested = non_empty_parent.collection("nested")
    with pytest.raises(CollectionNotEmptyError):
        non_empty_parent.delete()
    nested.delete()
    non_empty_parent.delete()
    assert not (tmp_path / non_empty_parent.id).exists()


def test_collection_delete_graphql_client() -> None:
    gql = Mock(GQLClient)
    client = GraphQLClient(gql, "org-1", "token")

    gql.collection_delete = AsyncMock(
        return_value=CollectionDelete.model_validate(
            {
                "collectionDelete": {
                    "__typename": "Collection",
                    "id": "col-1",
                    "key": "empty",
                }
            }
        )
    )
    client.collection_delete("col-1")
    gql.collection_delete.assert_called_once_with(
        "col-1",
        headers={"Authorization": "Bearer token"},
    )

    gql.collection_delete = AsyncMock(
        return_value=CollectionDelete.model_validate(
            {
                "collectionDelete": {
                    "__typename": "CollectionNotFound",
                    "id": "col-missing",
                }
            }
        )
    )
    with pytest.raises(ParentCollectionNotFoundError) as not_found_exc:
        client.collection_delete("col-missing")
    assert not_found_exc.value.collection_id == "col-missing"

    gql.collection_delete = AsyncMock(
        return_value=CollectionDelete.model_validate(
            {
                "collectionDelete": {
                    "__typename": "CollectionNotEmpty",
                    "id": "col-busy",
                }
            }
        )
    )
    with pytest.raises(CollectionNotEmptyError) as not_empty_exc:
        client.collection_delete("col-busy")
    assert not_empty_exc.value.collection_id == "col-busy"
