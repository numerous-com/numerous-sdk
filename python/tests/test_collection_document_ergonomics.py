from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from numerous._client.fs_client import FileSystemClient
from numerous.collections import CollectionReference


if TYPE_CHECKING:
    from pathlib import Path

EXPECTED_TWO_DOCS = 2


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
