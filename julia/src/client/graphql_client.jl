"""
HTTP-backed GraphQL and presigned-URL client for the Numerous platform.
"""

const _RETRYABLE_STATUS_CODES = Set([429, 500, 502, 503, 504])

struct GraphQLClient <: AbstractNumerousClient
    api_url::String
    organization_id::String
    access_token::String
    connect_timeout::Float64
    read_timeout::Float64
    max_retries::Int
    retry_base_delay::Float64
end

function GraphQLClient(
    api_url::AbstractString,
    organization_id::AbstractString,
    access_token::AbstractString;
    connect_timeout::Real = DEFAULT_CONNECT_TIMEOUT,
    read_timeout::Real = DEFAULT_READ_TIMEOUT,
    max_retries::Integer = DEFAULT_MAX_RETRIES,
    retry_base_delay::Real = DEFAULT_RETRY_BASE_DELAY,
)
    return GraphQLClient(
        String(api_url),
        String(organization_id),
        String(access_token),
        Float64(connect_timeout),
        Float64(read_timeout),
        Int(max_retries),
        Float64(retry_base_delay),
    )
end

function _auth_headers(client::GraphQLClient)::Vector{Pair{String,String}}
    return [
        "Authorization" => "Bearer $(client.access_token)",
        "Content-Type" => "application/json",
    ]
end

function _execute_graphql(
    client::GraphQLClient,
    query::AbstractString,
    operation_name::AbstractString,
    variables::Dict{String,Any} = Dict{String,Any}(),
)::Dict{String,Any}
    payload = Dict{String,Any}(
        "query" => String(query),
        "operationName" => String(operation_name),
        "variables" => variables,
    )
    body = JSON3.write(payload)
    resp = HTTP.post(
        client.api_url,
        _auth_headers(client),
        body;
        connect_timeout = ceil(Int, client.connect_timeout),
        readtimeout = ceil(Int, client.read_timeout),
        status_exception = false,
        retry = false,
    )
    if resp.status < 200 || resp.status >= 300
        throw(
            GraphQLError("HTTP $(resp.status) from GraphQL endpoint: $(String(resp.body))")
        )
    end
    parsed = _to_plain_value(JSON3.read(String(resp.body)))::Dict{String,Any}
    errs = get(parsed, "errors", nothing)
    if errs isa AbstractVector && !isempty(errs)
        first_msg = if errs[1] isa AbstractDict
            string(get(errs[1], "message", "GraphQL error"))
        else
            string(errs[1])
        end
        throw(GraphQLError(first_msg, Any[errs...]))
    end
    data = get(parsed, "data", nothing)
    return data isa AbstractDict ? Dict{String,Any}(data) : Dict{String,Any}()
end

function _transfer_with_retries(
    client::GraphQLClient,
    method::AbstractString,
    url::AbstractString;
    headers::Vector{Pair{String,String}} = Pair{String,String}[],
    body::Union{Nothing,Vector{UInt8}} = nothing,
)::HTTP.Response
    attempts = max(1, client.max_retries)
    last_err = nothing
    for attempt in 1:attempts
        try
            resp = if body === nothing
                HTTP.request(
                    method,
                    url,
                    headers;
                    connect_timeout = ceil(Int, client.connect_timeout),
                    readtimeout = ceil(Int, client.read_timeout),
                    status_exception = false,
                    retry = false,
                )
            else
                HTTP.request(
                    method,
                    url,
                    headers,
                    body;
                    connect_timeout = ceil(Int, client.connect_timeout),
                    readtimeout = ceil(Int, client.read_timeout),
                    status_exception = false,
                    retry = false,
                )
            end

            if 200 <= resp.status < 300
                return resp
            end

            if resp.status in _RETRYABLE_STATUS_CODES && attempt < attempts
                sleep(client.retry_base_delay * (2^(attempt - 1)))
                continue
            end

            throw(
                NumerousFileError("HTTP $(resp.status) during $(method) transfer to $(url)")
            )
        catch e
            if e isa NumerousFileError
                rethrow()
            end
            last_err = e
            if attempt < attempts
                sleep(client.retry_base_delay * (2^(attempt - 1)))
                continue
            end
            rethrow()
        end
    end
    throw(last_err === nothing ? NumerousFileError("Transfer failed") : last_err)
end

