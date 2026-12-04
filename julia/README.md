# Numerous.jl

Official Julia SDK for the [Numerous](https://numerous.com) platform with feature parity to the Python SDK.

## Features

- **Collections, Documents & Files**: Hierarchical collections, cursor-paginated listing (`Channel`-backed), batch document reads (`include_data`, `include_tags`), Base64-JSON documents, presigned file uploads/downloads with retry and byte-range reads (`read_range`), tags, and empty-collection deletion.
- **Local Filesystem Fallback**: Automatically falls back to a crash-safe local `FileSystemClient` (atomic writes, collision-free percent-encoding) when `NUMEROUS_ORGANIZATION_ID` / `NUMEROUS_API_ACCESS_TOKEN` are not set.
- **Bulk Sync**: `bulk_upload` and `bulk_download` with `.numerous-ignore` gitignore-style pattern matching and collection key validation.
- **Tasks**: Local (`Threads.@spawn` + `task_local_storage()`) and platform (`NUMEROUS_EXECUTOR=NUMEROUS_PLATFORM_EXECUTOR`) task execution, `@numerous_task`, `TaskController` (progress, messages, output, cooperative stop), and `get_task_logs`.
- **Organization & Deployment**: Cached `Organization` slug lookup (5-minute TTL) and `get_deployment_id_from_env`.
- **Sessions, Users, MCP & Agent UI Bridge**: Proxy-verified `Session` / `User` cookie & header parsing, `CallerIdentity` (`X-Numerous-*` headers), thread-safe `UISessionStore`, `HTTP.Request` helpers, and XSS-safe `agent_context_script`.

## Installation

From the monorepo subdirectory:

```julia
using Pkg
Pkg.add(url="https://github.com/numerous-com/numerous-sdk", subdir="julia")
```

## Quick Start

```julia
using Numerous

# Collections, documents, and files (uses local filesystem automatically if not deployed)
col = collection("projects")
doc = document(col, "config")
set_doc!(doc, Dict("model" => "v1", "threshold" => 0.85))
data = get_doc(doc)

f = file(col, "results.csv")
save!(f, "x,y\n1,2\n")
text = read_text(f)

# Proxy-verified session & MCP caller identity from HTTP.Request
session = session_from_request(req)
caller = caller_from_request(req)

# Publish live UI context to the Numerous Agent UI bridge
script_html = agent_context_script(Dict("selected_run" => "run-42"))
```

## Development & Testing

```bash
cd julia
julia --project=. -e 'using Pkg; Pkg.test(; coverage=true)'
```
