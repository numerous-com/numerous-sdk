"""
High-level references for Numerous collections, documents, and files.
"""

const NO_FILE_ERROR_MSG = "File does not exist."

struct CollectionReference
    id::String
    key::String
    client::AbstractNumerousClient
end

mutable struct DocumentReference
    id::Union{Nothing,String}
    key::String
    collection_id::String
    collection_key::String
    client::AbstractNumerousClient
    _cached_data::Union{Nothing,String}
    _cached_tags::Union{Nothing,Dict{String,String}}
end

function DocumentReference(
    id::Union{Nothing,AbstractString},
    key::AbstractString,
    collection_id::AbstractString,
    collection_key::AbstractString,
    client::AbstractNumerousClient;
    cached_data::Union{Nothing,AbstractString} = nothing,
    cached_tags::Union{Nothing,Dict{String,String}} = nothing,
)
    return DocumentReference(
        id === nothing ? nothing : String(id),
        String(key),
        String(collection_id),
        String(collection_key),
        client,
        cached_data === nothing ? nothing : String(cached_data),
        cached_tags,
    )
end

struct FileReference
    id::String
    key::String
    client::AbstractNumerousClient
end

# ---------------------------------------------------------------------------
# Entrypoint & CollectionReference operations
# ---------------------------------------------------------------------------

"""
    collection(collection_key::AbstractString; client=nothing) -> CollectionReference

Get or create a root collection by key.
"""
function collection(
    collection_key::AbstractString; client::Union{Nothing,AbstractNumerousClient} = nothing
)::CollectionReference
    c = client === nothing ? get_client() : client
    ref = client_collection_reference(c, collection_key, nothing)
    return CollectionReference(ref.id, ref.key, c)
end

"""
    collection(parent::CollectionReference, collection_key::AbstractString) -> CollectionReference

Get or create a nested child collection by key.
"""
function collection(
    parent::CollectionReference, collection_key::AbstractString
)::CollectionReference
    ref = client_collection_reference(parent.client, collection_key, parent.id)
    return CollectionReference(ref.id, ref.key, parent.client)
end

function tags(col::CollectionReference)::Dict{String,String}
    raw = client_collection_tags(col.client, col.id)
    return Dict{String,String}(t.key => t.value for t in raw)
end

function tag!(col::CollectionReference, key::AbstractString, value::AbstractString)
    client_collection_tag_add(col.client, col.id, Tag(String(key), String(value)))
    return col
end

function tag_delete!(col::CollectionReference, key::AbstractString)
    client_collection_tag_delete(col.client, col.id, key)
    return col
end

function Base.delete!(col::CollectionReference)
    client_collection_delete(col.client, col.id)
    return nothing
end

function document(col::CollectionReference, key::AbstractString)::DocumentReference
    ref = client_document_reference(col.client, col.id, key)
    if ref === nothing
        return DocumentReference(nothing, key, col.id, col.key, col.client)
    end
    return DocumentReference(ref.id, ref.key, col.id, col.key, col.client)
end

function file(col::CollectionReference, key::AbstractString)::FileReference
    ref = client_file_reference(col.client, col.id, key)
    if ref === nothing
        throw(NumerousFileError("Failed to retrieve or create the file."))
    end
    return FileReference(ref.id, ref.key, col.client)
end

function save_file!(
    col::CollectionReference,
    file_key::AbstractString,
    file_data::Union{AbstractString,AbstractVector{UInt8}},
)
    f = file(col, file_key)
    save!(f, file_data)
    return f
end

function _optional_tag(
    tag_key::Union{Nothing,AbstractString}, tag_value::Union{Nothing,AbstractString}
)::Union{Nothing,Tag}
    if tag_key !== nothing && tag_value !== nothing
        return Tag(String(tag_key), String(tag_value))
    end
    return nothing
end

function collections(
    col::CollectionReference;
    tag_key::Union{Nothing,AbstractString} = nothing,
    tag_value::Union{Nothing,AbstractString} = nothing,
)::Channel{CollectionReference}
    tag_filter = _optional_tag(tag_key, tag_value)
    return Channel{CollectionReference}() do ch
        end_cursor = ""
        has_next = true
        while has_next
            refs, has_next, end_cursor = client_collection_collections(
                col.client, col.id, end_cursor, tag_filter
            )
            for ref in refs
                put!(ch, CollectionReference(ref.id, ref.key, col.client))
            end
        end
    end
end

function documents(
    col::CollectionReference;
    tag_key::Union{Nothing,AbstractString} = nothing,
    tag_value::Union{Nothing,AbstractString} = nothing,
    include_data::Bool = false,
    include_tags::Bool = false,
)::Channel{DocumentReference}
    tag_filter = _optional_tag(tag_key, tag_value)
    return Channel{DocumentReference}() do ch
        end_cursor = ""
        has_next = true
        while has_next
            refs, has_next, end_cursor = client_collection_documents(
                col.client,
                col.id,
                end_cursor,
                tag_filter;
                include_data = include_data,
                include_tags = include_tags,
            )
            for ref in refs
                put!(
                    ch,
                    DocumentReference(
                        ref.id,
                        ref.key,
                        col.id,
                        col.key,
                        col.client;
                        cached_data = ref.data,
                        cached_tags = ref.tags,
                    ),
                )
            end
        end
    end
