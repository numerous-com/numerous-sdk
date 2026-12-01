from pathlib import Path

from graphql import build_schema, parse, validate


_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCHEMA_PATH = _REPO_ROOT / "shared" / "schema.gql"
_QUERIES_PATH = _REPO_ROOT / "python" / "queries.gql"


def test_python_queries_are_valid_against_shared_schema() -> None:
    schema = build_schema(_SCHEMA_PATH.read_text(encoding="utf-8"))
    document = parse(_QUERIES_PATH.read_text(encoding="utf-8"))

    errors = validate(schema, document)

    assert document.definitions
    assert errors == [], [str(err) for err in errors]