function _tag_var(tag::Union{Nothing,Tag})
    tag === nothing && return nothing
    return Dict{String,Any}("key" => tag.key, "value" => tag.value)
end

# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------

function client_collection_reference(
    client::GraphQLClient,
    collection_key::AbstractString,
    parent_collection_id::Union{Nothing,AbstractString} = nothing,
)::CollectionIdentifier
    vars = Dict{String,Any}(
        "organizationID" => client.organization_id,
        "key" => String(collection_key),
        "parentID" =>
            parent_collection_id === nothing ? nothing : String(parent_collection_id),
    )
    data = _execute_graphql(client, GQL_COLLECTION_CREATE, "CollectionCreate", vars)
    res = get(data, "collectionCreate", nothing)
    res === nothing && throw(GraphQLError("Empty collectionCreate response"))
    typename = get(res, "__typename", "")
    if typename == "CollectionNotFound"
        throw(ParentCollectionNotFoundError(String(res["id"])))
    elseif typename == "CollectionOrganizationMismatch"
        throw(
            OrganizationMismatchError(
                String(res["parentID"]),
                String(res["parentOrganizationID"]),
                client.organization_id,
            ),
        )
    end
    return CollectionIdentifier(String(res["id"]), String(res["key"]))
end

function client_collection_delete(client::GraphQLClient, collection_id::AbstractString)
    vars = Dict{String,Any}("id" => String(collection_id))
    data = _execute_graphql(client, GQL_COLLECTION_DELETE, "CollectionDelete", vars)
    res = get(data, "collectionDelete", Dict{String,Any}())
    typename = get(res, "__typename", "")
    if typename == "CollectionNotFound"
        throw(ParentCollectionNotFoundError(String(collection_id)))
    elseif typename == "CollectionNotEmpty"
        throw(CollectionNotEmptyError(String(collection_id)))
    end
    return nothing
end

function client_collection_tags(
    client::GraphQLClient, collection_id::AbstractString
)::Vector{Tag}
    vars = Dict{String,Any}("collectionID" => String(collection_id))
    data = _execute_graphql(client, GQL_COLLECTION_TAGS, "CollectionTags", vars)
    col = get(data, "collection", nothing)
    col === nothing && return Tag[]
    if get(col, "__typename", "") == "CollectionNotFound"
        throw(ParentCollectionNotFoundError(String(col["id"])))
    end
    raw_tags = get(col, "tags", Any[])
    return Tag[Tag(String(t["key"]), String(t["value"])) for t in raw_tags]
end

function client_collection_tag_add(
    client::GraphQLClient, collection_id::AbstractString, tag::Tag
)
    vars = Dict{String,Any}("collectionID" => String(collection_id), "tag" => _tag_var(tag))
    data = _execute_graphql(client, GQL_COLLECTION_TAG_ADD, "CollectionTagAdd", vars)
    res = get(data, "collectionTagAdd", nothing)
    if res isa AbstractDict && get(res, "__typename", "") == "CollectionNotFound"
        throw(ParentCollectionNotFoundError(String(res["id"])))
    end
    return nothing
end

function client_collection_tag_delete(
    client::GraphQLClient, collection_id::AbstractString, tag_key::AbstractString
)
    vars = Dict{String,Any}(
        "collectionID" => String(collection_id), "key" => String(tag_key)
    )
    data = _execute_graphql(client, GQL_COLLECTION_TAG_DELETE, "CollectionTagDelete", vars)
    res = get(data, "collectionTagDelete", nothing)
    if res isa AbstractDict && get(res, "__typename", "") == "CollectionNotFound"
        throw(ParentCollectionNotFoundError(String(res["id"])))
    end
    return nothing
end

function client_collection_collections(
    client::GraphQLClient,
    collection_id::AbstractString,
    end_cursor::AbstractString,
    tag::Union{Nothing,Tag} = nothing,
)::Tuple{Vector{CollectionIdentifier},Bool,String}
    vars = Dict{String,Any}(
        "collectionID" => String(collection_id),
        "after" => isempty(end_cursor) ? nothing : String(end_cursor),
        "first" => COLLECTED_OBJECTS_NUMBER,
        "tag" => _tag_var(tag),
    )
    data = _execute_graphql(
        client, GQL_COLLECTION_COLLECTIONS, "CollectionCollections", vars
    )
    col = get(data, "collection", nothing)
    if !(col isa AbstractDict) || get(col, "__typename", "") != "Collection"
        return CollectionIdentifier[], false, ""
    end
    conn = col["collections"]
    edges = get(conn, "edges", Any[])
    page_info = get(conn, "pageInfo", Dict{String,Any}())
    results = CollectionIdentifier[]
    for edge in edges
        node = get(edge, "node", nothing)
        if node isa AbstractDict && haskey(node, "id") && haskey(node, "key")
            push!(results, CollectionIdentifier(String(node["id"]), String(node["key"])))
        end
    end
    next_cursor = get(page_info, "endCursor", nothing)
    has_next = Bool(get(page_info, "hasNextPage", false))
    return results, has_next, next_cursor === nothing ? "" : String(next_cursor)