end

function files(
    col::CollectionReference;
    tag_key::Union{Nothing,AbstractString} = nothing,
    tag_value::Union{Nothing,AbstractString} = nothing,
)::Channel{FileReference}
    tag_filter = _optional_tag(tag_key, tag_value)
    return Channel{FileReference}() do ch
        end_cursor = ""
        has_next = true
        while has_next
            refs, has_next, end_cursor = client_collection_files(
                col.client, col.id, end_cursor, tag_filter
            )
            for ref in refs
                put!(ch, FileReference(ref.id, ref.key, col.client))
            end
        end
    end
end

# ---------------------------------------------------------------------------
# DocumentReference operations
# ---------------------------------------------------------------------------

function _ensure_doc_id!(doc::DocumentReference)
    doc.id !== nothing && return nothing
    ref = client_document_reference(doc.client, doc.collection_id, doc.key)
    if ref !== nothing
        doc.id = ref.id
    end
    return nothing
end

function exists(doc::DocumentReference)::Bool
    _ensure_doc_id!(doc)
    doc.id === nothing && return false
    return client_document_exists(doc.client, doc.id)
end

function tags(doc::DocumentReference)::Dict{String,String}
    if doc._cached_tags !== nothing
        return copy(doc._cached_tags)
    end
    _ensure_doc_id!(doc)
    doc.id === nothing && return Dict{String,String}()
    raw = client_document_tags(doc.client, doc.id)
    return raw === nothing ? Dict{String,String}() : raw
end

function set_doc!(doc::DocumentReference, data::AbstractDict)
    encoded = dict_to_base64(data)
    client_document_set(doc.client, doc.collection_id, doc.key, encoded)
    doc._cached_data = nothing
    doc._cached_tags = nothing
    return doc
end

function get_doc(doc::DocumentReference)::Union{Nothing,Dict{String,Any}}
    if doc._cached_data !== nothing
        return base64_to_dict(doc._cached_data)
    end
    _ensure_doc_id!(doc)
    doc.id === nothing && return nothing
    raw = client_document_get(doc.client, doc.id)
    raw === nothing && return nothing
    return base64_to_dict(raw)
end

function Base.delete!(doc::DocumentReference)
    _ensure_doc_id!(doc)
    if doc.id === nothing
        throw(DocumentDoesNotExistError(doc.collection_id, doc.key))
    end
    client_document_delete(doc.client, doc.id)
    doc.id = nothing
    doc._cached_data = nothing
    doc._cached_tags = nothing
    return nothing
end

function tag!(doc::DocumentReference, key::AbstractString, value::AbstractString)
    _ensure_doc_id!(doc)
    if doc.id === nothing
        throw(DocumentDoesNotExistError(doc.collection_id, doc.key))
    end
    client_document_tag_add(doc.client, doc.id, Tag(String(key), String(value)))
    doc._cached_tags = nothing
    return doc
end

function tag_delete!(doc::DocumentReference, tag_key::AbstractString)
    _ensure_doc_id!(doc)
    if doc.id === nothing
        throw(DocumentDoesNotExistError(doc.collection_id, doc.key))
    end
    client_document_tag_delete(doc.client, doc.id, tag_key)
    doc._cached_tags = nothing
    return doc
end

# ---------------------------------------------------------------------------
# FileReference operations
# ---------------------------------------------------------------------------

function exists(f::FileReference)::Bool
    return client_file_exists(f.client, f.id)
end

function tags(f::FileReference)::Dict{String,String}
    raw = client_file_tags(f.client, f.id)
    raw === nothing && throw(NumerousFileError(NO_FILE_ERROR_MSG))
    return raw
end

function read_text(f::FileReference)::String
    return client_file_read_text(f.client, f.id)
end

function read_bytes(f::FileReference)::Vector{UInt8}
    return client_file_read_bytes(f.client, f.id)
end

function read_range(
    f::FileReference, start_byte::Integer, end_byte::Union{Nothing,Integer} = nothing
)::Vector{UInt8}
    return client_file_read_range(f.client, f.id, start_byte, end_byte)
end

function presigned_url(f::FileReference)::Union{Nothing,String}
    return client_file_download_url(f.client, f.id)
end

function Base.open(f::FileReference)::IO
    return client_file_open(f.client, f.id)
end

function Base.open(fn::Function, f::FileReference)
    io = open(f)
    try
        return fn(io)
    finally
        close(io)
    end
end

function save!(f::FileReference, data::Union{AbstractString,AbstractVector{UInt8}})
    client_file_save(f.client, f.id, data)
    return f
end

function save_file!(f::FileReference, io::IO)
    content = read(io, String)
    client_file_save(f.client, f.id, content)
    return f
end

function Base.delete!(f::FileReference)
    client_file_delete(f.client, f.id)
    return nothing
end

function tag!(f::FileReference, key::AbstractString, value::AbstractString)
    client_file_tag_add(f.client, f.id, Tag(String(key), String(value)))
    return f
end

function tag_delete!(f::FileReference, tag_key::AbstractString)
    client_file_tag_delete(f.client, f.id, tag_key)
    return f
end
