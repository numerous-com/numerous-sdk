"""Class for working with numerous documents."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from numerous._utils.jsonbase64 import base64_to_dict, dict_to_base64
from numerous.collections._client import Tag


if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from numerous.collections._client import Client


@dataclass
class DocumentDoesNotExistError(Exception):
    collection_id: str
    key: str


@dataclass
class DocumentReference:
    id: str | None
    key: str
    collection_id: str
    collection_key: str
    _client: Client
    _cached_data: str | None = field(default=None, repr=False, compare=False)
    _cached_fields: list[str] | None = field(default=None, repr=False, compare=False)
    _cached_exclude_fields: list[str] | None = field(
        default=None, repr=False, compare=False
    )
    _cached_tags: dict[str, str] | None = field(default=None, repr=False, compare=False)
    _cached_created_at: datetime | None = field(default=None, repr=False, compare=False)
    _cached_updated_at: datetime | None = field(default=None, repr=False, compare=False)

    @property
    def exists(self) -> bool:
        """True if the document exists, False otherwise."""
        self._set_id_if_reference_exists()
        if self.id is None:
            return False

        return self._client.document_exists(self.id)

    def _set_id_if_reference_exists(self) -> None:
        if self.id is not None:
            return

        ref = self._client.document_reference(self.collection_id, self.key)
        if ref is not None:
            self.id = ref.id
            if ref.created_at is not None:
                self._cached_created_at = ref.created_at
            if ref.updated_at is not None:
                self._cached_updated_at = ref.updated_at

    @property
    def created_at(self) -> datetime | None:
        """Return the document creation timestamp, or None if not found."""
        if self._cached_created_at is not None:
            return self._cached_created_at

        self._load_timestamps()
        return self._cached_created_at

    @property
    def updated_at(self) -> datetime | None:
        """Return the document last-updated timestamp, or None if not found."""
        if self._cached_updated_at is not None:
            return self._cached_updated_at

        self._load_timestamps()
        return self._cached_updated_at

    def _load_timestamps(self) -> None:
        self._set_id_if_reference_exists()
        if self.id is None:
            return

        timestamps = self._client.document_timestamps(self.id)
        if timestamps is not None:
            self._cached_created_at, self._cached_updated_at = timestamps

    @property
    def tags(self) -> dict[str, str]:
        """Get the tags for the document."""
        if self._cached_tags is not None:
            return dict(self._cached_tags)

        self._set_id_if_reference_exists()
        if self.id is None:
            return {}

        return self._client.document_tags(self.id) or {}

    def set(self, data: dict[str, Any]) -> None:
        """
        Set the data for the document.

        Args:
            data: The data to set for the document.

        Raises:
            TypeError: If the data is not JSON serializable.

        """
        base64_data = dict_to_base64(data)
        self._client.document_set(self.collection_id, self.key, base64_data)
        self._cached_data = None
        self._cached_updated_at = None

    def patch(self, patch: dict[str, Any]) -> None:
        """
        Apply an RFC 7396 JSON Merge Patch to the document.

        Nested JSON objects are merged recursively and keys mapped to ``None``
        are deleted without rewriting untouched sections of the document.

        Args:
            patch: Partial JSON object to merge into the document.

        """
        base64_patch = dict_to_base64(patch)
        updated = self._client.document_patch(
            self.collection_id, self.key, base64_patch
        )
        self._cached_data = None
        if updated is not None:
            self.id = updated.id
            self._cached_created_at = updated.created_at
            self._cached_updated_at = updated.updated_at
        else:
            self._cached_updated_at = None

    def get(
        self,
        *,
        fields: Sequence[str] | None = None,
        exclude_fields: Sequence[str] | None = None,
    ) -> dict[str, Any] | None:
        """
        Get the data of the document, optionally projecting top-level keys.

        With ``fields`` or ``exclude_fields``, the data may differ in form from
        what was stored. Floats of magnitude 1e16 or more can come back as
        ``int`` (``1e20`` as ``100000000000000000000``); ``float()`` turns them
        back into the stored value. ``-0.0`` comes back as ``0.0``, and keys can
        come back in a different order.

        A document yielded by ``CollectionReference.documents`` with ``fields``
        or ``exclude_fields`` holds only that projection: ``get`` with the same
        ``fields`` or ``exclude_fields`` returns it without a request, and
        ``get()`` without them fetches the whole document.

        Args:
            fields: Optional top-level keys to include. Mutually exclusive with
                ``exclude_fields``.
            exclude_fields: Optional top-level keys to exclude (e.g. heavy
                nested subtrees). Mutually exclusive with ``fields``.

        Returns:
            The data of the document if it is set.

        Raises:
            ValueError: If both ``fields`` and ``exclude_fields`` are specified.

        """
        fields_list = list(fields) if fields else None
        exclude_list = list(exclude_fields) if exclude_fields else None
        if fields_list and exclude_list:
            msg = "fields and exclude_fields cannot both be specified."
            raise ValueError(msg)

        if self._cached_data is not None and self._cache_holds(
            fields_list, exclude_list
        ):
            return base64_to_dict(self._cached_data)

        self._set_id_if_reference_exists()
        if self.id is None:
            return None

        if fields_list is None and exclude_list is None:
            data = self._client.document_get(self.id)
        else:
            data = self._client.document_get(
                self.id, fields=fields_list, exclude_fields=exclude_list
            )

        if data is None:
            return None

        return base64_to_dict(data)

    def _cache_holds(
        self, fields: list[str] | None, exclude_fields: list[str] | None
    ) -> bool:
        wanted = (set(fields or ()), set(exclude_fields or ()))
        held = (set(self._cached_fields or ()), set(self._cached_exclude_fields or ()))
        return wanted == held

    def delete(self) -> None:
        """Delete the referenced document."""
        self._set_id_if_reference_exists()
        if self.id is None:
            raise DocumentDoesNotExistError(
                collection_id=self.collection_id, key=self.key
            )

        self._client.document_delete(self.id)
        self._cached_data = None
        self._cached_tags = None
        self._cached_created_at = None
        self._cached_updated_at = None

    def tag(self, key: str, value: str) -> None:
        """
        Add a tag to the document.

        Args:
            key: The tag key.
            value: The tag value.

        """
        self._set_id_if_reference_exists()
        if self.id is None:
            raise DocumentDoesNotExistError(
                collection_id=self.collection_id, key=self.key
            )

        self._client.document_tag_add(self.id, Tag(key=key, value=value))
        self._cached_tags = None

    def tag_delete(self, tag_key: str) -> None:
        """
        Delete a tag from the document.

        Args:
            tag_key: The key of the tag to delete.

        """
        self._set_id_if_reference_exists()
        if self.id is None:
            raise DocumentDoesNotExistError(
                collection_id=self.collection_id, key=self.key
            )

        self._client.document_tag_delete(self.id, tag_key)
        self._cached_tags = None