end

# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

function client_collection_documents(
    client::GraphQLClient,
    collection_id::AbstractString,
    end_cursor::AbstractString,
    tag::Union{Nothing,Tag} = nothing;
    include_data::Bool = false,
    include_tags::Bool = false,
)::Tuple{Vector{CollectionDocumentIdentifier},Bool,String}
    query, op_name = if include_data
        GQL_COLLECTION_DOCUMENTS_WITH_DATA, "CollectionDocumentsWithData"
    elseif include_tags
        GQL_COLLECTION_DOCUMENTS_WITH_TAGS, "CollectionDocumentsWithTags"
    else
        GQL_COLLECTION_DOCUMENTS, "CollectionDocuments"
    end
    vars = Dict{String,Any}(
        "collectionID" => String(collection_id),
        "tag" => _tag_var(tag),
        "after" => isempty(end_cursor) ? nothing : String(end_cursor),
        "first" => COLLECTED_OBJECTS_NUMBER,
    )
    data = _execute_graphql(client, query, op_name, vars)
    col = get(data, "collection", nothing)
    if !(col isa AbstractDict) || get(col, "__typename", "") != "Collection"
        return CollectionDocumentIdentifier[], false, ""
    end
    conn = col["documents"]
    edges = get(conn, "edges", Any[])
    page_info = get(conn, "pageInfo", Dict{String,Any}())
    results = CollectionDocumentIdentifier[]
    for edge in edges
        node = get(edge, "node", nothing)
        if !(node isa AbstractDict) || !haskey(node, "id") || !haskey(node, "key")
            continue
        end
        doc_data = if include_data && haskey(node, "data") && node["data"] !== nothing
            String(node["data"])
        else
            nothing
        end
        doc_tags = if include_tags && haskey(node, "tags") && node["tags"] !== nothing
            Dict{String,String}(String(t["key"]) => String(t["value"]) for t in node["tags"])
        else
            nothing
        end
        push!(
            results,
            CollectionDocumentIdentifier(
                String(node["id"]), String(node["key"]), doc_data, doc_tags
            ),
        )
    end
    next_cursor = get(page_info, "endCursor", nothing)
    has_next = Bool(get(page_info, "hasNextPage", false))
    return results, has_next, next_cursor === nothing ? "" : String(next_cursor)
end

function client_document_reference(
    client::GraphQLClient, collection_id::AbstractString, document_key::AbstractString
)::Union{Nothing,CollectionDocumentIdentifier}
    vars = Dict{String,Any}(
        "collectionID" => String(collection_id), "docKey" => String(document_key)
    )
    data = _execute_graphql(
        client,
        GQL_COLLECTION_DOCUMENT_IN_COLLECTION,
        "CollectionDocumentInCollection",
        vars,
    )
    col = get(data, "collection", nothing)
    if col === nothing
        throw(ParentCollectionNotFoundError(String(collection_id)))
    end
    if get(col, "__typename", "") == "CollectionNotFound"
        throw(ParentCollectionNotFoundError(String(col["id"])))
    end
    doc = get(col, "document", nothing)
    if !(doc isa AbstractDict) || get(doc, "__typename", "") != "CollectionDocument"
        return nothing
    end
    return CollectionDocumentIdentifier(String(doc["id"]), String(doc["key"]))
end

function _query_document(
    client::GraphQLClient, document_id::AbstractString
)::Union{Nothing,Dict{String,Any}}
    vars = Dict{String,Any}("id" => String(document_id))
    data = _execute_graphql(client, GQL_COLLECTION_DOCUMENT, "CollectionDocument", vars)
    doc = get(data, "collectionDocument", nothing)
    if !(doc isa AbstractDict) || get(doc, "__typename", "") != "CollectionDocument"
        return nothing
    end
    return Dict{String,Any}(doc)
