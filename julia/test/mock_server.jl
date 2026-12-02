using HTTP
using JSON3
using Sockets
using Base64: base64encode

"""
Stateful local HTTP mock server implementing Numerous's GraphQL API and presigned
S3 upload/download endpoints (including pagination, Range headers, union errors,
and configurable transient HTTP failures for retry testing).
"""
mutable struct MockNumerousServer
    server::HTTP.Server
    base_url::String
    gql_url::String
    lock::ReentrantLock
    requests::Vector{Dict{String,Any}}
    files_data::Dict{String,Vector{UInt8}}
    attempt_counts::Dict{String,Int}
    task_poll_counts::Dict{String,Int}
    task_progress_updates::Vector{Dict{String,Any}}
    task_outputs::Dict{String,String}
    stopped_tasks::Vector{String}
end

function start_mock_server()::MockNumerousServer
    lock_obj = ReentrantLock()
    requests = Dict{String,Any}[]
    files_data = Dict{String,Vector{UInt8}}(
        "file-1" => Vector{UInt8}(codeunits("hello world 0123456789")),
        "file-flaky-dl" => Vector{UInt8}(codeunits("recovered-download-body")),
    )
    attempt_counts = Dict{String,Int}()
    task_poll_counts = Dict{String,Int}()
    task_progress_updates = Dict{String,Any}[]
    task_outputs = Dict{String,String}()
    stopped_tasks = String[]

    port_ref = Ref{Int}(0)

    function handle(req::HTTP.Request)::HTTP.Response
        base = "http://127.0.0.1:$(port_ref[])"
        target = req.target

        if startswith(target, "/upload/")
            fid = target[(length("/upload/") + 1):end]
            attempt = lock(lock_obj) do
                attempt_counts["put:$fid"] = get(attempt_counts, "put:$fid", 0) + 1
                attempt_counts["put:$fid"]
            end
            if fid == "file-flaky-503" && attempt <= 2
                return HTTP.Response(503, "Service Unavailable")
            elseif fid == "file-forbidden-403"
                return HTTP.Response(403, "Forbidden")
            elseif fid == "file-always-503"
                return HTTP.Response(503, "Still down")
            end
            lock(lock_obj) do
                files_data[fid] = Vector{UInt8}(req.body)
            end
            return HTTP.Response(200, "")
        end

        if startswith(target, "/download/")
            fid = target[(length("/download/") + 1):end]
            attempt = lock(lock_obj) do
                attempt_counts["get:$fid"] = get(attempt_counts, "get:$fid", 0) + 1
                attempt_counts["get:$fid"]
            end
            if fid == "file-flaky-dl" && attempt == 1
                return HTTP.Response(429, "Too Many Requests")
            end
            data = lock(lock_obj) do
                get(files_data, fid, nothing)
            end
            data === nothing && return HTTP.Response(404, "Not Found")
            range_hdr = HTTP.header(req, "Range", "")
            if !isempty(range_hdr)
                m = match(r"^bytes=(\d+)-(\d*)$", range_hdr)
                if m !== nothing
                    s = parse(Int, m.captures[1]) + 1
                    e = if isempty(m.captures[2])
                        length(data)
                    else
                        min(length(data), parse(Int, m.captures[2]) + 1)
                    end
                    slice = s <= e && s <= length(data) ? data[s:e] : UInt8[]
                    return HTTP.Response(206, slice)
                end
            end
            return HTTP.Response(200, data)
        end

        if target == "/query"
            auth = HTTP.header(req, "Authorization", "")
            if auth != "Bearer test-token"
                return HTTP.Response(401, "Unauthorized")
            end
            body = JSON3.read(String(req.body))
            op = String(get(body, :operationName, ""))
            vars = get(body, :variables, Dict{String,Any}())
            lock(lock_obj) do
                push!(
                    requests,
                    Dict{String,Any}(
                        "operationName" => op,
                        "query" => String(get(body, :query, "")),
                        "variables" => Numerous._to_plain_value(vars),
                    ),
                )
            end

            resp_data = _dispatch_gql(
                op,
                Numerous._to_plain_value(vars),
                base,
                lock_obj,
                task_poll_counts,
                task_progress_updates,
                task_outputs,
                stopped_tasks,
            )
            if haskey(resp_data, "__http_status__")
                return HTTP.Response(Int(resp_data["__http_status__"]), "Server Error")
            end
            return HTTP.Response(
                200, ["Content-Type" => "application/json"], JSON3.write(resp_data)
            )
        end

        return HTTP.Response(404, "Not Found")
    end

    listener = Sockets.listen(Sockets.localhost, 0)
    _, actual_port = Sockets.getsockname(listener)
    port_ref[] = Int(actual_port)
    srv = HTTP.serve!(handle, Sockets.localhost, actual_port; server = listener)
    base_url = "http://127.0.0.1:$(actual_port)"

    return MockNumerousServer(
        srv,
        base_url,
        base_url * "/query",
        lock_obj,
        requests,
        files_data,
        attempt_counts,
        task_poll_counts,
        task_progress_updates,
        task_outputs,
        stopped_tasks,
    )
