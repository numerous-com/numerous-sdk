"""GraphQL client wrapper for numerous."""

from __future__ import annotations

import io
import threading
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, BinaryIO, Callable, Optional

import requests
from pydantic import TypeAdapter, ValidationError

from numerous._client.graphql.collection_create import (
    CollectionCreateCollectionCreateCollectionOrganizationMismatch,
)
from numerous._client.graphql.collection_document import (
    CollectionDocumentCollectionDocumentCollectionDocument,
    CollectionDocumentCollectionDocumentCollectionDocumentNotFound,
)
from numerous._client.graphql.collection_tag_add import (
    CollectionTagAddCollectionTagAddCollectionNotFound,
)
from numerous._client.graphql.collection_tag_delete import (
    CollectionTagDeleteCollectionTagDeleteCollectionNotFound,
)
from numerous._client.graphql.collection_tags import (
    CollectionTagsCollectionCollectionNotFound,
)
from numerous._client.graphql.organization_by_id import (
    OrganizationByID,
    OrganizationByIDOrganizationByIdOrganizationNotFound,
)
from numerous.collections._client import (
    ByteSpan,
    CollectionDocumentIdentifier,
    CollectionFileIdentifier,
    CollectionFileMetadata,
    CollectionIdentifier,
    Tag,
)
from numerous.collections.exceptions import (
    CollectionNotEmptyError,
    OrganizationMismatchError,
    ParentCollectionNotFoundError,
)
from numerous.organization._client import OrganizationData
from numerous.tasks.types import TaskLogEntry, TaskLogsPage

from .graphql import fragments
from .graphql.collection_collections import (
    CollectionCollectionsCollectionCollection,
)
from .graphql.collection_document_in_collection import (
    CollectionDocumentInCollectionCollectionCollectionDocument,
    CollectionDocumentInCollectionCollectionCollectionNotFound,
)
from .graphql.collection_document_patch import (
    CollectionDocumentPatchCollectionDocumentPatchCollectionDocument,
    CollectionDocumentPatchCollectionDocumentPatchCollectionNotFound,
)
from .graphql.collection_document_projected import (
    CollectionDocumentProjectedCollectionDocumentCollectionDocument,
)
from .graphql.collection_document_timestamps import (
    CollectionDocumentTimestampsCollectionDocumentCollectionDocument,
)
from .graphql.collection_documents import (
    CollectionDocumentsCollectionCollection,
    CollectionDocumentsCollectionCollectionDocumentsEdgesNode,
)
from .graphql.collection_documents_query import (
    CollectionDocumentsQueryCollectionCollection,
)
from .graphql.collection_documents_query_with_data import (
    CollectionDocumentsQueryWithDataCollectionCollection,
)
from .graphql.collection_documents_query_with_tags import (
    CollectionDocumentsQueryWithTagsCollectionCollection,
)
from .graphql.collection_documents_with_data import (
    CollectionDocumentsWithDataCollectionCollection,
)
from .graphql.collection_documents_with_tags import (
    CollectionDocumentsWithTagsCollectionCollection,
)
from .graphql.collection_file import (
    CollectionFileCollectionFileCollectionFile,
    CollectionFileCollectionFileCollectionFileNotFound,
)
from .graphql.collection_file_by_key import (
    CollectionFileByKeyCollectionCollectionNotFound,
)
from .graphql.collection_file_download_url import (
    CollectionFileDownloadURLCollectionFileCollectionFile,
)
from .graphql.collection_file_metadata import (
    CollectionFileMetadataCollectionFileCollectionFile,
)
from .graphql.collection_files import (
    CollectionFilesCollectionCollection,
    CollectionFilesCollectionCollectionFilesEdgesNode,
)
from .graphql.collection_files_by_key_prefix import (
    CollectionFilesByKeyPrefixCollectionCollection,
)
from .graphql.enums import CollectionDocumentOrderBy
from .graphql.input_types import TagInput
from .threaded_event_loop import ThreadedEventLoop


if TYPE_CHECKING:
    from .graphql.client import Client as GQLClient
    from .graphql.collection_document_delete import (
        CollectionDocumentDeleteCollectionDocumentDeleteCollectionDocument,
        CollectionDocumentDeleteCollectionDocumentDeleteCollectionDocumentNotFound,
    )
    from .graphql.collection_document_set import (
        CollectionDocumentSetCollectionDocumentSetCollectionDocument,
        CollectionDocumentSetCollectionDocumentSetCollectionNotFound,
    )
    from .graphql.collection_document_tag_add import (
        CollectionDocumentTagAddCollectionDocumentTagAddCollectionDocument,
        CollectionDocumentTagAddCollectionDocumentTagAddCollectionDocumentNotFound,
    )
    from .graphql.collection_document_tag_delete import (
        CollectionDocumentTagDeleteCollectionDocumentTagDeleteCollectionDocument,
        CollectionDocumentTagDeleteCollectionDocumentTagDeleteCollectionDocumentNotFound,
    )
    from .graphql.collection_file_create import (
        CollectionFileCreateCollectionFileCreateCollectionFile,
        CollectionFileCreateCollectionFileCreateCollectionNotFound,
    )
    from .graphql.collection_file_delete import (
        CollectionFileDeleteCollectionFileDeleteCollectionFile,
        CollectionFileDeleteCollectionFileDeleteCollectionFileNotFound,
    )
    from .graphql.collection_file_tag_add import (
        CollectionFileTagAddCollectionFileTagAddCollectionFile,
        CollectionFileTagAddCollectionFileTagAddCollectionFileNotFound,
    )
    from .graphql.collection_file_tag_delete import (
        CollectionFileTagDeleteCollectionFileTagDeleteCollectionFile,
        CollectionFileTagDeleteCollectionFileTagDeleteCollectionFileNotFound,
    )
    from .graphql.deployment_tasks import DeploymentTasks
    from .graphql.task_instance import TaskInstanceTaskInstance
    from .graphql.task_instance_set_output import (
        TaskInstanceSetOutputTaskInstanceSetOutput,
    )
    from .graphql.task_instance_update_progress import (
        TaskInstanceUpdateProgressTaskInstanceUpdateProgress,
    )
    from .graphql.task_instances import TaskInstances
    from .graphql.task_start import TaskStartTaskStart

