from __future__ import annotations

import time
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock

import pytest

from numerous._client.fs_client import FileSystemClient
from numerous._client.graphql.client import Client as GQLClient
from numerous._client.graphql.collection_document import CollectionDocument
from numerous._client.graphql.collection_document_patch import CollectionDocumentPatch
from numerous._client.graphql.collection_document_projected import (
    CollectionDocumentProjected,
)
from numerous._client.graphql.collection_document_timestamps import (
    CollectionDocumentTimestamps,
)
from numerous._client.graphql.collection_documents_query import (
    CollectionDocumentsQuery,
)
from numerous._client.graphql.collection_documents_query_with_data import (
    CollectionDocumentsQueryWithData,
)
from numerous._client.graphql.enums import CollectionDocumentOrderBy
from numerous._client.graphql_client import GraphQLClient
from numerous._utils.jsonbase64 import base64_to_dict, dict_to_base64
from numerous.collections import CollectionReference


if TYPE_CHECKING:
    from pathlib import Path

EXPECTED_TWO_DOCS = 2
EXPECTED_PAGE_SIZE = 50


def test_fs_client_document_ergonomics_parity(tmp_path: Path) -> None:
    client = FileSystemClient(tmp_path)
    col_id = client.collection_reference("systemdesigner.projects")
    col = CollectionReference(id=col_id.id, key=col_id.key, _client=client)

    p1 = col.document("p-1")
    p1.set(
        {
            "id": "p-1",
            "name": "Cairo Plant",
            "modules": {"system": {"a": 1, "b": 2}, "screening": {"heavy": True}},
        }
    )
    p1.tag("user_id", "u1")
    p1.tag("status", "active")

    time.sleep(0.01)
    p2 = col.document("p-2")
    p2.set({"id": "p-2", "name": "Alexandria Plant", "modules": {"system": {}}})
    p2.tag("user_id", "u1")

    # Timestamps exist and patch advances updated_at while preserving created_at
    created_before = p1.created_at
    updated_before = p1.updated_at
    assert created_before is not None
    assert updated_before is not None

    time.sleep(0.01)
    p1.patch(
        {
            "name": "Cairo Plant v2",
            "modules": {"system": {"b": None, "c": 3}, "screening": None},
        }
    )
    assert p1.created_at == created_before
    assert p1.updated_at is not None
    assert p1.updated_at > updated_before

    # Verify RFC 7396 recursive merge + null-key deletion
    full_p1 = p1.get()
    assert full_p1 == {
        "id": "p-1",
        "name": "Cairo Plant v2",
        "modules": {"system": {"a": 1, "c": 3}},
    }

    # Projection on doc.get()
    assert p1.get(exclude_fields=["modules"]) == {
        "id": "p-1",
        "name": "Cairo Plant v2",
    }
    assert p1.get(fields=["name"]) == {"name": "Cairo Plant v2"}

    with pytest.raises(ValueError, match="cannot both be specified"):
        p1.get(fields=["name"], exclude_fields=["modules"])

    # Ordered list with exclude_fields + multi-tag AND + keys
    ordered = list(
        col.documents(
            exclude_fields=["modules"],
            order_by="UPDATED_AT_DESC",
            include_tags=True,
        )
    )
    assert [d.key for d in ordered] == ["p-1", "p-2"]
    assert ordered[0].get(exclude_fields=["modules"]) == {
        "id": "p-1",
        "name": "Cairo Plant v2",
    }
    assert ordered[0].tags == {"user_id": "u1", "status": "active"}

    multi_tag = list(col.documents(tags={"user_id": "u1", "status": "active"}))
    assert [d.key for d in multi_tag] == ["p-1"]

    by_keys = list(col.documents(keys=["p-2", "p-1"], order_by="KEY_ASC"))
    assert [d.key for d in by_keys] == ["p-1", "p-2"]
    assert len(by_keys) == EXPECTED_TWO_DOCS