end

function client_document_exists(client::GraphQLClient, document_id::AbstractString)::Bool
    return _query_document(client, document_id) !== nothing
end

function client_document_get(
    client::GraphQLClient, document_id::AbstractString
)::Union{Nothing,String}
    doc = _query_document(client, document_id)
    doc === nothing && return nothing
    raw = get(doc, "data", nothing)
    return raw === nothing ? nothing : String(raw)
end

function client_document_tags(
    client::GraphQLClient, document_id::AbstractString
)::Union{Nothing,Dict{String,String}}
    doc = _query_document(client, document_id)
    doc === nothing && return nothing
    raw_tags = get(doc, "tags", Any[])
    return Dict{String,String}(String(t["key"]) => String(t["value"]) for t in raw_tags)
end

function client_document_set(
    client::GraphQLClient,
    collection_id::AbstractString,
    document_key::AbstractString,
    encoded_data::AbstractString,
)
    vars = Dict{String,Any}(
        "collectionID" => String(collection_id),
        "key" => String(document_key),
        "data" => String(encoded_data),
    )
    _execute_graphql(client, GQL_COLLECTION_DOCUMENT_SET, "CollectionDocumentSet", vars)
    return nothing
end

function client_document_delete(client::GraphQLClient, document_id::AbstractString)
    vars = Dict{String,Any}("id" => String(document_id))
    _execute_graphql(
        client, GQL_COLLECTION_DOCUMENT_DELETE, "CollectionDocumentDelete", vars
    )
    return nothing
end

function client_document_tag_add(
    client::GraphQLClient, document_id::AbstractString, tag::Tag
)
    vars = Dict{String,Any}("id" => String(document_id), "tag" => _tag_var(tag))
    _execute_graphql(
        client, GQL_COLLECTION_DOCUMENT_TAG_ADD, "CollectionDocumentTagAdd", vars
    )
    return nothing
end

function client_document_tag_delete(
    client::GraphQLClient, document_id::AbstractString, tag_key::AbstractString
)
    vars = Dict{String,Any}("id" => String(document_id), "tag_key" => String(tag_key))
    _execute_graphql(
        client, GQL_COLLECTION_DOCUMENT_TAG_DELETE, "CollectionDocumentTagDelete", vars
    )
    return nothing
end

# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

function _query_file(
    client::GraphQLClient, file_id::AbstractString
)::Union{Nothing,Dict{String,Any}}
    vars = Dict{String,Any}("id" => String(file_id))
    data = _execute_graphql(client, GQL_COLLECTION_FILE, "CollectionFile", vars)
    f = get(data, "collectionFile", nothing)
    if !(f isa AbstractDict) || get(f, "__typename", "") != "CollectionFile"
        return nothing
    end
    return Dict{String,Any}(f)
end

function client_file_reference(
    client::GraphQLClient, collection_id::AbstractString, file_key::AbstractString
)::Union{Nothing,CollectionFileIdentifier}
    vars = Dict{String,Any}(
        "collectionID" => String(collection_id), "key" => String(file_key)
    )
    data = _execute_graphql(
        client, GQL_COLLECTION_FILE_CREATE, "CollectionFileCreate", vars
    )
    f = get(data, "collectionFileCreate", nothing)
    if !(f isa AbstractDict) || get(f, "__typename", "") != "CollectionFile"
        return nothing
    end
    return CollectionFileIdentifier(String(f["id"]), String(f["key"]))
end

function client_collection_files(
    client::GraphQLClient,
    collection_id::AbstractString,
    end_cursor::AbstractString,
    tag::Union{Nothing,Tag} = nothing,
)::Tuple{Vector{CollectionFileIdentifier},Bool,String}
    vars = Dict{String,Any}(
        "collectionID" => String(collection_id),
        "tag" => _tag_var(tag),
        "after" => isempty(end_cursor) ? nothing : String(end_cursor),
        "first" => COLLECTED_OBJECTS_NUMBER,
    )
    data = _execute_graphql(client, GQL_COLLECTION_FILES, "CollectionFiles", vars)
    col = get(data, "collection", nothing)
    if !(col isa AbstractDict) || get(col, "__typename", "") != "Collection"
        return CollectionFileIdentifier[], false, ""
    end
    conn = col["files"]
    edges = get(conn, "edges", Any[])
    page_info = get(conn, "pageInfo", Dict{String,Any}())
    results = CollectionFileIdentifier[]
    for edge in edges
        node = get(edge, "node", nothing)
        if node isa AbstractDict &&
            get(node, "__typename", "") == "CollectionFile" &&
            haskey(node, "id") &&
            haskey(node, "key")
            push!(
                results, CollectionFileIdentifier(String(node["id"]), String(node["key"]))
            )
        end
    end
    next_cursor = get(page_info, "endCursor", nothing)
    has_next = Bool(get(page_info, "hasNextPage", false))
    return results, has_next, next_cursor === nothing ? "" : String(next_cursor)
