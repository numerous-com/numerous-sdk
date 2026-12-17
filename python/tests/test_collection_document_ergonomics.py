from __future__ import annotations

import time
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock

import pytest

from numerous._client.fs_client import FileSystemClient
from numerous._client.graphql.client import Client as GQLClient
from numerous._client.graphql.collection_document_patch import CollectionDocumentPatch
from numerous._client.graphql.collection_document_projected import (
    CollectionDocumentProjected,
)
from numerous._client.graphql.collection_document_timestamps import (
    CollectionDocumentTimestamps,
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
    assert ordered[0].get() == {"id": "p-1", "name": "Cairo Plant v2"}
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
    assert docs[0].get() == {"name": "Cairo"}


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
    assert doc.get() == {"name": "Cairo"}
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
