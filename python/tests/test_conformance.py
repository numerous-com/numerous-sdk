"""Shared polyglot conformance tests for the Python SDK."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from numerous._client.factory import _DEFAULT_NUMEROUS_API_URL
from numerous._client.graphql.client import Client as GQLClient
from numerous._client.graphql_client import COLLECTED_OBJECTS_NUMBER, GraphQLClient
from numerous._utils.jsonbase64 import base64_to_dict, dict_to_base64
from numerous._utils.local import local_user
from numerous.collections._client import ByteSpan, CollectionFileIdentifier
from numerous.collections.bulk.helpers import _is_valid_collection_key
from numerous.collections.bulk.ignore import _load_ignore_patterns, _should_ignore_path
from numerous.collections.bulk.main import DEFAULT_DOCUMENT_SUFFIX, DEFAULT_IGNORE_FILE
from numerous.collections.collection import collection
from numerous.mcp import caller_from_headers
from numerous.mcp.caller import (
    HEADER_API_KEY_ID,
    HEADER_API_KEY_NAME,
    HEADER_AUTH_TYPE,
    HEADER_ORGANIZATION_ID,
    HEADER_ORGANIZATION_NAME,
    HEADER_ORGANIZATION_SLUG,
    HEADER_USER_EMAIL,
    HEADER_USER_ID,
    HEADER_USER_NAME,
    USER_INFO_COOKIE_NAME,
)
from numerous.organization.organization import Organization
from numerous.session.session import Session, encode_user_info
from numerous.tasks.serialization import (
    deserialize_task_inputs,
    deserialize_task_output,
    serialize_task_inputs,
    serialize_task_output,
    serialize_task_progress,
)
from numerous.tasks.store import PlatformTaskStore


_REPO_ROOT = Path(__file__).resolve().parents[2]
_CONFORMANCE_DIR = _REPO_ROOT / "conformance"


def _load_json(*parts: str) -> dict[str, Any]:
    path = _CONFORMANCE_DIR.joinpath(*parts)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_conformance_contract_constants() -> None:
    contract = _load_json("contract.json")
    assert contract["default_api_url"] == _DEFAULT_NUMEROUS_API_URL
    assert contract["page_size"] == COLLECTED_OBJECTS_NUMBER
    assert contract["default_ignore_file"] == DEFAULT_IGNORE_FILE
    assert contract["default_document_suffix"] == DEFAULT_DOCUMENT_SUFFIX
    assert contract["user_info_cookie_name"] == USER_INFO_COOKIE_NAME
    headers = contract["headers"]
    assert headers["auth_type"] == HEADER_AUTH_TYPE
    assert headers["user_id"] == HEADER_USER_ID
    assert headers["user_email"] == HEADER_USER_EMAIL
    assert headers["user_name"] == HEADER_USER_NAME
    assert headers["organization_id"] == HEADER_ORGANIZATION_ID
    assert headers["organization_slug"] == HEADER_ORGANIZATION_SLUG
    assert headers["organization_name"] == HEADER_ORGANIZATION_NAME
    assert headers["api_key_id"] == HEADER_API_KEY_ID
    assert headers["api_key_name"] == HEADER_API_KEY_NAME
    assert local_user.id == contract["local_user"]["id"]
    assert local_user.name == contract["local_user"]["name"]
    assert local_user.email == contract["local_user"]["email"]


def test_conformance_base64_json() -> None:
    vec = _load_json("vectors", "base64_json.json")
    for case in vec["valid"]:
        encoded = dict_to_base64(case["data"])
        assert base64_to_dict(encoded) == case["data"]
    for case in vec["invalid_base64_payloads"]:
        with pytest.raises(TypeError):
            base64_to_dict(case["base64"])


def test_conformance_collection_keys() -> None:
    vec = _load_json("vectors", "collection_keys.json")
    for case in vec["cases"]:
        assert _is_valid_collection_key(case["key"]) is case["valid"], case["key"]


def test_conformance_bulk_ignore(tmp_path: Path) -> None:
    vec = _load_json("vectors", "bulk_ignore.json")
    ignore_file = tmp_path / ".numerous-ignore"
    ignore_file.write_text("\n".join(vec["ignore_lines"]), encoding="utf-8")
    patterns = _load_ignore_patterns(ignore_file)

    for case in vec["cases"]:
        target = tmp_path / case["path"]
        if case["is_dir"]:
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x", encoding="utf-8")
        assert _should_ignore_path(target, patterns, tmp_path) is case["ignored"], case[
            "path"
        ]


def test_conformance_tasks_serialization() -> None:
    vec = _load_json("vectors", "tasks_serialization.json")
    for case in vec["base64_roundtrip"]:
        assert (
            deserialize_task_inputs(serialize_task_inputs(case["data"])) == case["data"]
        )
        assert (
            deserialize_task_output(serialize_task_output(case["data"])) == case["data"]
        )

    for case in vec["deserialize_fallbacks"]:
        assert deserialize_task_inputs(case["raw"]) == case["expected"], case["name"]

    for case in vec["progress_valid"]:
        res = serialize_task_progress(case["fraction"], message=case["message"])
        assert res["value"] == pytest.approx(case["expected_percent"])
        if case["message"] is not None:
            assert res["message"] == case["message"]

    for bad in vec["progress_invalid"]:
        with pytest.raises(ValueError, match="Progress value must be between 0 and 1"):
            serialize_task_progress(bad)

    store = PlatformTaskStore(client=None, organization_slug="o", deploy_id="d")  # type: ignore[arg-type]
    for case in vec["status_mapping"]:
        mapped = store._map_status(case["backend_status"], case["exit_code"])  # noqa: SLF001
        assert mapped.value == case["expected"]


def test_conformance_session_cookies() -> None:
    vec = _load_json("vectors", "headers_and_cookies.json")
    for case in vec["user_info_cookie_cases"]:
        encoded = encode_user_info(case["user_id"], case["user_full_name"])

        class _StaticCookies:
            def __init__(self, cookie_val: str) -> None:
                self._val = cookie_val

            def cookies(self) -> dict[str, Any]:
                return {"numerous_user_info": self._val}

        sess = Session(_StaticCookies(encoded))
        assert sess.user.id == case["user_id"]
        assert sess.user.name == case["user_full_name"]


def test_conformance_mcp_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    vec = _load_json("vectors", "headers_and_cookies.json")
    for case in vec["caller_cases"]:
        monkeypatch.delenv("NUMEROUS_ORGANIZATION_ID", raising=False)
        if case["local_mode"]:
            monkeypatch.delenv("NUMEROUS_API_URL", raising=False)
        else:
            monkeypatch.setenv("NUMEROUS_API_URL", "https://api.numerous.com/query")

        if case["expect_error"]:
            with pytest.raises(ValueError, match="."):
                caller_from_headers(case["headers"], cookies=case["cookies"])
        else:
            caller = caller_from_headers(case["headers"], cookies=case["cookies"])
            expected = case["expected"]
            assert caller.auth_type == expected["auth_type"], case["name"]
            assert (caller.user.id if caller.user else None) == expected[
                "user_id"
            ], case["name"]
            assert (caller.user.name if caller.user else None) == expected[
                "user_name"
            ], case["name"]
            assert (caller.user.email if caller.user else None) == expected[
                "user_email"
            ], case["name"]
            assert caller.organization_id == expected["organization_id"], case["name"]
            assert caller.organization_slug == expected["organization_slug"], case[
                "name"
            ]
            assert caller.organization_name == expected["organization_name"], case[
                "name"
            ]
            assert caller.api_key_id == expected["api_key_id"], case["name"]
            assert caller.api_key_name == expected["api_key_name"], case["name"]


def test_conformance_live_mock_server() -> None:
    server_url = os.getenv("NUMEROUS_CONFORMANCE_SERVER_URL")
    if not server_url:
        pytest.skip("NUMEROUS_CONFORMANCE_SERVER_URL is not set")

    gql = GQLClient(url=f"{server_url}/query")
    client = GraphQLClient(gql, "org-1", "conformance-token")

    root = collection("root", _client=client)
    assert root.id == "col-root"
    assert root.tags == {"env": "conformance"}
    assert [c.key for c in root.collections()] == ["alpha", "beta"]
    assert [d.key for d in root.documents()] == ["d1", "d2"]

    f = root.file("file-1")
    assert f.read_text() == "hello conformance 0123456789"

    f_new = root.file("file-py-upload")
    f_new.save("uploaded-by-python")
    assert f_new.read_text() == "uploaded-by-python"

    assert root.find_file("no-such-key") is None
    found = client.file_lookup(root.id, "file-1")
    assert found is not None
    assert client.file_read_span(found, ByteSpan(suffix=4)) == b"6789"
    assert client.file_read_span(found, ByteSpan(6, 10)) == b"conf"
    missing = CollectionFileIdentifier(
        "nope", "nope", download_url=f"{server_url}/download/nope"
    )
    assert client.file_read_span(missing, ByteSpan()) is None
    assert [f.key for f in root.files(key_prefix="file-py")] == ["file-py-upload"]

    org = Organization("org-1", _client=client)
    assert org.slug == "conformance-org"

    store = PlatformTaskStore(client, "conformance-org", "deploy-1")
    assert [d.id for d in store.list_task_definitions()] == ["sim-task"]
    instances = store.list_task_instances("sim-task")
    assert len(instances) == 1
    assert instances[0].result == 42  # noqa: PLR2004
