from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO
from urllib.parse import quote, unquote


if TYPE_CHECKING:
    from collections.abc import Callable

from numerous._utils.jsonbase64 import base64_to_dict, dict_to_base64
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
    ParentCollectionNotFoundError,
)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        tmp_path.replace(path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_text(path: Path, content: str) -> None:
    _atomic_write_bytes(path, content.encode("utf-8"))


def _parse_tag(tag: dict[str, Any]) -> Tag:
    key = tag.get("key")
    if not isinstance(key, str):
        tname = type(key).__name__
        msg = f"Tag key must be str, found {tname}"
        raise TypeError(msg)

    value = tag.get("value")
    if not isinstance(value, str):
        tname = type(value).__name__
        msg = f"Tag value must be str, found {tname}"
        raise TypeError(msg)

    return Tag(key=key, value=value)


@dataclass
class FileSystemCollectionMetadata:
    collection_id: str
    collection_key: str
    tags: list[Tag]

    def save(self, path: Path) -> None:
        _atomic_write_text(path, json.dumps(asdict(self)))

    @staticmethod
    def load(path: Path) -> FileSystemCollectionMetadata:
        with path.open("r") as f:
            file_content = json.load(f)

        if not isinstance(file_content, dict):
            tname = type(file_content).__name__
            msg = f"FileSystemCollection metadata must be a dict, found {tname}"
            raise TypeError(msg)

        collection_id = file_content.get("collection_id")
        if not isinstance(collection_id, str):
            tname = type(collection_id).__name__
            msg = f"FileSystemCollection id must be a str, found {tname}"
            raise TypeError(msg)

        collection_key = file_content.get("collection_key")
        if not isinstance(collection_key, str):
            tname = type(collection_key).__name__
            msg = f"FileSystemCollection key must be a str, found {tname}"
            raise TypeError(msg)

        tags = file_content.get("tags", [])
        if not isinstance(tags, list):
            tname = type(tags).__name__
            msg = f"FileSystemCollection tags must be a list, found {tname}"
            raise TypeError(msg)

        return FileSystemCollectionMetadata(
            collection_id=collection_id,
            collection_key=collection_key,
            tags=[_parse_tag(tag) for tag in tags],
        )

    def reference_tags(self) -> list[Tag]:
        return [Tag(key=tag.key, value=tag.value) for tag in self.tags]

    def tag_matches(self, tag_input: Tag) -> bool:
        matching_tag = next(
            (
                tag
                for tag in self.tags
                if tag_input.key == tag.key and tag_input.value == tag.value
            ),
            None,
        )

        return matching_tag is not None


@dataclass
class FileSystemFileMetadata:
    file_id: str
    file_key: str
    tags: list[Tag]

    def save(self, path: Path) -> None:
        def convert_to_serializable(obj: Path) -> str:
            if isinstance(obj, Path):
                return str(obj)
            return ""

        _atomic_write_text(
            path, json.dumps(asdict(self), default=convert_to_serializable)
        )

    @staticmethod
    def load(file_path: Path) -> FileSystemFileMetadata:
        with file_path.open("r") as f:
            file_content = json.load(f)

        if not isinstance(file_content, dict):
            tname = type(file_content).__name__
            msg = f"FileSystemCollection file must be a dict, found {tname}"
            raise TypeError(msg)

        file_id = file_content.get("file_id")
        if not isinstance(file_id, str):
            tname = type(file_content).__name__
            msg = f"FileSystemCollection file id must be a str, found {tname}"
            raise TypeError(msg)

        file_key = file_content.get("file_key")
        if not isinstance(file_key, str):
            tname = type(file_content).__name__
            msg = f"FileSystemCollection file id must be a str, found {tname}"
            raise TypeError(msg)

        tags = file_content.get("tags", [])
        if not isinstance(tags, list):
            tname = type(tags).__name__
            msg = f"FileSystemCollection tags must be a list, found {tname}"
            raise TypeError(msg)

        return FileSystemFileMetadata(
            file_id=file_id,
            file_key=file_key,
            tags=[_parse_tag(tag) for tag in tags],
        )

    def reference_tags(self) -> list[Tag]:
        return [Tag(key=tag.key, value=tag.value) for tag in self.tags]

    def tag_matches(self, tag_input: Tag) -> bool:
        matching_tag = next(
            (
                tag
                for tag in self.tags
                if tag_input.key == tag.key and tag_input.value == tag.value
            ),
            None,
        )

        return matching_tag is not None


def _project_dict(
    data: dict[str, Any],
    *,
    fields: list[str] | None = None,
    exclude_fields: list[str] | None = None,
) -> dict[str, Any]:
    if fields and exclude_fields:
        msg = "fields and exclude_fields cannot both be specified."
        raise ValueError(msg)
    if fields:
        return {k: data[k] for k in fields if k in data}
    if exclude_fields:
        excluded = set(exclude_fields)
        return {k: v for k, v in data.items() if k not in excluded}
    return data


def _apply_merge_patch(target: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    result = dict(target)
    for k, v in patch.items():
        if v is None:
            result.pop(k, None)
        elif isinstance(v, dict):
            existing = result.get(k)
            base = existing if isinstance(existing, dict) else {}
            result[k] = _apply_merge_patch(base, v)
        else:
            result[k] = v
    return result


def _parse_iso_dt(value: str | None, fallback_path: Path) -> datetime:
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            pass
        else:
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return datetime.fromtimestamp(fallback_path.stat().st_mtime, tz=timezone.utc)


@dataclass
class FileSystemCollectionDocument:
    data: dict[str, Any]
    tags: list[Tag]
    created_at: str | None = None
    updated_at: str | None = None

    def save(self, path: Path) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        if self.created_at is None:
            self.created_at = now_iso
        if self.updated_at is None:
            self.updated_at = now_iso
        _atomic_write_text(path, json.dumps(asdict(self)))

    @staticmethod
    def load(path: Path) -> FileSystemCollectionDocument:
        with path.open("r") as f:
            file_content = json.load(f)

        if not isinstance(file_content, dict):
            tname = type(file_content).__name__
            msg = f"FileSystemCollection document must be a dict, found {tname}"
            raise TypeError(msg)

        tags = file_content.get("tags", [])
        if not isinstance(tags, list):
            tname = type(tags).__name__
            msg = f"FileSystemCollection tags must be a list, found {tname}"
            raise TypeError(msg)

        data = file_content.get("data", {})
        if not isinstance(data, dict):
            tname = type(data).__name__
            msg = f"FileSystemCollection data must be a dict, found {tname}"
            raise TypeError(msg)

        raw_created = file_content.get("created_at")
        raw_updated = file_content.get("updated_at")
        created_at = raw_created if isinstance(raw_created, str) else None
        updated_at = raw_updated if isinstance(raw_updated, str) else None

        return FileSystemCollectionDocument(
            data=data,
            tags=[_parse_tag(tag) for tag in tags],
            created_at=created_at,
            updated_at=updated_at,
        )

    def timestamps(self, path: Path) -> tuple[datetime, datetime]:
        created = _parse_iso_dt(self.created_at, path)
        updated = _parse_iso_dt(self.updated_at, path)
        return created, updated

    def reference_tags(self) -> list[Tag]:
        return [Tag(key=tag.key, value=tag.value) for tag in self.tags]

    def tag_matches(self, tag_input: Tag) -> bool:
        matching_tag = next(
            (
                tag
                for tag in self.tags
                if tag.key == tag_input.key and tag.value == tag_input.value
            ),
            None,
        )

        return matching_tag is not None


@dataclass
class FileIndexEntry:
    collection_id: str
    file_key: str
    _path: Path | None = None

    @staticmethod
    def load(path: Path) -> FileIndexEntry:
        return FileIndexEntry(**json.loads(path.read_text()), _path=path)

    def remove(self) -> None:
        if self._path is not None:
            self._path.unlink(missing_ok=True)

    def save(self, path: Path) -> None:
        if self._path:
            msg = "Cannot save file index entry that was already saved."
            raise RuntimeError(msg)
        self._path = path
        _atomic_write_text(
            path,
            json.dumps(
                {"collection_id": self.collection_id, "file_key": self.file_key}
            ),
        )


class FileSystemClient:
    FILE_INDEX_DIR = "__file_index__"

    def __init__(self, base_path: Path) -> None:
        self._base_path = base_path
        self._base_path.mkdir(exist_ok=True)
        (self._base_path / self.FILE_INDEX_DIR).mkdir(exist_ok=True)

    def _collection_metadata_path(self, collection_id: str) -> Path:
        return self._base_path / collection_id / ".collection.meta.json"

    def _file_index_entry(self, file_id: str) -> FileIndexEntry:
        entry = FileIndexEntry.load(self._base_path / self.FILE_INDEX_DIR / file_id)
        self._migrate_legacy_file(entry.collection_id, entry.file_key)
        return entry

    def _file_metadata_path(self, collection_id: str, file_key: str) -> Path:
        return self._base_path / collection_id / f"{_escape(file_key)}.file.meta.json"

    def _file_data_path(self, collection_id: str, file_key: str) -> Path:
        return self._base_path / collection_id / f"{_escape(file_key)}.file.data"

    def _migrate_legacy_file(self, collection_id: str, file_key: str) -> None:
        new_meta = self._file_metadata_path(collection_id, file_key)
        if new_meta.exists():
            return
        legacy_stem = _legacy_escape(file_key)
        if legacy_stem == _escape(file_key):
            return
        col_dir = self._base_path / collection_id
        legacy_meta = col_dir / f"{legacy_stem}.file.meta.json"
        if not legacy_meta.is_file():
            return
        if FileSystemFileMetadata.load(legacy_meta).file_key != file_key:
            return
        legacy_meta.replace(new_meta)
        legacy_data = col_dir / f"{legacy_stem}.file.data"
        new_data = self._file_data_path(collection_id, file_key)
        if legacy_data.is_file() and not new_data.exists():
            legacy_data.replace(new_data)

    def _document_path(self, collection_id: str, document_key: str) -> Path:
        return self._base_path / collection_id / f"{_escape(document_key)}.doc.json"

    def _resolve_document_path(self, collection_id: str, document_key: str) -> Path:
        path = self._document_path(collection_id, document_key)
        if path.exists():
            return path
        col_dir = self._base_path / collection_id
        legacy_path = col_dir / f"{document_key}.doc.json"
        if legacy_path != path and legacy_path.is_file():
            try:
                legacy_path.resolve().relative_to(col_dir.resolve())
            except ValueError:
                return path
            path.parent.mkdir(parents=True, exist_ok=True)
            legacy_path.replace(path)
        return path

    def _document_path_from_id(self, document_id: str) -> Path:
        return self._base_path / (document_id + ".doc.json")

    def _ensure_collection_metadata(
        self, collection_id: str, collection_key: str
    ) -> FileSystemCollectionMetadata:
        metadata_path = self._collection_metadata_path(collection_id)
        if metadata_path.exists():
            return FileSystemCollectionMetadata.load(metadata_path)

        metadata = FileSystemCollectionMetadata(
            collection_id=collection_id, collection_key=collection_key, tags=[]
        )
        metadata.save(metadata_path)
        return metadata

    def collection_reference(
        self, collection_key: str, parent_collection_id: str | None = None
    ) -> CollectionIdentifier:
        collection_relpath = (
            Path(parent_collection_id) / collection_key
            if parent_collection_id is not None
            else Path(collection_key)
        )
        collection_id = str(collection_relpath)
        collection_path = self._base_path / collection_relpath
        collection_path.mkdir(parents=True, exist_ok=True)
        return CollectionIdentifier(id=collection_id, key=collection_key)

    def collection_delete(self, collection_id: str) -> None:
        col_path = self._base_path / collection_id
        if not col_path.exists() or not col_path.is_dir():
            raise ParentCollectionNotFoundError(collection_id=collection_id)

        for item in col_path.iterdir():
            if item.name == ".collection.meta.json":
                continue
            if (
                item.is_dir()
                or item.name.endswith(".doc.json")
                or item.name.endswith(".file.meta.json")
            ):
                raise CollectionNotEmptyError(collection_id=collection_id)

        metadata_path = self._collection_metadata_path(collection_id)
        metadata_path.unlink(missing_ok=True)
        col_path.rmdir()

    def collection_collections(
        self,
        collection_key: str,
        end_cursor: str,  # noqa: ARG002
        tag: Tag | None,
    ) -> tuple[list[CollectionIdentifier], bool, str]:
        col_path = self._base_path / collection_key
        if not col_path.exists():
            return [], False, ""

        collections: list[CollectionIdentifier] = []
        for item in col_path.iterdir():
            if item.is_dir():
                col_id = str(item.relative_to(self._base_path))

                if tag is not None:
                    metadata_path = self._collection_metadata_path(col_id)
                    if metadata_path.exists():
                        metadata = FileSystemCollectionMetadata.load(metadata_path)
                        if not metadata.tag_matches(tag):
                            continue
                    else:
                        continue

                collections.append(CollectionIdentifier(id=col_id, key=item.name))

        return sorted(collections, key=lambda c: c.id), False, ""

    def collection_documents(  # noqa: PLR0913, C901, PLR0912
        self,
        collection_id: str,
        end_cursor: str,  # noqa: ARG002
        tag: Tag | None,
        *,
        include_data: bool = False,
        include_tags: bool = False,
        fields: list[str] | None = None,
        exclude_fields: list[str] | None = None,
        order_by: str | None = None,
        keys: list[str] | None = None,
        tags: list[Tag] | None = None,
        page_size: int | None = None,  # noqa: ARG002
    ) -> tuple[list[CollectionDocumentIdentifier], bool, str]:
        if fields and exclude_fields:
            msg = "fields and exclude_fields cannot both be specified."
            raise ValueError(msg)

        col_path = self._base_path / collection_id
        if not col_path.exists():
            return [], False, ""

        required_tags: list[Tag] = []
        if tag is not None:
            required_tags.append(tag)
        if tags:
            required_tags.extend(tags)

        keys_set = set(keys) if keys is not None else None
        effective_include_data = include_data or bool(fields) or bool(exclude_fields)

        results: list[CollectionDocumentIdentifier] = []
        for doc_path in col_path.iterdir():
            if not doc_path.name.endswith(".doc.json"):
                continue

            doc = FileSystemCollectionDocument.load(doc_path)

            if required_tags and not all(doc.tag_matches(t) for t in required_tags):
                continue

            raw_stem = doc_path.name.removesuffix(".doc.json")
            doc_key = _unescape(raw_stem)
            if keys_set is not None and doc_key not in keys_set:
                continue

            expected_stem = _escape(doc_key)
            resolved_path = doc_path
            if raw_stem != expected_stem:
                migrated_path = col_path / f"{expected_stem}.doc.json"
                if not migrated_path.exists():
                    doc_path.replace(migrated_path)
                    resolved_path = migrated_path
                    raw_stem = expected_stem
            doc_id = str(resolved_path.relative_to(self._base_path).with_name(raw_stem))
            created_at, updated_at = doc.timestamps(resolved_path)

            encoded_data: str | None = None
            if effective_include_data:
                projected = _project_dict(
                    doc.data, fields=fields, exclude_fields=exclude_fields
                )
                encoded_data = dict_to_base64(projected)

            results.append(
                CollectionDocumentIdentifier(
                    id=doc_id,
                    key=doc_key,
                    data=encoded_data,
                    tags=({t.key: t.value for t in doc.tags} if include_tags else None),
                    created_at=created_at,
                    updated_at=updated_at,
                )
            )

        epoch = datetime.fromtimestamp(0, tz=timezone.utc)
        if order_by == "UPDATED_AT_DESC":
            results.sort(key=lambda d: (d.updated_at or epoch, d.id), reverse=True)
        elif order_by == "CREATED_AT_DESC":
            results.sort(key=lambda d: (d.created_at or epoch, d.id), reverse=True)
        elif order_by == "KEY_ASC":
            results.sort(key=lambda d: (d.key, d.id))
        else:
            results.sort(key=lambda d: d.id)

        return results, False, ""

    def collection_files(
        self,
        collection_id: str,
        end_cursor: str,  # noqa: ARG002
        tag: Tag | None,
        *,
        key_prefix: str | None = None,
    ) -> tuple[list[CollectionFileIdentifier], bool, str]:
        col_path = self._base_path / collection_id
        if not col_path.exists():
            return [], False, ""

        files: list[CollectionFileIdentifier] = []
        for file_path in col_path.iterdir():
            if not file_path.name.endswith(".file.meta.json"):
                continue

            meta = FileSystemFileMetadata.load(file_path)

            if tag and not meta.tag_matches(tag):
                # skips files that do not match tag input, if it is given
                continue

            if key_prefix and not meta.file_key.startswith(key_prefix):
                continue

            files.append(CollectionFileIdentifier(id=meta.file_id, key=meta.file_key))

        return files, False, ""

    def collection_tags(self, collection_id: str) -> list[Tag]:
        metadata_path = self._collection_metadata_path(collection_id)
        if not metadata_path.exists():
            return []

        metadata = FileSystemCollectionMetadata.load(metadata_path)
        return metadata.reference_tags()

    def collection_tag_add(self, collection_id: str, tag: Tag) -> None:
        collection_key = collection_id.split("/")[-1]
        metadata = self._ensure_collection_metadata(collection_id, collection_key)

        if not metadata.tag_matches(tag):
            metadata.tags.append(Tag(key=tag.key, value=tag.value))
            metadata.save(self._collection_metadata_path(collection_id))

    def collection_tag_delete(self, collection_id: str, tag_key: str) -> None:
        metadata_path = self._collection_metadata_path(collection_id)
        if not metadata_path.exists():
            return

        metadata = FileSystemCollectionMetadata.load(metadata_path)
        metadata.tags = [tag for tag in metadata.tags if tag.key != tag_key]
        metadata.save(metadata_path)

    def document_reference(
        self, collection_id: str, document_key: str
    ) -> CollectionDocumentIdentifier | None:
        path = self._resolve_document_path(collection_id, document_key)
        if not path.exists():
            return None

        doc = FileSystemCollectionDocument.load(path)
        created_at, updated_at = doc.timestamps(path)
        doc_id = str(Path(collection_id) / _escape(document_key))
        return CollectionDocumentIdentifier(
            id=doc_id,
            key=document_key,
            created_at=created_at,
            updated_at=updated_at,
        )

    def document_get(
        self,
        document_id: str,
        *,
        fields: list[str] | None = None,
        exclude_fields: list[str] | None = None,
    ) -> str | None:
        path = self._document_path_from_id(document_id)
        if not path.exists():
            return None

        doc = FileSystemCollectionDocument.load(path)
        projected = _project_dict(
            doc.data, fields=fields, exclude_fields=exclude_fields
        )
        return dict_to_base64(projected)

    def document_timestamps(
        self, document_id: str
    ) -> tuple[datetime | None, datetime | None] | None:
        path = self._document_path_from_id(document_id)
        if not path.exists():
            return None

        doc = FileSystemCollectionDocument.load(path)
        return doc.timestamps(path)

    def document_exists(self, document_id: str) -> bool:
        return self._document_path_from_id(document_id).exists()

    def document_tags(self, document_id: str) -> dict[str, str] | None:
        path = self._document_path_from_id(document_id)
        if not path.exists():
            return None

        doc = FileSystemCollectionDocument.load(path)
        return {tag.key: tag.value for tag in doc.tags}

    def document_set(
        self, collection_id: str, document_key: str, encoded_data: str
    ) -> None:
        path = self._resolve_document_path(collection_id, document_key)
        data = base64_to_dict(encoded_data)
        now_iso = datetime.now(timezone.utc).isoformat()
        if path.exists():
            doc = FileSystemCollectionDocument.load(path)
            created_at, _ = doc.timestamps(path)
            doc.data = data
            doc.created_at = created_at.isoformat()
            doc.updated_at = now_iso
        else:
            doc = FileSystemCollectionDocument(
                data, [], created_at=now_iso, updated_at=now_iso
            )
        doc.save(path)

    def document_patch(
        self, collection_id: str, document_key: str, patch_data: str
    ) -> CollectionDocumentIdentifier | None:
        path = self._resolve_document_path(collection_id, document_key)
        patch = base64_to_dict(patch_data)
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        if path.exists():
            doc = FileSystemCollectionDocument.load(path)
            created_at, _ = doc.timestamps(path)
            doc.data = _apply_merge_patch(doc.data, patch)
            doc.created_at = created_at.isoformat()
            doc.updated_at = now_iso
        else:
            created_at = now
            doc = FileSystemCollectionDocument(
                _apply_merge_patch({}, patch),
                [],
                created_at=now_iso,
                updated_at=now_iso,
            )
        doc.save(path)
        doc_id = str(Path(collection_id) / _escape(document_key))
        return CollectionDocumentIdentifier(
            id=doc_id,
            key=document_key,
            created_at=created_at,
            updated_at=now,
        )

    def document_delete(self, document_id: str) -> None:
        doc_path = self._document_path_from_id(document_id)
        if not doc_path.exists():
            return

        doc_path.unlink()

    def document_tag_add(self, document_id: str, tag: Tag) -> None:
        doc_path = self._document_path_from_id(document_id)
        if not doc_path.exists():
            return

        doc = FileSystemCollectionDocument.load(doc_path)
        doc.tags.append(Tag(key=tag.key, value=tag.value))
        doc.save(doc_path)

    def document_tag_delete(self, document_id: str, tag_key: str) -> None:
        doc_path = self._document_path_from_id(document_id)
        if not doc_path.exists():
            return

        doc = FileSystemCollectionDocument.load(doc_path)
        doc.tags = [tag for tag in doc.tags if tag.key != tag_key]
        doc.save(doc_path)

    def file_reference(
        self, collection_id: str, file_key: str
    ) -> CollectionFileIdentifier | None:
        self._migrate_legacy_file(collection_id, file_key)
        meta_path = self._file_metadata_path(collection_id, file_key)
        if meta_path.exists():
            meta = FileSystemFileMetadata.load(meta_path)
        else:
            file_id = _escape(collection_id + "_" + file_key)
            index_entry = FileIndexEntry(collection_id=collection_id, file_key=file_key)
            index_entry.save(self._base_path / self.FILE_INDEX_DIR / file_id)
            meta = FileSystemFileMetadata(file_id=file_id, file_key=file_key, tags=[])
            meta.save(self._file_metadata_path(collection_id, file_key))

        return CollectionFileIdentifier(id=meta.file_id, key=file_key)

    def file_lookup(
        self, collection_id: str, file_key: str
    ) -> CollectionFileIdentifier | None:
        if not (self._base_path / collection_id).is_dir():
            raise ParentCollectionNotFoundError(collection_id=collection_id)
        self._migrate_legacy_file(collection_id, file_key)
        meta_path = self._file_metadata_path(collection_id, file_key)
        if not meta_path.exists():
            return None
        meta = FileSystemFileMetadata.load(meta_path)
        return CollectionFileIdentifier(id=meta.file_id, key=file_key)

    def file_read_span(
        self, file: CollectionFileIdentifier, span: ByteSpan
    ) -> bytes | None:
        try:
            index_entry = self._file_index_entry(file.id)
            data_path = self._file_data_path(
                index_entry.collection_id, index_entry.file_key
            )
            with data_path.open("rb") as f:
                if span.suffix is not None:
                    size = os.fstat(f.fileno()).st_size
                    f.seek(max(0, size - span.suffix))
                    return f.read()
                f.seek(span.start)
                if span.end is None:
                    return f.read()
                return f.read(span.end - span.start)
        except FileNotFoundError:
            return None

    def file_tags(self, file_id: str) -> dict[str, str] | None:
        try:
            index_entry = self._file_index_entry(file_id)
        except FileNotFoundError:
            return None

        meta_path = self._file_metadata_path(
            index_entry.collection_id, index_entry.file_key
        )

        if not meta_path.exists():
            return None

        meta = FileSystemFileMetadata.load(meta_path)
        return {tag.key: tag.value for tag in meta.tags}

    def file_delete(self, file_id: str) -> None:
        index_entry = self._file_index_entry(file_id)
        meta_path = self._file_metadata_path(
            index_entry.collection_id, index_entry.file_key
        )
        data_path = self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        )

        if not meta_path.exists():
            index_entry.remove()
            return

        meta_path.unlink(missing_ok=True)
        data_path.unlink(missing_ok=True)
        index_entry.remove()

    def file_tag_add(self, file_id: str, tag: Tag) -> None:
        index_entry = self._file_index_entry(file_id)
        meta_path = self._file_metadata_path(
            index_entry.collection_id, index_entry.file_key
        )
        if not meta_path.exists():
            return

        meta = FileSystemFileMetadata.load(meta_path)
        if not meta.tag_matches(tag):
            meta.tags.append(Tag(key=tag.key, value=tag.value))
        meta.save(meta_path)

    def file_delete_tag(self, file_id: str, tag_key: str) -> None:
        index_entry = self._file_index_entry(file_id)
        meta_path = self._file_metadata_path(
            index_entry.collection_id, index_entry.file_key
        )
        if not meta_path.exists():
            return

        meta = FileSystemFileMetadata.load(meta_path)
        meta.tags = [tag for tag in meta.tags if tag.key != tag_key]
        meta.save(meta_path)

    def file_read_text(self, file_id: str) -> str:
        index_entry = self._file_index_entry(file_id)
        data_path = self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        )
        return data_path.read_text()

    def file_read_bytes(self, file_id: str) -> bytes:
        index_entry = self._file_index_entry(file_id)
        data_path = self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        )
        return data_path.read_bytes()

    def file_download_url(
        self,
        file_id: str,
        download_filename: str | None = None,  # noqa: ARG002
    ) -> str | None:
        try:
            index_entry = self._file_index_entry(file_id)
        except FileNotFoundError:
            return None
        data_path = self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        )
        if not data_path.exists():
            return None
        return data_path.resolve().as_uri()

    def file_metadata(self, file_id: str) -> CollectionFileMetadata | None:
        try:
            index_entry = self._file_index_entry(file_id)
        except FileNotFoundError:
            return None
        data_path = self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        )
        if not data_path.exists():
            return None
        st = data_path.stat()
        return CollectionFileMetadata(
            size_bytes=st.st_size,
            etag=f"{st.st_size:x}-{st.st_mtime_ns:x}",
            download_url=data_path.resolve().as_uri(),
        )

    def file_read_range(
        self, file_id: str, start: int, end: int | None = None
    ) -> bytes:
        if start < 0:
            msg = f"Range start must be >= 0, got {start}"
            raise ValueError(msg)
        if end is not None and end < start:
            msg = f"Range end ({end}) must be >= start ({start})"
            raise ValueError(msg)

        index_entry = self._file_index_entry(file_id)
        data_path = self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        )
        with data_path.open("rb") as f:
            f.seek(start)
            if end is None:
                return f.read()
            return f.read(end - start + 1)

    def file_range_reader(
        self,
        file_id: str,
        initial_url: str | None = None,  # noqa: ARG002
        etag: str | None = None,
    ) -> tuple[Callable[[int, int | None], bytes], Callable[[], None]]:
        def _read(start: int, end: int | None = None) -> bytes:
            if etag:
                current = self.file_metadata(file_id)
                if current is None or current.etag != etag:
                    msg = f"File changed while reading (ETag {etag} no longer matches)"
                    raise OSError(msg)
            return self.file_read_range(file_id, start, end)

        def _close() -> None:
            return None

        return _read, _close

    def file_save(self, file_id: str, data: bytes | str) -> None:
        index_entry = self._file_index_entry(file_id)
        data_path = self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        )
        if isinstance(data, bytes):
            _atomic_write_bytes(data_path, data)
        else:
            _atomic_write_text(data_path, data)

    def file_open(self, file_id: str) -> BinaryIO:
        index_entry = self._file_index_entry(file_id)
        data_path = self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        )
        return data_path.open("rb")

    def file_exists(self, file_id: str) -> bool:
        try:
            index_entry = self._file_index_entry(file_id)
        except FileNotFoundError:
            return False

        return self._file_data_path(
            index_entry.collection_id, index_entry.file_key
        ).exists()


def _escape(key: str) -> str:
    return quote(key, safe="._-")


def _legacy_escape(key: str) -> str:
    return key.replace("/", "__")


def _unescape(encoded: str) -> str:
    return unquote(encoded)
