from pathlib import Path

from graphql import OperationDefinitionNode, build_schema, parse, validate


_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCHEMA_PATH = _REPO_ROOT / "shared" / "schema.gql"
_QUERIES_PATH = _REPO_ROOT / "python" / "queries.gql"


def test_python_queries_are_valid_against_shared_schema() -> None:
    schema = build_schema(_SCHEMA_PATH.read_text(encoding="utf-8"))
    document = parse(_QUERIES_PATH.read_text(encoding="utf-8"))

    errors = validate(schema, document)

    assert errors == [], [str(err) for err in errors]


def test_python_queries_have_unique_operation_names() -> None:
    document = parse(_QUERIES_PATH.read_text(encoding="utf-8"))
    operations = [
        definition
        for definition in document.definitions
        if isinstance(definition, OperationDefinitionNode)
    ]

    assert operations
    names = [op.name.value for op in operations if op.name is not None]
    assert len(names) == len(operations), "All GraphQL operations must be named"
    assert len(names) == len(set(names)), "GraphQL operation names must be unique"