end

function client_file_exists(client::GraphQLClient, file_id::AbstractString)::Bool
    f = _query_file(client, file_id)
    f === nothing && return false
    url = get(f, "downloadURL", nothing)
    return url !== nothing && !isempty(strip(String(url)))
end

function client_file_tags(
    client::GraphQLClient, file_id::AbstractString
)::Union{Nothing,Dict{String,String}}
    f = _query_file(client, file_id)
    f === nothing && return nothing
    raw_tags = get(f, "tags", Any[])
    return Dict{String,String}(String(t["key"]) => String(t["value"]) for t in raw_tags)
end

function client_file_download_url(
    client::GraphQLClient, file_id::AbstractString
)::Union{Nothing,String}
    f = _query_file(client, file_id)
    f === nothing && return nothing
    url = get(f, "downloadURL", nothing)
    return (url === nothing || isempty(strip(String(url)))) ? nothing : String(url)
end

function client_file_save(
    client::GraphQLClient,
    file_id::AbstractString,
    data::Union{AbstractString,AbstractVector{UInt8}},
)
    f = _query_file(client, file_id)
    f === nothing && return nothing
    upload_url = get(f, "uploadURL", nothing)
    if upload_url === nothing || isempty(strip(String(upload_url)))
        throw(NumerousFileError("No upload URL for this file."))
    end
    content_type = data isa AbstractString ? "text/plain" : "application/octet-stream"
    payload = if data isa AbstractString
        Vector{UInt8}(codeunits(String(data)))
    else
        Vector{UInt8}(data)
    end
    headers = ["Content-Type" => content_type, "Content-Length" => string(length(payload))]
    _transfer_with_retries(
        client, "PUT", String(upload_url); headers = headers, body = payload
    )
    return nothing
end

function _download_file_bytes(
    client::GraphQLClient,
    file_id::AbstractString;
    extra_headers::Vector{Pair{String,String}} = Pair{String,String}[],
)::Vector{UInt8}
    f = _query_file(client, file_id)
    if f === nothing
        throw(NumerousFileError("Collection file not found"))
    end
    download_url = get(f, "downloadURL", nothing)
    if download_url === nothing || isempty(strip(String(download_url)))
        throw(NumerousFileError("No download URL for this file."))
    end
    resp = _transfer_with_retries(
        client, "GET", String(download_url); headers = extra_headers
    )
    return Vector{UInt8}(resp.body)
end

function client_file_read_bytes(
    client::GraphQLClient, file_id::AbstractString
)::Vector{UInt8}
    return _download_file_bytes(client, file_id)
end

function client_file_read_text(client::GraphQLClient, file_id::AbstractString)::String
    return String(_download_file_bytes(client, file_id))
end

function client_file_read_range(
    client::GraphQLClient,
    file_id::AbstractString,
    start_byte::Integer,
    end_byte::Union{Nothing,Integer} = nothing,
)::Vector{UInt8}
    start_byte < 0 && throw(ArgumentError("Range start must be >= 0, got $(start_byte)"))
    if end_byte !== nothing && end_byte < start_byte
        throw(ArgumentError("Range end ($(end_byte)) must be >= start ($(start_byte))"))
    end
    range_val =
        end_byte === nothing ? "bytes=$(start_byte)-" : "bytes=$(start_byte)-$(end_byte)"
    return _download_file_bytes(client, file_id; extra_headers = ["Range" => range_val])
end

function client_file_open(client::GraphQLClient, file_id::AbstractString)::IOBuffer
    return IOBuffer(client_file_read_bytes(client, file_id))
end

function client_file_delete(client::GraphQLClient, file_id::AbstractString)
    vars = Dict{String,Any}("id" => String(file_id))
    _execute_graphql(client, GQL_COLLECTION_FILE_DELETE, "CollectionFileDelete", vars)
    return nothing