def test_collection_documents_projection_and_query_args(
    tmp_path: Path,
) -> None:
    client = FileSystemClient(tmp_path)
    col_id = client.collection_reference("systemdesigner.projects")
    col = CollectionReference(id=col_id.id, key=col_id.key, _client=client)
    doc = col.document("p-1")
    doc.set({"name": "Cairo", "modules": {"heavy": True}})

    docs = list(
        col.documents(
            include_data=True,
            exclude_fields=["modules"],
            order_by="UPDATED_AT_DESC",
            keys=["p-1"],
        )
    )
    assert len(docs) == 1
    assert docs[0].get(exclude_fields=["modules"]) == {"name": "Cairo"}


def test_graphql_client_document_projection_order_patch_and_timestamps() -> None:
    gql = Mock(GQLClient)
    gql.collection_documents_query_with_data = AsyncMock(
        return_value=CollectionDocumentsQueryWithData.model_validate(
            {
                "collection": {
                    "__typename": "Collection",
                    "id": "col-1",
                    "key": "projects",
                    "documents": {
                        "edges": [
                            {
                                "node": {
                                    "__typename": "CollectionDocument",
                                    "id": "doc-1",
                                    "key": "p-1",
                                    "data": dict_to_base64({"name": "Cairo"}),
                                    "createdAt": "2026-12-01T10:00:00Z",
                                    "updatedAt": "2026-12-10T15:30:00Z",
                                    "tags": [{"key": "user_id", "value": "u1"}],
                                }
                            }
                        ],
                        "pageInfo": {"hasNextPage": False, "endCursor": "cur-1"},
                    },
                }
            }
        )
    )
    gql.collection_document_projected = AsyncMock(
        return_value=CollectionDocumentProjected.model_validate(
            {
                "collectionDocument": {
                    "__typename": "CollectionDocument",
                    "id": "doc-1",
                    "key": "p-1",
                    "data": dict_to_base64({"name": "Cairo"}),
                    "createdAt": "2026-12-01T10:00:00Z",
                    "updatedAt": "2026-12-10T15:30:00Z",
                }
            }
        )
    )
    gql.collection_document_timestamps = AsyncMock(
        return_value=CollectionDocumentTimestamps.model_validate(
            {
                "collectionDocument": {
                    "__typename": "CollectionDocument",
                    "id": "doc-1",
                    "key": "p-1",
                    "createdAt": "2026-12-01T10:00:00Z",
                    "updatedAt": "2026-12-11T08:00:00Z",
                }
            }
        )
    )
    gql.collection_document_patch = AsyncMock(
        return_value=CollectionDocumentPatch.model_validate(
            {
                "collectionDocumentPatch": {
                    "__typename": "CollectionDocument",
                    "id": "doc-1",
                    "key": "p-1",
                    "createdAt": "2026-12-01T10:00:00Z",
                    "updatedAt": "2026-12-12T09:00:00Z",
                }
            }
        )
    )

    client = GraphQLClient(gql, "org-1", "token")
    col = CollectionReference(id="col-1", key="projects", _client=client)

    docs = list(
        col.documents(
            include_data=True,
            include_tags=True,
            exclude_fields=["modules"],
            order_by="UPDATED_AT_DESC",
            keys=["p-1"],
            tags={"user_id": "u1"},
            page_size=EXPECTED_PAGE_SIZE,
        )
    )
    assert len(docs) == 1
    doc = docs[0]
    assert doc.get(exclude_fields=["modules"]) == {"name": "Cairo"}
    assert doc.tags == {"user_id": "u1"}
    assert doc.created_at is not None
    assert doc.updated_at is not None
    gql.collection_document_timestamps.assert_not_called()

    call_kwargs = gql.collection_documents_query_with_data.call_args.kwargs
    assert call_kwargs["exclude_fields"] == ["modules"]
    assert call_kwargs["order_by"] == CollectionDocumentOrderBy.UPDATED_AT_DESC
    assert call_kwargs["keys"] == ["p-1"]
    assert call_kwargs["first"] == EXPECTED_PAGE_SIZE

    # Explicit projection on doc.get() calls CollectionDocumentProjected
    assert doc.get(fields=["name"]) == {"name": "Cairo"}
    gql.collection_document_projected.assert_awaited_once()
    assert gql.collection_document_projected.call_args.kwargs["fields"] == ["name"]

    # doc.patch() calls CollectionDocumentPatch with base64-encoded patch
    doc.patch({"name": "Cairo v2", "old": None})
    gql.collection_document_patch.assert_awaited_once()
    sent_patch = base64_to_dict(gql.collection_document_patch.call_args.args[2])
    assert sent_patch == {"name": "Cairo v2", "old": None}
    assert doc.updated_at is not None
    assert doc.updated_at.day == 12  # noqa: PLR2004

    # Accessing timestamps on uncached ref uses lightweight CollectionDocumentTimestamps
    doc._cached_created_at = None  # noqa: SLF001
    doc._cached_updated_at = None  # noqa: SLF001
    assert doc.updated_at is not None
    gql.collection_document_timestamps.assert_awaited_once()


