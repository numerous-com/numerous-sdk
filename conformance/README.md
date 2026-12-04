# Numerous Polyglot SDK Conformance Contract

This directory defines the **single source of truth** for wire behavior, data
serialization, error handling, and cross-SDK interoperability across all Numerous
language SDKs (Python, Julia, and upcoming Node/TypeScript, Go, and Rust).

## Components

1. **`contract.json`** — Canonical environment variable names, HTTP headers,
   cookie name, default API URL, page size, and bulk sync defaults.
2. **`vectors/*.json`** — Language-agnostic test vectors enforced by every SDK's
   conformance test runner:
   - `base64_json.json` — `Base64JSON` encoding/decoding and non-object rejection.
   - `collection_keys.json` — Valid and invalid collection/document/file key rules.
   - `bulk_ignore.json` — `.numerous-ignore` gitignore/gitwildmatch matching rules.
   - `tasks_serialization.json` — Task input/output decoding, progress `0..1` ↔ `0..100`
     scaling, and backend workload status + exit-code mapping.
   - `headers_and_cookies.json` — Proxy-verified `X-Numerous-*` headers, cookie
     decoding, `user` vs `api_key` caller identity, and local fallback rules.
   - `agent_bridge.json` — XSS-safe JSON escaping and `<script>` generation for
     `window.__numerousAgentContext` / `window.__numerousAgent` (currently scoped
     to Julia in `contract.json` until Python implements the Agent UI bridge).
3. **`mock-server/`** — Lightweight Go HTTP server reusing `gqlparser/v2` to:
   - Mechanically validate **every SDK's GraphQL operations** against
     `shared/schema.gql` (`go test ./conformance/...`) and enforce cross-SDK
     operation parity (`go test -tags conformance ./conformance/...`).
   - Serve a live local GraphQL + presigned S3 HTTP endpoint (with cursor
     pagination, union errors, `Range` reads, and transient `429/503/403` fault
     injection) that every SDK's wire conformance tests execute against in CI.
4. **Cross-SDK `FileSystemClient` Interop** — Enforced in CI (`.github/workflows/conformance.yml`):
   Python writes collections/documents/files to a shared directory → Julia reads
   them, and Julia writes → Python reads them.

## Adding a New SDK to the Polyglot Contract

1. Implement a test runner in `<lang>/` that loads `conformance/contract.json`
   and all `conformance/vectors/*.json` files.
2. Run your SDK's wire integration tests against `conformance/mock-server`
   (configured via `NUMEROUS_CONFORMANCE_SERVER_URL`).
3. Register your SDK's GraphQL query definitions in
   `conformance/mock-server/schema_check_test.go` so schema drift fails CI.
4. Add your SDK's matrix entry and cross-SDK filesystem interop step to
   `.github/workflows/conformance.yml`.