end

function client_file_tag_add(client::GraphQLClient, file_id::AbstractString, tag::Tag)
    vars = Dict{String,Any}("id" => String(file_id), "tag" => _tag_var(tag))
    _execute_graphql(client, GQL_COLLECTION_FILE_TAG_ADD, "CollectionFileTagAdd", vars)
    return nothing
end

function client_file_tag_delete(
    client::GraphQLClient, file_id::AbstractString, tag_key::AbstractString
)
    vars = Dict{String,Any}("id" => String(file_id), "tag_key" => String(tag_key))
    _execute_graphql(
        client, GQL_COLLECTION_FILE_TAG_DELETE, "CollectionFileTagDelete", vars
    )
    return nothing
end

# ---------------------------------------------------------------------------
# Organization
# ---------------------------------------------------------------------------

function client_get_organization(
    client::GraphQLClient, organization_id::AbstractString
)::Union{Nothing,OrganizationData}
    vars = Dict{String,Any}("organizationId" => String(organization_id))
    data = _execute_graphql(client, GQL_ORGANIZATION_BY_ID, "OrganizationByID", vars)
    res = get(data, "organizationById", nothing)
    if !(res isa AbstractDict) || get(res, "__typename", "") != "Organization"
        return nothing
    end
    return OrganizationData(String(res["id"]), String(res["slug"]))
end

# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

function _parse_backend_task_instance(raw::AbstractDict)::BackendTaskInstance
    task_obj = get(raw, "task", Dict{String,Any}())
    progress_obj = get(raw, "progress", Dict{String,Any}())
    workload_obj = get(raw, "workload", Dict{String,Any}())

    pval = progress_obj isa AbstractDict ? get(progress_obj, "value", nothing) : nothing
    ec = workload_obj isa AbstractDict ? get(workload_obj, "exitCode", nothing) : nothing
    wstatus = if workload_obj isa AbstractDict
        string(get(workload_obj, "status", "UNKNOWN"))
    else
        "UNKNOWN"
    end

    return BackendTaskInstance(
        String(raw["id"]),
        String(task_obj["id"]),
        get(raw, "createdAt", nothing) === nothing ? nothing : String(raw["createdAt"]),
        get(raw, "input", nothing) === nothing ? nothing : String(raw["input"]),
        get(raw, "output", nothing) === nothing ? nothing : String(raw["output"]),
        pval === nothing ? nothing : Float64(pval),
        wstatus,
        ec === nothing ? nothing : Int(ec),
    )
end

function client_deployment_tasks(
    client::GraphQLClient, organization_slug::AbstractString, deploy_id::AbstractString
)::Vector{BackendTaskDefinition}
    vars = Dict{String,Any}(
        "organizationSlug" => String(organization_slug), "deployID" => String(deploy_id)
    )
    data = _execute_graphql(client, GQL_DEPLOYMENT_TASKS, "DeploymentTasks", vars)
    raw_tasks = get(data, "tasks", Any[])
    return BackendTaskDefinition[
        BackendTaskDefinition(
            String(t["id"]), String[String(c) for c in get(t, "command", Any[])]
        ) for t in raw_tasks
    ]
end

function client_task_start(
    client::GraphQLClient,
    organization_slug::AbstractString,
    deploy_id::AbstractString,
    task_name::AbstractString,
    input_data::Union{Nothing,AbstractString} = nothing,
)::String
    vars = Dict{String,Any}(
        "organizationSlug" => String(organization_slug),
        "deployID" => String(deploy_id),
        "taskName" => String(task_name),
        "input" => input_data === nothing ? nothing : String(input_data),
    )
    data = _execute_graphql(client, GQL_TASK_START, "TaskStart", vars)
    res = get(data, "taskStart", nothing)
    res === nothing && throw(GraphQLError("Empty taskStart response"))
    return String(res["id"])
end

function client_task_instance(
    client::GraphQLClient, task_instance_id::AbstractString
)::Union{Nothing,BackendTaskInstance}
    vars = Dict{String,Any}("taskInstanceID" => String(task_instance_id))
    data = _execute_graphql(client, GQL_TASK_INSTANCE, "TaskInstance", vars)
    raw = get(data, "taskInstance", nothing)
    raw === nothing && return nothing
    return _parse_backend_task_instance(raw)