COLLECTED_OBJECTS_NUMBER = 100
_KEY_PREFIX_PAGE_SIZE = 500

# Timeouts for presigned file uploads and downloads, as (connect, read) in
# seconds. Both bound a single socket operation, not the whole transfer, so a
# large file on a slow link succeeds as long as data keeps moving. urllib3
# applies the connect value while it sends the request body, so it also bounds
# each write of an upload: it must allow for short network stalls.
_FILE_TRANSFER_TIMEOUT_SECONDS_ = (30.0, 300.0)
# Attempts for a presigned transfer. PUT and GET of the same bytes are
# idempotent, so connection errors, timeouts and transient statuses are retried.
_FILE_TRANSFER_ATTEMPTS_ = 3
_FILE_TRANSFER_BACKOFF_SECONDS_ = 1.0
_DEFAULT_TASK_LOGS_LIMIT = 100
_MAX_DOCUMENT_KEYS_PER_QUERY = 500
_FILE_TRANSFER_RETRY_STATUSES_ = frozenset({429, 500, 502, 503, 504})
_HTTP_OK = 200
_HTTP_PARTIAL_CONTENT = 206
_HTTP_FORBIDDEN = 403
_HTTP_NOT_FOUND = 404
_HTTP_PRECONDITION_FAILED = 412
_HTTP_RANGE_NOT_SATISFIABLE = 416
_DATETIME_ADAPTER: TypeAdapter[datetime] = TypeAdapter(datetime)


def _transfer_with_retries(
    send: Callable[[], requests.Response],
) -> requests.Response:
    """
    Send a presigned file transfer request, retrying transient failures.

    Args:
        send: Sends the request once and returns the response.

    Returns:
        The first response that is not a transient failure, or the last
        response if every attempt failed with a transient status.

    Raises:
        requests.ConnectionError: The last attempt failed to connect or the
            connection broke, for example with a write timeout.
        requests.Timeout: The last attempt timed out.

    """
    for attempt in range(_FILE_TRANSFER_ATTEMPTS_ - 1):
        try:
            response = send()
        except (requests.ConnectionError, requests.Timeout):
            pass
        else:
            if response.status_code not in _FILE_TRANSFER_RETRY_STATUSES_:
                return response
        time.sleep(_FILE_TRANSFER_BACKOFF_SECONDS_ * 2**attempt)
    return send()


def _validate_byte_range(start: int, end: int | None) -> None:
    if start < 0:
        msg = f"Range start must be >= 0, got {start}"
        raise ValueError(msg)
    if end is not None and end < start:
        msg = f"Range end ({end}) must be >= start ({start})"
        raise ValueError(msg)


def _format_if_match_etag(etag: str) -> str:
    stripped = etag.strip()
    if stripped.startswith(('"', 'W/"')):
        return stripped
    return f'"{stripped}"'


def _range_header(start: int, end: int | None, suffix: int | None) -> str:
    if suffix is not None:
        return f"bytes=-{suffix}"
    return f"bytes={start}-{end}" if end is not None else f"bytes={start}-"


def _send_http_range(  # noqa: PLR0913
    getter: Callable[..., requests.Response],
    url: str,
    start: int,
    end: int | None,
    etag: str | None = None,
    *,
    suffix: int | None = None,
) -> requests.Response:
    headers = {"Range": _range_header(start, end, suffix)}
    if etag and etag.strip():
        headers["If-Match"] = _format_if_match_etag(etag)
    return _transfer_with_retries(
        lambda: getter(
            url,
            headers=headers,
            timeout=_FILE_TRANSFER_TIMEOUT_SECONDS_,
        )
    )


def _decode_range_response(
    response: requests.Response,
    start: int,
    end: int | None,
    etag: str | None = None,
    *,
    suffix: int | None = None,
) -> bytes:
    if response.status_code == _HTTP_PRECONDITION_FAILED:
        msg = f"File changed while reading (ETag {etag} no longer matches)"
        raise OSError(msg)
    if response.status_code == _HTTP_RANGE_NOT_SATISFIABLE:
        return b""
    response.raise_for_status()
    if response.status_code == _HTTP_PARTIAL_CONTENT:
        return response.content
    if response.status_code == _HTTP_OK and suffix is not None:
        return response.content[max(0, len(response.content) - suffix) :]
    if response.status_code == _HTTP_OK:
        return (
            response.content[start : end + 1]
            if end is not None
            else response.content[start:]
        )
    return response.content


def _fetch_http_range(
    getter: Callable[..., requests.Response],
    url: str,
    start: int,
    end: int | None,
) -> bytes:
    response = _send_http_range(getter, url, start, end)
    return _decode_range_response(response, start, end)


