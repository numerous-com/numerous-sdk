# Julia SDK (`Numerous.jl`)

`Numerous.jl` is the official Julia SDK for the Numerous platform, providing full
feature parity with the Python SDK using idiomatic Julia multiple dispatch,
`Channel`-backed pagination, `do`-block file I/O, and `task_local_storage()`.

- **Supported Julia versions**: Julia `1.10` (LTS) and `1.11+` / `1.12`.
- **Dependencies**: Pure Julia (`HTTP.jl`, `JSON3.jl`, stdlibs). No C/Rust FFI or
  BinaryBuilder JLL overhead.

## Installation

Add `Numerous.jl` directly from the `numerous-sdk` monorepo subdirectory:

```julia
using Pkg
Pkg.add(url="https://github.com/numerous-com/numerous-sdk", subdir="julia")
```

## Collections, Documents, Files & Bulk Sync

When `NUMEROUS_ORGANIZATION_ID` and `NUMEROUS_API_ACCESS_TOKEN` are set (automatically
injected on the Numerous Platform), `Numerous.jl` connects to the GraphQL API.
Otherwise, it automatically falls back to a crash-safe local `FileSystemClient`
rooted at `NUMEROUS_COLLECTIONS_BASE_PATH` (default `"collections"`), using the
same on-disk layout as the Python SDK so Python and Julia can share local data.

```julia
using Numerous

# Root and nested collections
col = collection("projects")
run_col = collection(col, "run-42")
tag!(run_col, "env", "prod")

# JSON documents (Base64JSON over GraphQL, atomic JSON on local FS)
doc = document(run_col, "summary")
set_doc!(doc, Dict("converged" => true, "iterations" => 128))
data = get_doc(doc)

# Batch listing (avoids N+1 queries on GraphQL)
for d in documents(run_col; include_data = true, include_tags = true)
    println(d.key, " => ", get_doc(d), " tags=", tags(d))
end

# Files (presigned URLs with 30s/300s timeouts, 3x transient retry, and Range reads)
f = file(run_col, "timeseries.csv")
save!(f, "t,y\n0.0,1.0\n0.1,0.95\n")
println(read_text(f))
header_bytes = read_range(f, 0, 3)

open(f) do io
    println("First line: ", readline(io))
end

# Bulk sync (respects .numerous-ignore and .collection-doc.json)
bulk_download(col; local_base_path = "local_dump")
bulk_upload(col; local_base_path = "local_dump")
```

## Tasks

### Standalone task script entrypoint (`run_task_entrypoint`)

For Julia simulation scripts that run both locally (`julia simulate.jl`) and in a
Numerous Platform task container, wrap your entrypoint in `run_task_entrypoint`:

```julia
using Numerous

run_task_entrypoint() do inputs, ctrl
    steps = Int(get(inputs, "steps", 100))
    for i in 1:steps
        should_stop(ctrl) && break
        set_progress!(ctrl, i / steps; message = "Step $(i)/$(steps)")
    end
    return Dict("result" => Dict("steps" => steps, "ok" => true))
end
```

`run_task_entrypoint`:

1. Reads `inputs = get_task_inputs()` from `NUMEROUS_INPUT_DATA` (with fallback to
   `TASK_DATA_INPUT`), transparently decoding both raw UTF-8 JSON (CLI/local) and
   Base64-encoded JSON (Python SDK `run_task`).
2. Obtains a `PlatformTaskController` when `NUMEROUS_TASK_INSTANCE_ID` is set, or a
   `LocalTaskController` when running standalone locally.
3. Automatically calls `set_output!` if the closure returns a `Dict` and
   `set_output!` was not already invoked.

### Registering and running tasks in Julia

```julia
using Numerous

@numerous_task "heavy_compute" function compute(; x = 1)
    ctrl = get_task_controller()
    set_progress!(ctrl, 0.5; message = "Computing")
    set_output!(ctrl, Dict("result" => x * 2))
    return x * 2
end

def = first(list_task_definitions())
inst = run_task(def, Dict("x" => 21); block = true)
println("Result: ", wait_for_completion(inst))

# Fetch remote task logs (platform mode)
logs = get_task_logs(inst.id; last = 100)
```

## Organization, Deployment, Sessions, MCP & Agent UI Bridge

```julia
using HTTP
using Numerous

# Organization (5-min TTL slug cache) & deployment ID
org = organization_from_env()
println("Org slug: ", organization_slug(org))
deploy_id = get_deployment_id_from_env()

# Proxy-verified Session & MCP CallerIdentity from HTTP.Request
function handle(req::HTTP.Request)
    sess = session_from_request(req)
    user = session_user(sess)
    ucol = user_collection(user)

    caller = caller_from_request(req)
    if is_user(caller) && caller.ui_session_id !== nothing
        ui_session_update!(ui_sessions, caller.ui_session_id; active_user = user.id)
    end

    # Publish structured context to the Numerous Agent UI bridge
    script = agent_context_script(Dict("user" => user.name, "collection" => ucol.id))
    return HTTP.Response(200, script)
end
```

## Python ↔ Julia API Cheat Sheet

| Feature | Python SDK (`numerous`) | Julia SDK (`Numerous.jl`) |
|---|---|---|
| Root / nested collection | `collection("a").collection("b")` | `collection(collection("a"), "b")` |
| Delete empty collection | `col.delete()` | `delete!(col)` |
| Document get / set | `doc.get()` / `doc.set({...})` | `get_doc(doc)` / `set_doc!(doc, Dict(...))` |
| Batch list documents | `col.documents(include_data=True, include_tags=True)` | `documents(col; include_data=true, include_tags=true)` |
| File read / range / open | `f.read_text()`, `f.read_range(0, 99)`, `f.open()` | `read_text(f)`, `read_range(f, 0, 99)`, `open(f) do io ... end` |
| File save / presigned URL | `f.save(data)`, `f.presigned_url()` | `save!(f, data)`, `presigned_url(f)` |
| Bulk sync | `bulk_upload(col)`, `bulk_download(col)` | `bulk_upload(col)`, `bulk_download(col)` |
| Task definition | `@task(name="sim")` | `@numerous_task "sim"` / `register_task` |
| Task standalone entrypoint | `get_task_inputs()`, `get_task_controller()` | `run_task_entrypoint() do inputs, ctrl ... end` |
| Task progress & logs | `ctrl.set_progress(0.5, message=...)`, `get_task_logs(...)` | `set_progress!(ctrl, 0.5; message=...)`, `get_task_logs(...)` |
| Session & MCP caller | `get_session(req)`, `caller_from_headers(h, c)` | `session_from_request(req)`, `caller_from_request(req)` |
| Agent UI bridge | `agent_context_script(ctx, actions=...)` | `agent_context_script(ctx; actions=...)` |

## Next Steps

- Walk through the [Python App + Julia Simulation Task tutorial](tutorials/python_app_julia_task.md) (runnable code in `julia/examples/python_app_julia_task/`).
- Learn about local cross-SDK collection sharing and standalone task runs in [Using the SDK locally](using_the_sdk_locally.md).
- See `conformance/README.md` for the shared polyglot conformance contract enforced across Python and Julia in CI.