end

function client_task_instances(
    client::GraphQLClient,
    organization_slug::AbstractString,
    deploy_id::AbstractString,
    task_id::AbstractString,
)::Vector{BackendTaskInstance}
    vars = Dict{String,Any}(
        "organizationSlug" => String(organization_slug),
        "deployID" => String(deploy_id),
        "taskID" => String(task_id),
    )
    data = _execute_graphql(client, GQL_TASK_INSTANCES, "TaskInstances", vars)
    raw_list = get(data, "taskInstances", Any[])
    return BackendTaskInstance[_parse_backend_task_instance(inst) for inst in raw_list]
end

function client_task_instance_update_progress(
    client::GraphQLClient,
    task_instance_id::AbstractString;
    value::Union{Nothing,Real} = nothing,
    message::Union{Nothing,AbstractString} = nothing,
)::String
    vars = Dict{String,Any}(
        "taskInstanceID" => String(task_instance_id),
        "value" => value === nothing ? nothing : Float64(value),
        "message" => message === nothing ? nothing : String(message),
    )
    data = _execute_graphql(
        client, GQL_TASK_INSTANCE_UPDATE_PROGRESS, "TaskInstanceUpdateProgress", vars
    )
    res = get(data, "taskInstanceUpdateProgress", Dict{String,Any}())
    return String(get(res, "id", task_instance_id))
end

function client_task_instance_set_output(
    client::GraphQLClient, task_instance_id::AbstractString, value::AbstractString
)::String
    vars = Dict{String,Any}(
        "taskInstanceID" => String(task_instance_id), "value" => String(value)
    )
    data = _execute_graphql(
        client, GQL_TASK_INSTANCE_SET_OUTPUT, "TaskInstanceSetOutput", vars
    )
    res = get(data, "taskInstanceSetOutput", Dict{String,Any}())
    return String(get(res, "id", task_instance_id))
end

function client_task_stop(client::GraphQLClient, task_instance_id::AbstractString)::String
    vars = Dict{String,Any}("taskInstanceID" => String(task_instance_id))
    data = _execute_graphql(client, GQL_TASK_STOP, "TaskStop", vars)
    res = get(data, "taskStop", Dict{String,Any}())
    return String(get(res, "taskInstanceID", task_instance_id))
end

function client_task_instance_logs(
    client::GraphQLClient,
    task_instance_id::AbstractString;
    last::Union{Nothing,Integer} = nothing,
    after::Union{Nothing,DateTime,AbstractString} = nothing,
)::TaskLogsPage
    after_str = if after isa DateTime
        Dates.format(after, dateformat"yyyy-mm-ddTHH:MM:SS.sss") * "Z"
    elseif after isa AbstractString
        String(after)
    else
        nothing
    end

    query =
        after_str !== nothing ? GQL_TASK_INSTANCE_LOGS_WITH_AFTER : GQL_TASK_INSTANCE_LOGS
    vars = Dict{String,Any}(
        "taskInstanceID" => String(task_instance_id),
        "last" => last === nothing ? nothing : Int(last),
    )
    if after_str !== nothing
        vars["after"] = after_str
    end

    data = _execute_graphql(client, query, "TaskInstanceLogs", vars)
    inst = get(data, "taskInstance", nothing)
    workload = inst isa AbstractDict ? get(inst, "workload", nothing) : nothing
    logs = workload isa AbstractDict ? get(workload, "logs", nothing) : nothing
    raw_edges = logs isa AbstractDict ? get(logs, "edges", Any[]) : Any[]
    page_info = if logs isa AbstractDict
        get(logs, "pageInfo", Dict{String,Any}())
    else
        Dict{String,Any}()
    end

    entries = TaskLogEntry[]
    for edge in raw_edges
        edge isa AbstractDict || continue
        raw_ts = get(edge, "timestamp", "")
        ts = if raw_ts isa AbstractString && !isempty(raw_ts)
            _parse_iso_datetime(raw_ts)
        else
            Dates.now(Dates.UTC)
        end
        push!(entries, TaskLogEntry(ts, string(get(edge, "text", ""))))
    end

    end_cursor = get(page_info, "endCursor", nothing)
    has_next = Bool(get(page_info, "hasNextPage", false))
    return TaskLogsPage(
        entries, end_cursor === nothing ? nothing : String(end_cursor), has_next
    )
end