def test_collection_documents_chunks_over_500_keys_consistently(
    tmp_path: Path,
) -> None:
    total_keys = 501
    max_chunk_size = 500
    all_keys = [f"proj-{i:04d}" for i in range(total_keys)]

    # 1. FileSystemClient returns all 501 documents sorted by KEY_ASC
    fs_client = FileSystemClient(tmp_path)
    col_id = fs_client.collection_reference("large-batch")
    fs_col = CollectionReference(id=col_id.id, key=col_id.key, _client=fs_client)
    for k in reversed(all_keys):
        fs_col.document(k).set({"k": k})

    fs_docs = list(fs_col.documents(keys=list(reversed(all_keys)), order_by="KEY_ASC"))
    assert len(fs_docs) == total_keys
    assert [d.key for d in fs_docs] == all_keys

    # 2. GraphQLClient chunks into batches of <= 500 keys and sorts combined results
    seen_chunks: list[list[str]] = []

    async def fake_query(
        _collection_id: str,
        *,
        keys: list[str] | None = None,
        **_kwargs: object,
    ) -> CollectionDocumentsQuery:
        assert keys is not None
        assert len(keys) <= max_chunk_size
        seen_chunks.append(list(keys))
        # Give the 501st key the newest updatedAt so UPDATED_AT_DESC proves
        # cross-chunk sorting.
        edges = []
        for k in keys:
            idx = int(k.split("-")[1])
            day = 1 + (idx // 24)
            hour = idx % 24
            edges.append(
                {
                    "node": {
                        "__typename": "CollectionDocument",
                        "id": f"id-{idx:04d}",
                        "key": k,
                        "createdAt": "2026-01-01T00:00:00Z",
                        "updatedAt": f"2026-01-{day:02d}T{hour:02d}:00:00Z",
                    }
                }
            )
        return CollectionDocumentsQuery.model_validate(
            {
                "collection": {
                    "__typename": "Collection",
                    "id": "col-1",
                    "key": "large-batch",
                    "documents": {
                        "edges": edges,
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                }
            }
        )

    gql = Mock(GQLClient)
    gql.collection_documents_query = AsyncMock(side_effect=fake_query)
    gql_client = GraphQLClient(gql, "org-1", "token")
    gql_col = CollectionReference(id="col-1", key="large-batch", _client=gql_client)

    gql_key_asc = list(
        gql_col.documents(keys=list(reversed(all_keys)), order_by="KEY_ASC")
    )
    assert len(seen_chunks) == EXPECTED_TWO_DOCS
    assert [len(c) for c in seen_chunks] == [max_chunk_size, 1]
    assert [d.key for d in gql_key_asc] == all_keys

    seen_chunks.clear()
    gql_updated_desc = list(
        gql_col.documents(keys=all_keys, order_by="UPDATED_AT_DESC")
    )
    assert len(seen_chunks) == EXPECTED_TWO_DOCS
    assert [len(c) for c in seen_chunks] == [max_chunk_size, 1]
    assert len(gql_updated_desc) == total_keys
    assert gql_updated_desc[0].key == f"proj-{total_keys - 1:04d}"
    assert gql_updated_desc[-1].key == "proj-0000"


def test_documents_with_empty_keys_yields_nothing_on_both_clients(
    tmp_path: Path,
) -> None:
    fs_client = FileSystemClient(tmp_path)
    col_id = fs_client.collection_reference("projects")
    fs_col = CollectionReference(id=col_id.id, key=col_id.key, _client=fs_client)
    fs_col.document("p-1").set({"name": "Cairo"})

    assert list(fs_col.documents(keys=[])) == []

    # The API treats an empty keys list as no filter, so it must not be sent.
    gql = Mock(GQLClient)
    gql.collection_documents_query = AsyncMock()
    gql.collection_documents_query_with_tags = AsyncMock()
    gql.collection_documents_query_with_data = AsyncMock()
    gql_col = CollectionReference(
        id="col-1", key="projects", _client=GraphQLClient(gql, "org-1", "token")
    )

    assert list(gql_col.documents(keys=[])) == []
    assert list(gql_col.documents(keys=[], include_tags=True)) == []
    assert list(gql_col.documents(keys=[], fields=["name"])) == []
    gql.collection_documents_query.assert_not_called()
    gql.collection_documents_query_with_tags.assert_not_called()
    gql.collection_documents_query_with_data.assert_not_called()


def test_get_after_projected_documents_returns_full_document(
    tmp_path: Path,
) -> None:
    client = FileSystemClient(tmp_path)
    col_id = client.collection_reference("projects")
    col = CollectionReference(id=col_id.id, key=col_id.key, _client=client)
    stored = {"status": "new", "name": "Cairo", "modules": {"heavy": True}}
    col.document("p-1").set(stored)

    for doc in col.documents(fields=["status"]):
        assert doc.get(fields=["status"]) == {"status": "new"}
        data = doc.get()
        assert data == stored
        assert data is not None
        doc.set({**data, "status": "done"})

    assert col.document("p-1").get() == {**stored, "status": "done"}


def test_graphql_get_serves_preloaded_projection_only_for_same_projection() -> None:
    gql = Mock(GQLClient)
    gql.collection_documents_query_with_data = AsyncMock(
        return_value=CollectionDocumentsQueryWithData.model_validate(
            {
                "collection": {
                    "__typename": "Collection",
                    "id": "col-1",
                    "key": "projects",
                    "documents": {
                        "edges": [
                            {
                                "node": {
                                    "__typename": "CollectionDocument",
                                    "id": "doc-1",
                                    "key": "p-1",
                                    "data": dict_to_base64({"name": "Cairo"}),
                                    "createdAt": "2026-12-01T10:00:00Z",
                                    "updatedAt": "2026-12-10T15:30:00Z",
                                    "tags": [],
                                }
                            }
                        ],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                }
            }
        )
    )
    full = {"name": "Cairo", "modules": {"heavy": True}}
    gql.collection_document = AsyncMock(
        return_value=CollectionDocument.model_validate(
            {
                "collectionDocument": {
                    "__typename": "CollectionDocument",
                    "id": "doc-1",
                    "key": "p-1",
                    "data": dict_to_base64(full),
                    "tags": [],
                }
            }
        )
    )
    gql.collection_document_projected = AsyncMock()
    col = CollectionReference(
        id="col-1", key="projects", _client=GraphQLClient(gql, "org-1", "token")
    )

    (doc,) = col.documents(exclude_fields=["modules"])

    assert doc.get(exclude_fields=["modules"]) == {"name": "Cairo"}
    gql.collection_document_projected.assert_not_called()
    gql.collection_document.assert_not_called()

    assert doc.get() == full
    gql.collection_document.assert_awaited_once()
