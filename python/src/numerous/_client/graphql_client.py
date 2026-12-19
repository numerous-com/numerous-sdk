"""GraphQL client wrapper for numerous."""

from __future__ import annotations

import io
import time
from datetime import datetime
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
from .graphql.collection_documents import (
    CollectionDocumentsCollectionCollection,
    CollectionDocumentsCollectionCollectionDocumentsEdgesNode,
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
_FILE_TRANSFER_RETRY_STATUSES_ = frozenset({429, 500, 502, 503, 504})
_HTTP_OK = 200
_HTTP_PARTIAL_CONTENT = 206
_HTTP_FORBIDDEN = 403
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


def _send_http_range(
    getter: Callable[..., requests.Response],
    url: str,
    start: int,
    end: int | None,
    etag: str | None = None,
) -> requests.Response:
    range_header = f"bytes={start}-{end}" if end is not None else f"bytes={start}-"
    headers = {"Range": range_header}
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
) -> bytes:
    if response.status_code == _HTTP_PRECONDITION_FAILED:
        msg = f"File changed while reading (ETag {etag} no longer matches)"
        raise OSError(msg)
    if response.status_code == _HTTP_RANGE_NOT_SATISFIABLE:
        return b""
    response.raise_for_status()
    if response.status_code == _HTTP_PARTIAL_CONTENT:
        return response.content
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

    def collection_documents(
        self,
        collection_id: str,
        end_cursor: str,
        tag: Tag | None,
        *,
        include_data: bool = False,
        include_tags: bool = False,
    ) -> tuple[list[CollectionDocumentIdentifier], bool, str]:
        return self._loop.await_coro(
            self._collection_documents(
                collection_id,
                end_cursor,
                _tag_input(tag),
                include_data=include_data,
                include_tags=include_tags,
            )
        )

    async def _collection_documents(
        self,
        collection_id: str,
        end_cursor: str,
        tag_input: TagInput | None,
        *,
        include_data: bool = False,
        include_tags: bool = False,
    ) -> tuple[list[CollectionDocumentIdentifier], bool, str]:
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
        self, collection_id: str, end_cursor: str, tag: Tag | None
    ) -> tuple[list[CollectionFileIdentifier], bool, str]:
        return self._loop.await_coro(
            self._collection_files(collection_id, end_cursor, _tag_input(tag))
        )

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

    def document_get(self, document_id: str) -> str | None:
        doc = self._document_query(document_id)
        return None if doc is None else doc.data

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