end

function stop_mock_server!(m::MockNumerousServer)
    close(m.server)
    return nothing
end

function _dispatch_gql(
    op::String,
    vars::Dict{String,Any},
    base::String,
    lock_obj::ReentrantLock,
    task_poll_counts::Dict{String,Int},
    task_progress_updates::Vector{Dict{String,Any}},
    task_outputs::Dict{String,String},
    stopped_tasks::Vector{String},
)::Dict{String,Any}
    if op == "CollectionCreate"
        key = vars["key"]
        parent_id = get(vars, "parentID", nothing)
        if key == "missing-parent"
            return Dict(
                "data" => Dict(
                    "collectionCreate" => Dict(
                        "__typename" => "CollectionNotFound",
                        "id" => string(parent_id),
                    ),
                ),
            )
        elseif key == "wrong-org"
            return Dict(
                "data" => Dict(
                    "collectionCreate" => Dict(
                        "__typename" => "CollectionOrganizationMismatch",
                        "parentID" => string(parent_id),
                        "parentOrganizationID" => "other-org",
                        "requestedOrganizationID" => vars["organizationID"],
                    ),
                ),
            )
        elseif key == "gql-error"
            return Dict("errors" => [Dict("message" => "Boom GraphQL error")])
        elseif key == "http-500"
            return Dict("__http_status__" => 500)
        end
        cid = parent_id === nothing ? "col-$(key)" : "$(parent_id)/$(key)"
        return Dict(
            "data" => Dict(
                "collectionCreate" =>
                    Dict("__typename" => "Collection", "id" => cid, "key" => key),
            ),
        )
    elseif op == "CollectionDelete"
        cid = vars["id"]
        if cid == "col-missing"
            return Dict(
                "data" => Dict(
                    "collectionDelete" =>
                        Dict("__typename" => "CollectionNotFound", "id" => cid),
                ),
            )
        elseif cid == "col-nonempty"
            return Dict(
                "data" => Dict(
                    "collectionDelete" =>
                        Dict("__typename" => "CollectionNotEmpty", "id" => cid),
                ),
            )
        end
        return Dict(
            "data" => Dict(
                "collectionDelete" =>
                    Dict("__typename" => "Collection", "id" => cid, "key" => cid),
            ),
        )
    elseif op == "CollectionTags"
        cid = vars["collectionID"]
        if cid == "col-missing"
            return Dict(
                "data" => Dict(
                    "collection" =>
                        Dict("__typename" => "CollectionNotFound", "id" => cid),
                ),
            )
        end
        return Dict(
            "data" => Dict(
                "collection" => Dict(
                    "__typename" => "Collection",
                    "id" => cid,
                    "key" => "root",
                    "tags" => [Dict("key" => "env", "value" => "prod")],
                ),
            ),
        )
    elseif op == "CollectionTagAdd" || op == "CollectionTagDelete"
        cid = vars["collectionID"]
        field = op == "CollectionTagAdd" ? "collectionTagAdd" : "collectionTagDelete"
        if cid == "col-missing"
            return Dict(
                "data" =>
                    Dict(field => Dict("__typename" => "CollectionNotFound", "id" => cid)),
            )
        end
        return Dict(
            "data" => Dict(
                field =>
                    Dict("__typename" => "Collection", "id" => cid, "key" => "root"),
            ),
        )
    elseif op == "CollectionCollections"
        after = get(vars, "after", nothing)
        if after === nothing || after == ""
            return Dict(
                "data" => Dict(
                    "collection" => Dict(
                        "__typename" => "Collection",
                        "id" => vars["collectionID"],
                        "key" => "root",
                        "collections" => Dict(
                            "edges" => [
                                Dict("node" => Dict("id" => "sub-1", "key" => "alpha")),
                            ],
                            "pageInfo" => Dict(
                                "hasNextPage" => true,
                                "endCursor" => "cursor-1",
                            ),
                        ),
                    ),
                ),
            )
        else
            return Dict(
                "data" => Dict(
                    "collection" => Dict(
                        "__typename" => "Collection",
                        "id" => vars["collectionID"],
                        "key" => "root",
                        "collections" => Dict(
                            "edges" => [
                                Dict("node" => Dict("id" => "sub-2", "key" => "beta")),
                            ],
                            "pageInfo" => Dict(
                                "hasNextPage" => false,
                                "endCursor" => "cursor-2",
                            ),
                        ),
                    ),
                ),
            )
        end
    elseif op in (
        "CollectionDocuments", "CollectionDocumentsWithData", "CollectionDocumentsWithTags"
    )
        encoded1 = dict_to_base64(Dict("k" => 1))
        encoded2 = dict_to_base64(Dict("k" => 2))
        after = get(vars, "after", nothing)
        if after === nothing || after == ""
            node1 = Dict{String,Any}(
                "__typename" => "CollectionDocument", "id" => "doc-1", "key" => "d1"
            )
            if op == "CollectionDocumentsWithData"
                node1["data"] = encoded1
                node1["tags"] = [Dict("key" => "tier", "value" => "gold")]
            elseif op == "CollectionDocumentsWithTags"
                node1["tags"] = [Dict("key" => "tier", "value" => "gold")]
            end
            return Dict(
                "data" => Dict(
                    "collection" => Dict(
                        "__typename" => "Collection",
                        "id" => vars["collectionID"],
                        "key" => "root",
                        "documents" => Dict(
                            "edges" => [Dict("node" => node1)],
                            "pageInfo" => Dict(
                                "hasNextPage" => true,
                                "endCursor" => "doc-1",
                            ),
                        ),
                    ),
                ),
            )
        else
            node2 = Dict{String,Any}(
                "__typename" => "CollectionDocument", "id" => "doc-2", "key" => "d2"
            )
            if op == "CollectionDocumentsWithData"
                node2["data"] = encoded2
                node2["tags"] = [Dict("key" => "tier", "value" => "silver")]
            elseif op == "CollectionDocumentsWithTags"
                node2["tags"] = [Dict("key" => "tier", "value" => "silver")]
            end
            return Dict(
                "data" => Dict(
                    "collection" => Dict(
                        "__typename" => "Collection",
                        "id" => vars["collectionID"],
                        "key" => "root",
                        "documents" => Dict(
                            "edges" => [Dict("node" => node2)],
                            "pageInfo" => Dict(
                                "hasNextPage" => false,
                                "endCursor" => "doc-2",
                            ),
                        ),
                    ),
                ),
            )
        end
    elseif op == "CollectionDocumentInCollection"
        cid = vars["collectionID"]
        key = vars["docKey"]
        if cid == "col-missing"
            return Dict(
                "data" => Dict(
                    "collection" =>
                        Dict("__typename" => "CollectionNotFound", "id" => cid),
                ),
            )
        end
        if key == "missing-doc"
            return Dict(
                "data" => Dict(
                    "collection" =>
                        Dict("__typename" => "Collection", "document" => nothing),
                ),
            )
        end
        return Dict(
            "data" => Dict(
                "collection" => Dict(
                    "__typename" => "Collection",
                    "document" => Dict(
                        "__typename" => "CollectionDocument",
                        "id" => "doc-$(key)",
                        "key" => key,
                    ),
                ),
            ),
        )
    elseif op == "CollectionDocument"
        did = vars["id"]
        if did == "doc-notfound"
            return Dict(
                "data" => Dict(
                    "collectionDocument" =>
                        Dict("__typename" => "CollectionDocumentNotFound", "id" => did),
                ),
            )
        end
        return Dict(
            "data" => Dict(
                "collectionDocument" => Dict(
                    "__typename" => "CollectionDocument",
                    "id" => did,
                    "key" => "sample",
                    "data" => dict_to_base64(Dict("hello" => "world")),
                    "tags" => [Dict("key" => "k1", "value" => "v1")],
                ),
            ),
        )
    elseif op in (
        "CollectionDocumentSet",
        "CollectionDocumentDelete",
        "CollectionDocumentTagAdd",
        "CollectionDocumentTagDelete",
    )
        field_map = Dict(
            "CollectionDocumentSet" => "collectionDocumentSet",
            "CollectionDocumentDelete" => "collectionDocumentDelete",
            "CollectionDocumentTagAdd" => "collectionDocumentTagAdd",
            "CollectionDocumentTagDelete" => "collectionDocumentTagDelete",
        )
        return Dict(
            "data" => Dict(
                field_map[op] => Dict(
                    "__typename" => "CollectionDocument",
                    "id" => "doc-1",
                    "key" => "sample",
                ),
            ),
        )
    elseif op == "CollectionFileCreate"
        fkey = vars["key"]
        return Dict(
            "data" => Dict(
                "collectionFileCreate" => Dict(
                    "__typename" => "CollectionFile",
                    "id" => fkey,
                    "key" => fkey,
                    "downloadURL" => "$(base)/download/$(fkey)",
                    "uploadURL" => "$(base)/upload/$(fkey)",
                    "tags" => [],
                ),
            ),
        )
    elseif op == "CollectionFile"
        fid = vars["id"]
        if fid == "file-missing"
            return Dict(
                "data" => Dict(
                    "collectionFile" =>
                        Dict("__typename" => "CollectionFileNotFound", "id" => fid),
                ),
            )
        elseif fid == "file-no-urls"
            return Dict(
                "data" => Dict(
                    "collectionFile" => Dict(
                        "__typename" => "CollectionFile",
                        "id" => fid,
                        "key" => fid,
                        "downloadURL" => nothing,
                        "uploadURL" => nothing,
                        "tags" => [],
                    ),
                ),
            )
        end
        return Dict(
            "data" => Dict(
                "collectionFile" => Dict(
                    "__typename" => "CollectionFile",
                    "id" => fid,
                    "key" => fid,
                    "downloadURL" => "$(base)/download/$(fid)",
                    "uploadURL" => "$(base)/upload/$(fid)",
                    "tags" => [Dict("key" => "fmt", "value" => "csv")],
                ),
            ),
        )
    elseif op == "CollectionFiles"
        return Dict(
            "data" => Dict(
                "collection" => Dict(
                    "__typename" => "Collection",
                    "id" => vars["collectionID"],
                    "key" => "root",
                    "files" => Dict(
                        "edges" => [
                            Dict(
                                "node" => Dict(
                                    "__typename" => "CollectionFile",
                                    "id" => "file-1",
                                    "key" => "report.txt",
                                    "downloadURL" => "$(base)/download/file-1",
                                    "uploadURL" => "$(base)/upload/file-1",
                                    "tags" => [],
                                ),
                            ),
                        ],
                        "pageInfo" => Dict("hasNextPage" => false, "endCursor" => "file-1"),
                    ),
                ),
            ),
        )
    elseif op in ("CollectionFileDelete", "CollectionFileTagAdd", "CollectionFileTagDelete")
        field_map = Dict(
            "CollectionFileDelete" => "collectionFileDelete",
            "CollectionFileTagAdd" => "collectionFileTagAdd",
            "CollectionFileTagDelete" => "collectionFileTagDelete",
        )
        return Dict(
            "data" => Dict(
                field_map[op] => Dict(
                    "__typename" => "CollectionFile",
                    "id" => vars["id"],
                    "key" => "f",
                ),
            ),
        )
    elseif op == "OrganizationByID"
        oid = vars["organizationId"]
        if oid == "org-missing"
            return Dict(
                "data" => Dict(
                    "organizationById" =>
                        Dict("__typename" => "OrganizationNotFound", "id" => oid),
                ),
            )
        end
        return Dict(
            "data" => Dict(
                "organizationById" => Dict(
                    "__typename" => "Organization",
                    "id" => oid,
                    "slug" => "acme-slug",
                ),
            ),
        )
    elseif op == "DeploymentTasks"
        return Dict(
            "data" => Dict(
                "tasks" => [
                    Dict("id" => "sim-task", "command" => ["julia", "run.jl"]),
                    Dict("id" => "etl-task", "command" => ["julia", "etl.jl"]),
                ],
            ),
        )
    elseif op == "TaskStart"
        tname = vars["taskName"]
        inst_id = tname == "vanishing-task" ? "inst-missing" : "inst-$(tname)"
        return Dict("data" => Dict("taskStart" => Dict("id" => inst_id)))
    elseif op == "TaskInstance"
        iid = vars["taskInstanceID"]
        if iid == "inst-missing"
            return Dict("data" => Dict("taskInstance" => nothing))
        end
        poll_n = lock(lock_obj) do
            task_poll_counts[iid] = get(task_poll_counts, iid, 0) + 1
            task_poll_counts[iid]
        end
        if iid == "inst-sim-task"
            if poll_n == 1
                return Dict(
                    "data" => Dict(
                        "taskInstance" => Dict(
                            "id" => iid,
                            "task" => Dict("id" => "sim-task"),
                            "createdAt" => "2026-11-30T10:00:00Z",
                            "input" => dict_to_base64(Dict("x" => 10)),
                            "output" => nothing,
                            "progress" => Dict("value" => 50.0),
                            "workload" =>
                                Dict("status" => "RUNNING", "exitCode" => nothing),
                        ),
                    ),
                )
            else
                return Dict(
                    "data" => Dict(
                        "taskInstance" => Dict(
                            "id" => iid,
                            "task" => Dict("id" => "sim-task"),
                            "createdAt" => "2026-11-30T10:00:00Z",
                            "input" => dict_to_base64(Dict("x" => 10)),
                            "output" => dict_to_base64(Dict("result" => 42)),
                            "progress" => Dict("value" => 100.0),
                            "workload" => Dict("status" => "STOPPED", "exitCode" => 0),
                        ),
                    ),
                )
            end
        elseif iid == "inst-failed"
            return Dict(
                "data" => Dict(
                    "taskInstance" => Dict(
                        "id" => iid,
                        "task" => Dict("id" => "sim-task"),
                        "createdAt" => "2026-11-30T10:00:00Z",
                        "input" => nothing,
                        "output" => nothing,
                        "progress" => Dict("value" => 25.0),
                        "workload" => Dict("status" => "ERROR", "exitCode" => 1),
                    ),
                ),
            )
        end
        return Dict(
            "data" => Dict(
                "taskInstance" => Dict(
                    "id" => iid,
                    "task" => Dict("id" => "sim-task"),
                    "createdAt" => "2026-11-30T10:00:00Z",
                    "input" => dict_to_base64(Dict("a" => 1)),
                    "output" => dict_to_base64(Dict("result" => "ok")),
                    "progress" => Dict("value" => 75.0),
                    "workload" => Dict("status" => "RUNNING", "exitCode" => nothing),
                ),
            ),
        )
    elseif op == "TaskInstances"
        return Dict(
            "data" => Dict(
                "taskInstances" => [
                    Dict(
                        "id" => "inst-1",
                        "task" => Dict("id" => vars["taskID"]),
                        "createdAt" => "2026-11-30T10:00:00Z",
                        "input" => dict_to_base64(Dict("n" => 5)),
                        "output" => dict_to_base64(Dict("result" => 25)),
                        "progress" => Dict("value" => 100.0),
                        "workload" => Dict("status" => "STOPPED", "exitCode" => 0),
                    ),
                ],
            ),
        )
    elseif op == "TaskInstanceUpdateProgress"
        lock(lock_obj) do
            push!(task_progress_updates, vars)
        end
        return Dict(
            "data" =>
                Dict("taskInstanceUpdateProgress" => Dict("id" => vars["taskInstanceID"])),
        )
    elseif op == "TaskInstanceSetOutput"
        lock(lock_obj) do
            task_outputs[vars["taskInstanceID"]] = vars["value"]
        end
        return Dict(
            "data" => Dict("taskInstanceSetOutput" => Dict("id" => vars["taskInstanceID"]))
        )
    elseif op == "TaskStop"
        lock(lock_obj) do
            push!(stopped_tasks, vars["taskInstanceID"])
        end
        return Dict(
            "data" => Dict("taskStop" => Dict("taskInstanceID" => vars["taskInstanceID"]))
        )
    elseif op == "TaskInstanceLogs"
        return Dict(
            "data" => Dict(
                "taskInstance" => Dict(
                    "workload" => Dict(
                        "logs" => Dict(
                            "edges" => [
                                Dict(
                                    "timestamp" => "2026-11-30T12:00:01.250Z",
                                    "text" => "Step 1 started",
                                ),
                                Dict(
                                    "timestamp" => "2026-11-30T12:00:02Z",
                                    "text" => "Step 2 done",
                                ),
                            ],
                            "pageInfo" => Dict(
                                "endCursor" => "2026-11-30T12:00:02Z",
                                "hasNextPage" => false,
                            ),
                        ),
                    ),
                ),
            ),
        )
    end
    return Dict("errors" => [Dict("message" => "Unhandled operation $(op)")])
end
