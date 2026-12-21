"""Class for working with Numerous collections."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from numerous.collections._client import CollectionDocumentIdentifier, Tag
from numerous.collections.document_reference import DocumentReference
from numerous.collections.file_reference import FileReference


if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence
    from datetime import datetime

    from numerous.collections._client import Client, CollectionFileIdentifier

_VALID_DOCUMENT_ORDER_BY = frozenset(
    {"ID_ASC", "UPDATED_AT_DESC", "CREATED_AT_DESC", "KEY_ASC"}
)


@dataclass
class CollectionReference:
    id: str
    key: str
    _client: Client

    @property
    def tags(self) -> dict[str, str]:
        """Get the tags for the collection."""
        tags = self._client.collection_tags(self.id)
        return {tag.key: tag.value for tag in tags}

    def collection(self, collection_key: str) -> CollectionReference:
        """
        Get or create a child collection of this collection by key.

        Args:
            collection_key: Key of the nested collection. A key uniquely identifies a
                collection within the parent collection. Keys are case sensitive, and
                can be used as human-readable identifiers for collections

        Returns:
            NumerousCollection: The child collection identified by the given key.

        """
        ref = self._client.collection_reference(
            collection_key=collection_key, parent_collection_id=self.id
        )

        return CollectionReference(ref.id, ref.key, self._client)

    def document(self, key: str) -> DocumentReference:
        """
        Get or create a document by key.

        Args:
            key: Key of the document. A key uniquely identifies a document within its
                collection. Keys are case sensitive.

        Returns:
            The document in the collection with the given key.

        Raises:
            ParentCollectionNotFoundError: If the collection does not exist, for example
                if it was deleted.

        """
        doc_ref = self._client.document_reference(self.id, key)
        if doc_ref is None:
            return self._document_reference(doc_id=None, doc_key=key)
        return self._document_reference_from_identifier(doc_ref)

    def _document_reference_from_identifier(
        self,
        doc_ref: CollectionDocumentIdentifier,
        *,
        cached_fields: list[str] | None = None,
        cached_exclude_fields: list[str] | None = None,
    ) -> DocumentReference:
        return self._document_reference(
            doc_ref.id,
            doc_ref.key,
            cached_data=doc_ref.data,
            cached_fields=cached_fields,
            cached_exclude_fields=cached_exclude_fields,
            cached_tags=doc_ref.tags,
            cached_created_at=doc_ref.created_at,
            cached_updated_at=doc_ref.updated_at,
        )

    def _document_reference(  # noqa: PLR0913
        self,
        doc_id: str | None,
        doc_key: str,
        *,
        cached_data: str | None = None,
        cached_fields: list[str] | None = None,
        cached_exclude_fields: list[str] | None = None,
        cached_tags: dict[str, str] | None = None,
        cached_created_at: datetime | None = None,
        cached_updated_at: datetime | None = None,
    ) -> DocumentReference:
        return DocumentReference(
            id=doc_id,
            key=doc_key,
            collection_id=self.id,
            collection_key=self.key,
            _client=self._client,
            _cached_data=cached_data,
            _cached_fields=cached_fields,
            _cached_exclude_fields=cached_exclude_fields,
            _cached_tags=cached_tags,
            _cached_created_at=cached_created_at,
            _cached_updated_at=cached_updated_at,
        )

    def file(self, key: str) -> FileReference:
        """
        Get or create a file by key.

        Args:
            key: The key of the file.

        """
        file_identifier = self._client.file_reference(self.id, key)
        if file_identifier is None:
            msg = "Failed to retrieve or create the file."
            raise ValueError(msg)

        return self._file_reference_from_identifier(file_identifier)

    def find_file(self, key: str) -> FileReference | None:
        """
        Get a file by key, without creating it.

        Unlike `file`, this never creates a file, so use it to check for a
        file or to read one that may not exist.

        Args:
            key: The key of the file.

        Returns:
            The file with the given key, or None if the collection has no file
            with that key. A file that exists may still have no uploaded content.

        Raises:
            ParentCollectionNotFoundError: If the collection does not exist, for
                example if it was deleted.

        """
        file_identifier = self._client.file_lookup(self.id, key)
        if file_identifier is None:
            return None

        return self._file_reference_from_identifier(file_identifier)

    def save_file(self, file_key: str, file_data: str) -> None:
        """
        Save data to a file in the collection.

        If the file with the specified key already exists,
        it will be overwritten with the new data.

        Args:
            file_key: The key of the file to save or update.
            file_data: The data to be written to the file.

        Raises:
            ValueError: If the file cannot be created or saved.

        """
        file = self.file(file_key)
        file.save(file_data)

    def files(
        self,
        tag_key: str | None = None,
        tag_value: str | None = None,
        *,
        key_prefix: str | None = None,
    ) -> Generator[FileReference, None, None]:
        """
        Retrieve files from the collection, filtered by a tag key and value.

        Args:
            tag_key: The key of the tag used to filter files.
            tag_value: The value of the tag used to filter files.
            key_prefix: If given, only files whose key starts with this exact,
                case-sensitive prefix. Combines with the tag filter.

        Yields:
            File references from the collection.

        """
        end_cursor = ""
        tag = None
        if tag_key is not None and tag_value is not None:
            tag = Tag(key=tag_key, value=tag_value)
        has_next_page = True
        while has_next_page:
            if key_prefix is not None:
                result = self._client.collection_files(
                    self.id, end_cursor, tag, key_prefix=key_prefix
                )
            else:
                result = self._client.collection_files(self.id, end_cursor, tag)
            if result is None:
                break
            file_identifiers, has_next_page, end_cursor = result
            for file_identifier in file_identifiers:
                if file_identifier is None:
                    continue
                yield self._file_reference_from_identifier(file_identifier)

    def documents(  # noqa: C901, PLR0913
        self,
        tag_key: str | None = None,
        tag_value: str | None = None,
        *,
        include_data: bool = False,
        include_tags: bool = False,
        fields: Sequence[str] | None = None,
        exclude_fields: Sequence[str] | None = None,
        order_by: str | None = None,
        keys: Sequence[str] | None = None,
        tags: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
        page_size: int | None = None,
    ) -> Generator[DocumentReference, None, None]:
        """
        Retrieve documents from the collection with filtering, ordering, and projection.

        With ``fields`` or ``exclude_fields``, the preloaded data may differ in
        form from what was stored: floats of magnitude 1e16 or more can come
        back as ``int``, ``-0.0`` as ``0.0``, and keys in a different order. See
        ``DocumentReference.get``.

        Args:
            tag_key: If this and `tag_value` is specified, filter documents with this
                tag.
            tag_value: If this and `tag_key` is specified, filter documents with this
                tag.
            include_data: When True, preload document payloads in each page request so
                subsequent `.get()` calls avoid N+1 round-trips.
            include_tags: When True, preload document tags in each page request so
                subsequent `.tags` accesses avoid N+1 round-trips.
            fields: Optional top-level JSON keys to include (implies
                ``include_data=True``). Mutually exclusive with ``exclude_fields``.
                Read the preloaded data with ``get(fields=...)`` and the same
                keys; a plain ``get()`` fetches the whole document.
            exclude_fields: Optional top-level JSON keys to omit (implies
                ``include_data=True``). Mutually exclusive with ``fields``.
                Read the preloaded data with ``get(exclude_fields=...)`` and the
                same keys; a plain ``get()`` fetches the whole document.
            order_by: Optional sort order: ``"ID_ASC"``, ``"UPDATED_AT_DESC"``,
                ``"CREATED_AT_DESC"``, or ``"KEY_ASC"``.
            keys: Optional batch of document keys to fetch. An empty sequence
                yields no documents.
            tags: Optional multiple tags (AND semantics), as a ``dict`` or sequence of
                ``(key, value)`` tuples.
            page_size: Optional number of documents to request per GraphQL page.

        Yields:
            Documents from the collection.

        """
        fields_list = list(fields) if fields else None
        exclude_list = list(exclude_fields) if exclude_fields else None
        if fields_list and exclude_list:
            msg = "fields and exclude_fields cannot both be specified."
            raise ValueError(msg)

        if order_by is not None and order_by not in _VALID_DOCUMENT_ORDER_BY:
            allowed = sorted(_VALID_DOCUMENT_ORDER_BY)
            msg = f"Invalid order_by {order_by!r}. Expected one of {allowed}."
            raise ValueError(msg)

        effective_include_data = (
            include_data or fields_list is not None or exclude_list is not None
        )

        tag_input = None
        if tag_key is not None and tag_value is not None:
            tag_input = Tag(key=tag_key, value=tag_value)

        tags_list: list[Tag] | None = None
        if tags is not None:
            items = tags.items() if hasattr(tags, "items") else tags
            tags_list = [Tag(key=k, value=v) for k, v in items]

        keys_list = list(keys) if keys is not None else None
        has_extended_options = any(
            opt is not None
            for opt in (
                fields_list,
                exclude_list,
                order_by,
                keys_list,
                tags_list,
                page_size,
            )
        )

        end_cursor = ""
        has_next_page = True
        while has_next_page:
            if has_extended_options:
                result = self._client.collection_documents(
                    self.id,
                    end_cursor,
                    tag_input,
                    include_data=effective_include_data,
                    include_tags=include_tags,
                    fields=fields_list,
                    exclude_fields=exclude_list,
                    order_by=order_by,
                    keys=keys_list,
                    tags=tags_list,
                    page_size=page_size,
                )
            elif effective_include_data or include_tags:
                result = self._client.collection_documents(
                    self.id,
                    end_cursor,
                    tag_input,
                    include_data=effective_include_data,
                    include_tags=include_tags,
                )
            else:
                result = self._client.collection_documents(
                    self.id, end_cursor, tag_input
                )
            doc_refs, has_next_page, end_cursor = result
            if doc_refs is None:
                break
            for doc_ref in doc_refs:
                if doc_ref is None:
                    continue
                yield self._document_reference_from_identifier(
                    doc_ref,
                    cached_fields=fields_list,
                    cached_exclude_fields=exclude_list,
                )

    def collections(
        self, tag_key: str | None = None, tag_value: str | None = None
    ) -> Generator[CollectionReference, None, None]:
        """
        Retrieve collections from the collection, filtered by a tag key and value.

        Args:
            tag_key: If this and `tag_value` is specified, filter collections with this
                tag.
            tag_value: If this and `tag_key` is specified, filter collections with this
                tag.

        Yields:
            Nested collections of this collection.

        """
        end_cursor = ""
        tag = None
        if tag_key is not None and tag_value is not None:
            tag = Tag(key=tag_key, value=tag_value)
        has_next_page = True
        while has_next_page:
            result = self._client.collection_collections(self.id, end_cursor, tag)
            if result is None:
                break
            refs, has_next_page, end_cursor = result
            if refs is None:
                break
            for ref in refs:
                yield CollectionReference(ref.id, ref.key, self._client)

    def _file_reference_from_identifier(
        self, identifier: CollectionFileIdentifier
    ) -> FileReference:
        return FileReference(id=identifier.id, key=identifier.key, _client=self._client)

    def tag(self, key: str, value: str) -> None:
        """
        Add a tag to the collection.

        Args:
            key: The tag key.
            value: The tag value.

        """
        self._client.collection_tag_add(self.id, Tag(key=key, value=value))

    def tag_delete(self, key: str) -> None:
        """
        Delete a tag from the collection.

        Args:
            key: The key of the tag to delete.

        """
        self._client.collection_tag_delete(self.id, key)

    def delete(self) -> None:
        """Delete this collection if it is empty."""
        self._client.collection_delete(self.id)