class GraphQLClient:
    def __init__(self, gql: GQLClient, organization_id: str, access_token: str) -> None:
        self._gql = gql
        self._loop = ThreadedEventLoop()
        self._loop.start()
        self._organization_id = organization_id
        self._headers = {"Authorization": f"Bearer {access_token}"}
        # requests.Session is not documented as thread-safe.
        self._thread_sessions = threading.local()

    async def _collection_reference(
        self, collection_key: str, parent_collection_id: str | None = None
    ) -> CollectionIdentifier:
        response = await self._gql.collection_create(
            self._organization_id,
            collection_key,
            parent_collection_id,
            headers=self._headers,
        )
        if isinstance(response.collection_create, fragments.CollectionNotFound):
            raise ParentCollectionNotFoundError(
                collection_id=response.collection_create.id
            )
        if isinstance(
            response.collection_create,
            CollectionCreateCollectionCreateCollectionOrganizationMismatch,
        ):
            raise OrganizationMismatchError(
                parent_id=response.collection_create.parent_id,
                parent_organization_id=response.collection_create.parent_organization_id,
                requested_organization_id=self._organization_id,
            )

        return CollectionIdentifier(
            id=response.collection_create.id, key=response.collection_create.key
        )

    def collection_reference(
        self, collection_key: str, parent_collection_id: str | None = None
    ) -> CollectionIdentifier:
        return self._loop.await_coro(
            self._collection_reference(collection_key, parent_collection_id)
        )

    def collection_delete(self, collection_id: str) -> None:
        self._loop.await_coro(self._collection_delete(collection_id))

    async def _collection_delete(self, collection_id: str) -> None:
        response = await self._gql.collection_delete(
            collection_id,
            headers=self._headers,
        )
        result = response.collection_delete
        if isinstance(result, fragments.CollectionNotFound):
            raise ParentCollectionNotFoundError(collection_id=result.id)
        if isinstance(result, fragments.CollectionNotEmpty):
            raise CollectionNotEmptyError(collection_id=result.id)

    def collection_tags(self, collection_id: str) -> list[Tag]:
        return self._loop.await_coro(self._collection_tags(collection_id))

    async def _collection_tags(self, collection_id: str) -> list[Tag]:
        response = await self._gql.collection_tags(
            collection_id,
            headers=self._headers,
        )
        if isinstance(response.collection, CollectionTagsCollectionCollectionNotFound):
            raise ParentCollectionNotFoundError(collection_id=response.collection.id)
        if response.collection is None:
            return []

        return [Tag(key=tag.key, value=tag.value) for tag in response.collection.tags]

    def collection_collections(
        self, collection_key: str, end_cursor: str, tag: Tag | None = None
    ) -> tuple[list[CollectionIdentifier], bool, str]:
        return self._loop.await_coro(
            self._collection_collections(collection_key, end_cursor, tag)
        )

    async def _collection_collections(
        self, collection_id: str, end_cursor: str, tag: Tag | None = None
    ) -> tuple[list[CollectionIdentifier], bool, str]:
        response = await self._gql.collection_collections(
            collection_id,
            after=end_cursor,
            first=COLLECTED_OBJECTS_NUMBER,
            tag=_tag_input(tag),
            headers=self._headers,
        )

        collection = response.collection
        if not isinstance(collection, CollectionCollectionsCollectionCollection):
            return [], False, ""

        collections = collection.collections
        edges = collections.edges
        page_info = collections.page_info

        result = [
            CollectionIdentifier(id=edge.node.id, key=edge.node.key) for edge in edges
        ]

        end_cursor = page_info.end_cursor or ""
        has_next_page = page_info.has_next_page

        return result, has_next_page, end_cursor

    def collection_documents(  # noqa: PLR0913
        self,
        collection_id: str,
        end_cursor: str,
        tag: Tag | None,
        *,
        include_data: bool = False,
        include_tags: bool = False,
        fields: list[str] | None = None,
        exclude_fields: list[str] | None = None,
        order_by: str | None = None,
        keys: list[str] | None = None,
        tags: list[Tag] | None = None,
        page_size: int | None = None,
    ) -> tuple[list[CollectionDocumentIdentifier], bool, str]:
        return self._loop.await_coro(
            self._collection_documents(
                collection_id,
                end_cursor,
                _tag_input(tag),
                include_data=include_data,
                include_tags=include_tags,
                fields=fields,
                exclude_fields=exclude_fields,
                order_by=order_by,
                keys=keys,
                tags=[_tag_input_strict(t) for t in tags] if tags else None,
                page_size=page_size,
            )
        )

    async def _collection_documents(  # noqa: PLR0913
        self,
        collection_id: str,
        end_cursor: str,
        tag_input: TagInput | None,
        *,
        include_data: bool = False,
        include_tags: bool = False,
        fields: list[str] | None = None,
        exclude_fields: list[str] | None = None,
        order_by: str | None = None,
        keys: list[str] | None = None,
        tags: list[TagInput] | None = None,
        page_size: int | None = None,
    ) -> tuple[list[CollectionDocumentIdentifier], bool, str]:
        # The API treats an empty keys list as no filter and returns everything.
        if keys is not None and not keys:
            return [], False, ""

        has_extended = any(
            opt is not None
            for opt in (fields, exclude_fields, order_by, keys, tags, page_size)
        )
        if has_extended:
            resolved_order = (
                CollectionDocumentOrderBy(order_by) if order_by is not None else None
            )
            effective_include_data = (
                include_data or bool(fields) or bool(exclude_fields)
            )
            resolved_page_size = page_size or COLLECTED_OBJECTS_NUMBER
            if keys is not None and len(keys) > _MAX_DOCUMENT_KEYS_PER_QUERY:
                unique_keys = list(dict.fromkeys(keys))
                if len(unique_keys) > _MAX_DOCUMENT_KEYS_PER_QUERY:
                    return await self._collection_documents_chunked_keys(
                        collection_id,
                        tag_input,
                        include_data=effective_include_data,
                        include_tags=include_tags,
                        fields=fields,
                        exclude_fields=exclude_fields,
                        order_by=resolved_order,
                        order_by_name=order_by,
                        keys=unique_keys,
                        tags=tags,
                        page_size=resolved_page_size,
                    )
                keys = unique_keys
            return await self._collection_documents_extended(
                collection_id,
                end_cursor,
                tag_input,
                include_data=effective_include_data,
                include_tags=include_tags,
                fields=fields,
                exclude_fields=exclude_fields,
                order_by=resolved_order,
                keys=keys,
                tags=tags,
                page_size=resolved_page_size,
            )

        if include_data or include_tags:
            return await self._collection_documents_batch(
                collection_id,
                end_cursor,
                tag_input,
                include_data=include_data,
                include_tags=include_tags,
            )

        response = await self._gql.collection_documents(
            collection_id,
            tag_input,
            after=end_cursor,
            first=COLLECTED_OBJECTS_NUMBER,
            headers=self._headers,
        )

        collection = response.collection
        if not isinstance(collection, CollectionDocumentsCollectionCollection):
            return [], False, ""

        documents = collection.documents
        edges = documents.edges
        page_info = documents.page_info

        results: list[CollectionDocumentIdentifier] = []
        for edge in edges:
            result = self._document_identifier(edge.node)
            if result is not None:
                results.append(result)

        end_cursor = page_info.end_cursor or ""
        has_next_page = page_info.has_next_page

        return results, has_next_page, end_cursor

    async def _collection_documents_chunked_keys(  # noqa: PLR0913
        self,
        collection_id: str,
        tag_input: TagInput | None,
        *,
        include_data: bool,
        include_tags: bool,
        fields: list[str] | None,
        exclude_fields: list[str] | None,
        order_by: CollectionDocumentOrderBy | None,
        order_by_name: str | None,
        keys: list[str],
        tags: list[TagInput] | None,
        page_size: int,
    ) -> tuple[list[CollectionDocumentIdentifier], bool, str]:
        combined_by_id: dict[str, CollectionDocumentIdentifier] = {}
        for offset in range(0, len(keys), _MAX_DOCUMENT_KEYS_PER_QUERY):
            chunk = keys[offset : offset + _MAX_DOCUMENT_KEYS_PER_QUERY]
            chunk_cursor = ""
            has_next_page = True
            while has_next_page:
                (
                    page_docs,
                    has_next_page,
                    chunk_cursor,
                ) = await self._collection_documents_extended(
                    collection_id,
                    chunk_cursor,
                    tag_input,
                    include_data=include_data,
                    include_tags=include_tags,
                    fields=fields,
                    exclude_fields=exclude_fields,
                    order_by=order_by,
                    keys=chunk,
                    tags=tags,
                    page_size=page_size,
                )
                for doc in page_docs:
                    combined_by_id[doc.id] = doc

        combined = list(combined_by_id.values())
        _sort_document_identifiers(combined, order_by_name)
        return combined, False, ""

    async def _collection_documents_extended(  # noqa: PLR0913
        self,
        collection_id: str,
        end_cursor: str,
        tag_input: TagInput | None,
        *,
        include_data: bool,
        include_tags: bool,
        fields: list[str] | None,
        exclude_fields: list[str] | None,
        order_by: CollectionDocumentOrderBy | None,
        keys: list[str] | None,
        tags: list[TagInput] | None,
        page_size: int,
    ) -> tuple[list[CollectionDocumentIdentifier], bool, str]:
        after_arg = end_cursor or None
        if include_data:
            data_resp = await self._gql.collection_documents_query_with_data(
                collection_id,
                tag=tag_input,
                tags=tags,
                keys=keys,
                order_by=order_by,
                fields=fields,
                exclude_fields=exclude_fields,
                after=after_arg,
                first=page_size,
                headers=self._headers,
            )
            data_col = data_resp.collection
            if not isinstance(
                data_col, CollectionDocumentsQueryWithDataCollectionCollection
            ):
                return [], False, ""
            results = [
                CollectionDocumentIdentifier(
                    id=edge.node.id,
                    key=edge.node.key,
                    data=edge.node.data,
                    tags=(
                        {t.key: t.value for t in edge.node.tags}
                        if include_tags
                        else None
                    ),
                    created_at=_parse_timestamp(edge.node.created_at),
                    updated_at=_parse_timestamp(edge.node.updated_at),
                )
                for edge in data_col.documents.edges
            ]
            page_info = data_col.documents.page_info
            return results, page_info.has_next_page, page_info.end_cursor or ""

        if include_tags:
            tags_resp = await self._gql.collection_documents_query_with_tags(
                collection_id,
                tag=tag_input,
                tags=tags,
                keys=keys,
                order_by=order_by,
                after=after_arg,
                first=page_size,
                headers=self._headers,
            )
            tags_col = tags_resp.collection
            if not isinstance(
                tags_col, CollectionDocumentsQueryWithTagsCollectionCollection
            ):
                return [], False, ""
            results = [
                CollectionDocumentIdentifier(
                    id=edge.node.id,
                    key=edge.node.key,
                    data=None,
                    tags={t.key: t.value for t in edge.node.tags},
                    created_at=_parse_timestamp(edge.node.created_at),
                    updated_at=_parse_timestamp(edge.node.updated_at),
                )
                for edge in tags_col.documents.edges
            ]
            tags_page_info = tags_col.documents.page_info
            return (
                results,
                tags_page_info.has_next_page,
                tags_page_info.end_cursor or "",
            )

        meta_resp = await self._gql.collection_documents_query(
            collection_id,
            tag=tag_input,
            tags=tags,
            keys=keys,
            order_by=order_by,
            after=after_arg,
            first=page_size,
            headers=self._headers,
        )
        meta_col = meta_resp.collection
        if not isinstance(meta_col, CollectionDocumentsQueryCollectionCollection):
            return [], False, ""
        results = [
            CollectionDocumentIdentifier(
                id=edge.node.id,
                key=edge.node.key,
                created_at=_parse_timestamp(edge.node.created_at),
                updated_at=_parse_timestamp(edge.node.updated_at),
            )
            for edge in meta_col.documents.edges
        ]
        meta_page_info = meta_col.documents.page_info
        return results, meta_page_info.has_next_page, meta_page_info.end_cursor or ""

    async def _collection_documents_batch(
        self,
        collection_id: str,
        end_cursor: str,
        tag_input: TagInput | None,
        *,
        include_data: bool,
        include_tags: bool,
    ) -> tuple[list[CollectionDocumentIdentifier], bool, str]:
        if include_data:
            data_resp = await self._gql.collection_documents_with_data(
                collection_id,
                tag_input,
                after=end_cursor,
                first=COLLECTED_OBJECTS_NUMBER,
                headers=self._headers,
            )
            data_col = data_resp.collection
            if not isinstance(
                data_col, CollectionDocumentsWithDataCollectionCollection
            ):
                return [], False, ""
            results = [
                CollectionDocumentIdentifier(
                    id=edge.node.id,
                    key=edge.node.key,
                    data=edge.node.data,
                    tags=(
                        {t.key: t.value for t in edge.node.tags}
                        if include_tags
                        else None
                    ),
                )
                for edge in data_col.documents.edges
            ]
            page_info = data_col.documents.page_info
            return results, page_info.has_next_page, page_info.end_cursor or ""

        tags_resp = await self._gql.collection_documents_with_tags(
            collection_id,
            tag_input,
            after=end_cursor,
            first=COLLECTED_OBJECTS_NUMBER,
            headers=self._headers,
        )
        tags_col = tags_resp.collection
        if not isinstance(tags_col, CollectionDocumentsWithTagsCollectionCollection):
            return [], False, ""
        results = [
            CollectionDocumentIdentifier(
                id=edge.node.id,
                key=edge.node.key,
                data=None,
                tags={t.key: t.value for t in edge.node.tags},
            )
            for edge in tags_col.documents.edges
        ]
        tags_page_info = tags_col.documents.page_info
        return results, tags_page_info.has_next_page, tags_page_info.end_cursor or ""

    def collection_files(
        self,
        collection_id: str,
        end_cursor: str,
        tag: Tag | None,
        *,
        key_prefix: str | None = None,
    ) -> tuple[list[CollectionFileIdentifier], bool, str]:
        # A separate operation, so APIs without the keyPrefix argument still
        # serve plain listings.
        if key_prefix is not None:
            return self._loop.await_coro(
                self._collection_files_by_key_prefix(
                    collection_id, end_cursor, _tag_input(tag), key_prefix
                )
            )
        return self._loop.await_coro(
            self._collection_files(collection_id, end_cursor, _tag_input(tag))
        )

    async def _collection_files_by_key_prefix(
        self,
        collection_id: str,
        end_cursor: str,
        tag: TagInput | None,
        key_prefix: str,
    ) -> tuple[list[CollectionFileIdentifier], bool, str]:
        response = await self._gql.collection_files_by_key_prefix(
            collection_id,
            key_prefix,
            tag=tag,
            after=end_cursor,
            first=_KEY_PREFIX_PAGE_SIZE,
            headers=self._headers,
        )

        collection = response.collection
        if not isinstance(collection, CollectionFilesByKeyPrefixCollectionCollection):
            return [], False, ""

        files = [
            CollectionFileIdentifier(
                id=edge.node.id, key=edge.node.key, download_url=edge.node.download_url
            )
            for edge in collection.files.edges
        ]
        page_info = collection.files.page_info
        return files, page_info.has_next_page, page_info.end_cursor or ""

    async def _collection_files(
        self,
        collection_id: str,
        end_cursor: str,
        tag: TagInput | None,
    ) -> tuple[list[CollectionFileIdentifier], bool, str]:
        response = await self._gql.collection_files(
            collection_id,
            tag,
            after=end_cursor,
            first=COLLECTED_OBJECTS_NUMBER,
            headers=self._headers,
        )

        collection = response.collection
        if not isinstance(collection, CollectionFilesCollectionCollection):
            return [], False, ""

        files = collection.files
        edges = files.edges
        page_info = files.page_info

        result: list[CollectionFileIdentifier] = []
        for edge in edges:
            if ref := self._file_identifier(edge.node):
                result.append(ref)  # noqa: PERF401

        end_cursor = page_info.end_cursor or ""
        has_next_page = page_info.has_next_page

        return result, has_next_page, end_cursor

    def _document_identifier(
        self,
        resp: CollectionDocumentTagDeleteCollectionDocumentTagDeleteCollectionDocument
        | CollectionDocumentTagAddCollectionDocumentTagAddCollectionDocument
        | CollectionDocumentDeleteCollectionDocumentDeleteCollectionDocument
        | CollectionDocumentSetCollectionDocumentSetCollectionDocument
        | CollectionDocumentTagAddCollectionDocumentTagAddCollectionDocumentNotFound
        | CollectionDocumentSetCollectionDocumentSetCollectionNotFound
        | CollectionDocumentDeleteCollectionDocumentDeleteCollectionDocumentNotFound
        | CollectionDocumentInCollectionCollectionCollectionDocument
        | CollectionDocumentsCollectionCollectionDocumentsEdgesNode
        | CollectionDocumentTagDeleteCollectionDocumentTagDeleteCollectionDocumentNotFound  # noqa: E501
        | None,
    ) -> CollectionDocumentIdentifier | None:
        if isinstance(resp, fragments.CollectionDocumentReference):
            return CollectionDocumentIdentifier(id=resp.id, key=resp.key)
        return None

    def collection_tag_add(self, collection_id: str, tag: Tag) -> None:
        return self._loop.await_coro(self._collection_tag_add(collection_id, tag))

    def collection_tag_delete(self, collection_id: str, key: str) -> None:
        return self._loop.await_coro(self._collection_tag_delete(collection_id, key))

    async def _collection_tag_add(self, collection_id: str, tag: Tag) -> None:
        response = await self._gql.collection_tag_add(
            collection_id,
            _tag_input_strict(tag),
            headers=self._headers,
        )
        if isinstance(
            response.collection_tag_add,
            CollectionTagAddCollectionTagAddCollectionNotFound,
        ):
            raise ParentCollectionNotFoundError(
                collection_id=response.collection_tag_add.id
            )

    async def _collection_tag_delete(self, collection_id: str, key: str) -> None:
        response = await self._gql.collection_tag_delete(
            collection_id,
            key,
            headers=self._headers,
        )
        if isinstance(
            response.collection_tag_delete,
            CollectionTagDeleteCollectionTagDeleteCollectionNotFound,
        ):
            raise ParentCollectionNotFoundError(
                collection_id=response.collection_tag_delete.id
            )

    def document_reference(
        self, collection_id: str, document_key: str
    ) -> CollectionDocumentIdentifier | None:
        response = self._loop.await_coro(
            self._gql.collection_document_in_collection(
                collection_id,
                document_key,
                headers=self._headers,
            )
        )
        if isinstance(
            response.collection,
            CollectionDocumentInCollectionCollectionCollectionNotFound,
        ):
            raise ParentCollectionNotFoundError(collection_id=response.collection.id)

        if response.collection is None:
            raise ParentCollectionNotFoundError(collection_id=collection_id)

        if response.collection.document is None:
            return None

        return self._document_identifier(response.collection.document)

    def document_exists(self, document_id: str) -> bool:
        return self._document_query(document_id) is not None

    def document_tags(self, document_id: str) -> dict[str, str] | None:
        doc = self._document_query(document_id)
        if doc is None:
            return None

        return {tag.key: tag.value for tag in doc.tags}

    def _document_query(
        self, document_id: str
    ) -> CollectionDocumentCollectionDocumentCollectionDocument | None:
        doc = self._loop.await_coro(
            self._gql.collection_document(document_id, headers=self._headers)
        )
        if isinstance(
            doc.collection_document,
            CollectionDocumentCollectionDocumentCollectionDocumentNotFound,
        ):
            return None

        return doc.collection_document

    def document_set(
        self, collection_id: str, document_key: str, document_data: str
    ) -> None:
        self._loop.await_coro(
            self._gql.collection_document_set(
                collection_id,
                document_key,
                document_data,
                headers=self._headers,
            )
        )

    def document_patch(
        self, collection_id: str, document_key: str, patch_data: str
    ) -> CollectionDocumentIdentifier | None:
        res = self._loop.await_coro(
            self._gql.collection_document_patch(
                collection_id,
                document_key,
                patch_data,
                headers=self._headers,
            )
        ).collection_document_patch
        if isinstance(
            res, CollectionDocumentPatchCollectionDocumentPatchCollectionNotFound
        ):
            raise ParentCollectionNotFoundError(collection_id=res.id)
        if isinstance(
            res, CollectionDocumentPatchCollectionDocumentPatchCollectionDocument
        ):
            return CollectionDocumentIdentifier(
                id=res.id,
                key=res.key,
                created_at=_parse_timestamp(res.created_at),
                updated_at=_parse_timestamp(res.updated_at),
            )
        return None

    def document_get(
        self,
        document_id: str,
        *,
        fields: list[str] | None = None,
        exclude_fields: list[str] | None = None,
    ) -> str | None:
        if fields is not None or exclude_fields is not None:
            projected = self._loop.await_coro(
                self._gql.collection_document_projected(
                    document_id,
                    fields=fields,
                    exclude_fields=exclude_fields,
                    headers=self._headers,
                )
            ).collection_document
            if isinstance(
                projected,
                CollectionDocumentProjectedCollectionDocumentCollectionDocument,
            ):
                return projected.data if isinstance(projected.data, str) else None
            return None

        doc = self._document_query(document_id)
        return None if doc is None else doc.data

    def document_timestamps(
        self, document_id: str
    ) -> tuple[datetime | None, datetime | None] | None:
        doc = self._loop.await_coro(
            self._gql.collection_document_timestamps(document_id, headers=self._headers)
        ).collection_document
        if not isinstance(
            doc, CollectionDocumentTimestampsCollectionDocumentCollectionDocument
        ):
            return None
        return _parse_timestamp(doc.created_at), _parse_timestamp(doc.updated_at)

    def document_delete(self, document_id: str) -> None:
        self._loop.await_coro(
            self._gql.collection_document_delete(document_id, headers=self._headers)
        )

    def document_tag_add(self, document_id: str, tag: Tag) -> None:
        self._loop.await_coro(
            self._gql.collection_document_tag_add(
                document_id, _tag_input_strict(tag), headers=self._headers
            )
        )

    def document_tag_delete(self, document_id: str, tag_key: str) -> None:
        self._loop.await_coro(
            self._gql.collection_document_tag_delete(
                document_id, tag_key, headers=self._headers
            )
        )

    def file_reference(
        self, collection_id: str, file_key: str
    ) -> CollectionFileIdentifier | None:
        return self._loop.await_coro(
            self._file_reference_create(collection_id, file_key)
        )

    async def _file_reference_create(
        self, collection_id: str, file_key: str
    ) -> CollectionFileIdentifier | None:
        response = await self._gql.collection_file_create(
            collection_id,
            file_key,
            headers=self._headers,
        )
        return self._file_identifier(response.collection_file_create)

    def _file_identifier(
        self,
        resp: (
            CollectionFileCreateCollectionFileCreateCollectionFile
            | CollectionFileCreateCollectionFileCreateCollectionNotFound
            | CollectionFileDeleteCollectionFileDeleteCollectionFile
            | CollectionFileDeleteCollectionFileDeleteCollectionFileNotFound
            | CollectionFilesCollectionCollectionFilesEdgesNode
            | CollectionFileTagDeleteCollectionFileTagDeleteCollectionFile
            | CollectionFileTagAddCollectionFileTagAddCollectionFile
            | CollectionFileTagAddCollectionFileTagAddCollectionFileNotFound
            | CollectionFileTagDeleteCollectionFileTagDeleteCollectionFileNotFound
            | None
        ),
    ) -> CollectionFileIdentifier | None:
        if not isinstance(resp, fragments.CollectionFileReference):
            return None

        return CollectionFileIdentifier(key=resp.key, id=resp.id)

    def file_lookup(
        self, collection_id: str, file_key: str
    ) -> CollectionFileIdentifier | None:
        collection = self._loop.await_coro(
            self._gql.collection_file_by_key(
                collection_id, file_key, headers=self._headers
            )
        ).collection
        if isinstance(collection, CollectionFileByKeyCollectionCollectionNotFound):
            raise ParentCollectionNotFoundError(collection_id=collection.id)
        if collection is None:
            raise ParentCollectionNotFoundError(collection_id=collection_id)
        if collection.file is None:
            return None
        return CollectionFileIdentifier(
            id=collection.file.id,
            key=collection.file.key,
            download_url=collection.file.download_url,
        )

    def file_read_span(
        self, file: CollectionFileIdentifier, span: ByteSpan
    ) -> bytes | None:
        url = file.download_url or self._span_download_url(file.id)
        if url is None:
            return None
        file.download_url = url

        response = self._send_span(url, span)
        if response.status_code == _HTTP_FORBIDDEN:
            # Presigned URLs expire after 15 minutes.
            url = self._span_download_url(file.id)
            if url is None:
                return None
            file.download_url = url
            response = self._send_span(url, span)

        if response.status_code == _HTTP_NOT_FOUND:
            return None
        if span == ByteSpan():
            response.raise_for_status()
            return response.content
        return _decode_range_response(
            response, span.start, _inclusive_end(span), suffix=span.suffix
        )

    def _span_download_url(self, file_id: str) -> str | None:
        file = self._file_query(file_id)
        if not isinstance(file, CollectionFileCollectionFileCollectionFile):
            return None
        if not file.download_url:
            # The API returns null only when presigning fails, not for a missing
            # object, so this must not read as missing.
            msg = f"No download URL for collection file {file_id}"
            raise OSError(msg)
        return file.download_url

    def _send_span(self, url: str, span: ByteSpan) -> requests.Response:
        session = self._thread_session()
        if span == ByteSpan():
            return _transfer_with_retries(
                lambda: session.get(url, timeout=_FILE_TRANSFER_TIMEOUT_SECONDS_)
            )
        return _send_http_range(
            session.get, url, span.start, _inclusive_end(span), suffix=span.suffix
        )

    def _thread_session(self) -> requests.Session:
        session: requests.Session | None = getattr(
            self._thread_sessions, "session", None
        )
        if session is None:
            session = requests.Session()
            self._thread_sessions.session = session
        return session

    def file_tags(self, file_id: str) -> dict[str, str] | None:
        file = self._file_query(file_id)

        if not isinstance(file, CollectionFileCollectionFileCollectionFile):
            return None

        return {tag.key: tag.value for tag in file.tags}

    async def _file_delete(self, file_id: str) -> None:
        await self._gql.collection_file_delete(file_id, headers=self._headers)

    def file_delete(self, file_id: str) -> None:
        self._loop.await_coro(self._file_delete(file_id))

    async def _file_tag_add(self, file_id: str, tag: TagInput) -> None:
        await self._gql.collection_file_tag_add(file_id, tag, headers=self._headers)

    def file_tag_add(self, file_id: str, tag: Tag) -> None:
        self._loop.await_coro(self._file_tag_add(file_id, _tag_input_strict(tag)))

    async def _file_delete_tag(self, file_id: str, tag_key: str) -> None:
        await self._gql.collection_file_tag_delete(
            file_id, tag_key, headers=self._headers
        )

    def file_delete_tag(self, file_id: str, tag_key: str) -> None:
        return self._loop.await_coro(self._file_delete_tag(file_id, tag_key))

    def file_save(self, file_id: str, data: bytes | str) -> None:
        file = self._file_query(file_id)
        if file is None or isinstance(
            file, CollectionFileCollectionFileCollectionFileNotFound
        ):
            return

        if file.upload_url is None:
            msg = "No upload URL for this file."
            raise ValueError(msg)

        content_type = "application/octet-stream"
        if isinstance(data, str):
            content_type = "text/plain"
            data = data.encode()  # Convert string to bytes

        upload_url = file.upload_url
        headers = {"Content-Type": content_type, "Content-Length": str(len(data))}
        response = _transfer_with_retries(
            lambda: requests.put(
                upload_url,
                timeout=_FILE_TRANSFER_TIMEOUT_SECONDS_,
                headers=headers,
                data=data,
            )
        )
        response.raise_for_status()

    def file_read_text(self, file_id: str) -> str:
        return self._file_download(file_id).text

    def file_read_bytes(self, file_id: str) -> bytes:
        return self._file_download(file_id).content

    def file_download_url(
        self, file_id: str, download_filename: str | None = None
    ) -> str | None:
        if download_filename is not None:
            file_with_url = self._loop.await_coro(
                self._gql.collection_file_download_url(
                    file_id,
                    download_filename=download_filename,
                    headers=self._headers,
                )
            ).collection_file
            if isinstance(
                file_with_url,
                CollectionFileDownloadURLCollectionFileCollectionFile,
            ):
                return file_with_url.download_url
            return None

        file = self._file_query(file_id)
        if file is None or isinstance(
            file, CollectionFileCollectionFileCollectionFileNotFound
        ):
            return None
        return file.download_url

    def file_metadata(self, file_id: str) -> CollectionFileMetadata | None:
        file = self._loop.await_coro(
            self._gql.collection_file_metadata(file_id, headers=self._headers)
        ).collection_file
        if not isinstance(file, CollectionFileMetadataCollectionFileCollectionFile):
            return None
        return CollectionFileMetadata(
            size_bytes=file.size_bytes,
            etag=file.etag,
            download_url=file.download_url,
        )

    def file_read_range(
        self, file_id: str, start: int, end: int | None = None
    ) -> bytes:
        _validate_byte_range(start, end)

        url = self.file_download_url(file_id)
        if not url:
            msg = "No download URL for this file."
            raise ValueError(msg)

        return _fetch_http_range(requests.get, url, start, end)

    def file_range_reader(
        self,
        file_id: str,
        initial_url: str | None = None,
        etag: str | None = None,
    ) -> tuple[Callable[[int, int | None], bytes], Callable[[], None]]:
        session = requests.Session()
        cached_url = initial_url

        def _read(start: int, end: int | None = None) -> bytes:
            nonlocal cached_url
            _validate_byte_range(start, end)
            if not cached_url:
                cached_url = self.file_download_url(file_id)
            if not cached_url:
                msg = "No download URL for this file."
                raise ValueError(msg)

            response = _send_http_range(session.get, cached_url, start, end, etag=etag)
            if response.status_code == _HTTP_FORBIDDEN:
                refreshed = self.file_download_url(file_id)
                if refreshed:
                    cached_url = refreshed
                    response = _send_http_range(
                        session.get, cached_url, start, end, etag=etag
                    )
            return _decode_range_response(response, start, end, etag=etag)

        return _read, session.close

    def file_open(self, file_id: str) -> BinaryIO:
        return io.BytesIO(self._file_download(file_id).content)

    def _file_query(
        self, file_id: str
    ) -> (
        CollectionFileCollectionFileCollectionFileNotFound
        | CollectionFileCollectionFileCollectionFile
        | None
    ):
        return self._loop.await_coro(
            self._gql.collection_file(file_id, headers=self._headers)
        ).collection_file

    def _file_download(self, file_id: str) -> requests.Response:
        file = self._file_query(file_id)

        if file is None or isinstance(
            file, CollectionFileCollectionFileCollectionFileNotFound
        ):
            msg = "Collection file not found"
            raise ValueError(msg)

        if file.download_url is None:
            msg = "No download URL for this file."
            raise ValueError(msg)

        download_url = file.download_url
        response = _transfer_with_retries(
            lambda: requests.get(download_url, timeout=_FILE_TRANSFER_TIMEOUT_SECONDS_)
        )
        response.raise_for_status()

        return response

    def file_exists(self, file_id: str) -> bool:
        file = self._file_query(file_id)

        if file is None or isinstance(
            file, CollectionFileCollectionFileCollectionFileNotFound
        ):
            return False

        return file.download_url is not None and file.download_url.strip() != ""

    def get_organization(self, organization_id: str) -> OrganizationData | None:
        result = self._get_organization(organization_id).organization_by_id
        if isinstance(result, OrganizationByIDOrganizationByIdOrganizationNotFound):
            return None

        return OrganizationData(id=result.id, slug=result.slug)

    def _get_organization(self, organization_id: str) -> OrganizationByID:
        return self._loop.await_coro(
            self._gql.organization_by_id(organization_id, headers=self._headers)
        )

    def task_start(
        self,
        organization_slug: str,
        deploy_id: str,
        task_name: str,
        input_data: str | None = None,
    ) -> TaskStartTaskStart:
        return self._loop.await_coro(
            self._gql.task_start(
                organization_slug=organization_slug,
                deploy_id=deploy_id,
                task_name=task_name,
                input=input_data,
                headers=self._headers,
            )
        ).task_start

    def task_instance(
        self, task_instance_id: str
    ) -> Optional[TaskInstanceTaskInstance]:
        return self._loop.await_coro(
            self._gql.task_instance(
                task_instance_id=task_instance_id,
                headers=self._headers,
            )
        ).task_instance

    def deployment_tasks(
        self, organization_slug: str, deploy_id: str
    ) -> DeploymentTasks:
        return self._loop.await_coro(
            self._gql.deployment_tasks(
                organization_slug=organization_slug,
                deploy_id=deploy_id,
                headers=self._headers,
            )
        )

    def task_instances(
        self, organization_slug: str, deploy_id: str, task_id: str
    ) -> TaskInstances:
        return self._loop.await_coro(
            self._gql.task_instances(
                organization_slug=organization_slug,
                deploy_id=deploy_id,
                task_id=task_id,
                headers=self._headers,
            )
        )

    def task_instance_update_progress(
        self,
        task_instance_id: str,
        value: float | None = None,
        message: str | None = None,
    ) -> TaskInstanceUpdateProgressTaskInstanceUpdateProgress:
        return self._loop.await_coro(
            self._gql.task_instance_update_progress(
                task_instance_id=task_instance_id,
                value=value,
                message=message,
                headers=self._headers,
            )
        ).task_instance_update_progress

    def task_instance_set_output(
        self,
        task_instance_id: str,
        value: str,
    ) -> TaskInstanceSetOutputTaskInstanceSetOutput:
        return self._loop.await_coro(
            self._gql.task_instance_set_output(
                task_instance_id=task_instance_id,
                value=value,
                headers=self._headers,
            )
        ).task_instance_set_output

    def task_stop(self, task_instance_id: str) -> str:
        return self._loop.await_coro(
            self._gql.task_stop(
                task_instance_id=task_instance_id,
                headers=self._headers,
            )
        ).task_stop.task_instance_id

    def task_instance_logs(
        self,
        task_instance_id: str,
        last: int | None = None,
        after: datetime | str | None = None,
    ) -> TaskLogsPage:
        return self._loop.await_coro(
            self._task_instance_logs(task_instance_id, last=last, after=after)
        )

    async def _task_instance_logs(
        self,
        task_instance_id: str,
        last: int | None = None,
        after: datetime | str | None = None,
    ) -> TaskLogsPage:
        after_val: str | None = (
            (after if after.tzinfo is not None else after.astimezone()).isoformat()
            if isinstance(after, datetime)
            else after
        )
        response = await self._gql.task_instance_logs(
            task_instance_id=task_instance_id,
            last=last,
            after=after_val,
            headers=self._headers,
        )
        instance = response.task_instance
        if instance is None:
            return TaskLogsPage(entries=[], end_cursor=None, has_next_page=False)

        logs = instance.workload.logs
        entries = [
            TaskLogEntry(
                timestamp=_parse_timestamp(edge.timestamp),
                text=edge.text,
            )
            for edge in logs.edges
        ]
        effective_limit = last if last is not None else _DEFAULT_TASK_LOGS_LIMIT
        has_next_page = logs.page_info.has_next_page or (
            after_val is not None
            and effective_limit > 0
            and len(entries) >= effective_limit
        )
        return TaskLogsPage(
            entries=entries,
            end_cursor=logs.page_info.end_cursor,
            has_next_page=has_next_page,
        )


def _inclusive_end(span: ByteSpan) -> int | None:
    return span.end - 1 if span.end is not None else None


def _sort_document_identifiers(
    docs: list[CollectionDocumentIdentifier], order_by: str | None
) -> None:
    epoch = datetime.fromtimestamp(0, tz=timezone.utc)
    if order_by == "UPDATED_AT_DESC":
        docs.sort(key=lambda d: (d.updated_at or epoch, d.id), reverse=True)
    elif order_by == "CREATED_AT_DESC":
        docs.sort(key=lambda d: (d.created_at or epoch, d.id), reverse=True)
    elif order_by == "KEY_ASC":
        docs.sort(key=lambda d: (d.key, d.id))
    else:
        docs.sort(key=lambda d: d.id)


def _parse_timestamp(value: Any) -> datetime:  # noqa: ANN401
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return _DATETIME_ADAPTER.validate_python(value)
        except (ValidationError, ValueError):
            pass
    return datetime.now().astimezone()


def _tag_input_strict(tag: Tag) -> TagInput:
    return TagInput(key=tag.key, value=tag.value)


def _tag_input(tag: Tag | None) -> TagInput | None:
    return _tag_input_strict(tag) if tag else None
