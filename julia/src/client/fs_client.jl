"""
Crash-safe local filesystem client compatible with Python SDK's hardened
`FileSystemClient` on-disk layout (atomic writes, collision-free percent-encoding,
and `__file_index__` cleanup).
"""

const FILE_INDEX_DIR = "__file_index__"

struct FileSystemClient <: AbstractNumerousClient
    base_path::String
    function FileSystemClient(base_path::AbstractString)
        bp = String(base_path)
        mkpath(bp)
        mkpath(joinpath(bp, FILE_INDEX_DIR))
        return new(bp)
    end
end

function _fs_collection_meta_path(
    c::FileSystemClient, collection_id::AbstractString
)::String
    return joinpath(c.base_path, collection_id, ".collection.meta.json")
end

function _fs_file_index_path(c::FileSystemClient, file_id::AbstractString)::String
    return joinpath(c.base_path, FILE_INDEX_DIR, file_id)
end

function _fs_file_meta_path(
    c::FileSystemClient, collection_id::AbstractString, file_key::AbstractString
)::String
    return joinpath(
        c.base_path, collection_id, "$(percent_encode(file_key)).file.meta.json"
    )
end

function _fs_file_data_path(
    c::FileSystemClient, collection_id::AbstractString, file_key::AbstractString
)::String
    return joinpath(c.base_path, collection_id, "$(percent_encode(file_key)).file.data")
end

function _fs_doc_path(
    c::FileSystemClient, collection_id::AbstractString, doc_key::AbstractString
)::String
    return joinpath(c.base_path, collection_id, "$(percent_encode(doc_key)).doc.json")
end

function _fs_doc_path_from_id(c::FileSystemClient, doc_id::AbstractString)::String
    return joinpath(c.base_path, "$(doc_id).doc.json")
end

function _parse_fs_tags(raw_tags)::Vector{Tag}
    if !(raw_tags isa AbstractVector)
        throw(ArgumentError("Tags must be an array"))
    end
    out = Tag[]
    for t in raw_tags
        if !(t isa AbstractDict) ||
            !(get(t, "key", nothing) isa AbstractString) ||
            !(get(t, "value", nothing) isa AbstractString)
            throw(ArgumentError("Tag key and value must be strings"))
        end
        push!(out, Tag(String(t["key"]), String(t["value"])))
    end
    return out
end

function _has_tag(tags::Vector{Tag}, target::Tag)::Bool
    return any(t -> t.key == target.key && t.value == target.value, tags)
end

function _tags_to_json_vec(tags::Vector{Tag})::Vector{Dict{String,String}}
    return [Dict("key" => t.key, "value" => t.value) for t in tags]
end

function _load_collection_meta(path::AbstractString)::Dict{String,Any}
    raw = _to_plain_value(JSON3.read(read(path, String)))
    if !(raw isa AbstractDict)
        throw(ArgumentError("Collection metadata must be a JSON object"))
    end
    return raw::Dict{String,Any}
end

function _save_collection_meta(
    path::AbstractString,
    collection_id::AbstractString,
    collection_key::AbstractString,
    tags::Vector{Tag},
)
    payload = Dict{String,Any}(
        "collection_id" => String(collection_id),
        "collection_key" => String(collection_key),
        "tags" => _tags_to_json_vec(tags),
    )
    _atomic_write_text(path, JSON3.write(payload))
    return nothing
end

function _load_doc_file(path::AbstractString)::Tuple{Dict{String,Any},Vector{Tag}}
    raw = _to_plain_value(JSON3.read(read(path, String)))
    if !(raw isa AbstractDict)
        throw(ArgumentError("Document file must contain a JSON object"))
    end
    data = get(raw, "data", Dict{String,Any}())
    if !(data isa AbstractDict)
        throw(ArgumentError("Document data must be a JSON object"))
    end
    tags = _parse_fs_tags(get(raw, "tags", Any[]))
    return Dict{String,Any}(data), tags
end

function _save_doc_file(path::AbstractString, data::AbstractDict, tags::Vector{Tag})
    payload = Dict{String,Any}("data" => data, "tags" => _tags_to_json_vec(tags))
    _atomic_write_text(path, JSON3.write(payload))
    return nothing
end

function _load_file_meta(path::AbstractString)::Tuple{String,String,Vector{Tag}}
    raw = _to_plain_value(JSON3.read(read(path, String)))
    if !(raw isa AbstractDict)
        throw(ArgumentError("File metadata must be a JSON object"))
    end
    file_id = raw["file_id"]
    file_key = raw["file_key"]
    tags = _parse_fs_tags(get(raw, "tags", Any[]))
    return String(file_id), String(file_key), tags
end

function _save_file_meta(
    path::AbstractString,
    file_id::AbstractString,
    file_key::AbstractString,
    tags::Vector{Tag},
)
    payload = Dict{String,Any}(
        "file_id" => String(file_id),
        "file_key" => String(file_key),
        "tags" => _tags_to_json_vec(tags),
    )
    _atomic_write_text(path, JSON3.write(payload))
    return nothing
end

function _load_file_index(
    c::FileSystemClient, file_id::AbstractString
)::Union{Nothing,Tuple{String,String,String}}
    idx_path = _fs_file_index_path(c, file_id)
    isfile(idx_path) || return nothing
    raw = _to_plain_value(JSON3.read(read(idx_path, String)))
    return String(raw["collection_id"]), String(raw["file_key"]), idx_path
end

function _rel_posix(path::AbstractString, base::AbstractString)::String
    rel = relpath(path, base)
    return replace(rel, '\\' => '/')
end

# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------

function client_collection_reference(
    c::FileSystemClient,
    collection_key::AbstractString,
    parent_collection_id::Union{Nothing,AbstractString} = nothing,
)::CollectionIdentifier
    rel = if parent_collection_id === nothing
        String(collection_key)
    else
        string(parent_collection_id, "/", collection_key)
    end
    mkpath(joinpath(c.base_path, rel))
    return CollectionIdentifier(rel, String(collection_key))
end

function client_collection_delete(c::FileSystemClient, collection_id::AbstractString)
    col_path = joinpath(c.base_path, collection_id)
    if !isdir(col_path)
        throw(ParentCollectionNotFoundError(String(collection_id)))
    end
    for name in readdir(col_path)
        name == ".collection.meta.json" && continue
        throw(CollectionNotEmptyError(String(collection_id)))
    end
    rm(col_path; recursive = true, force = true)
    return nothing
end

function client_collection_collections(
    c::FileSystemClient,
    collection_id::AbstractString,
    ::AbstractString,
    tag::Union{Nothing,Tag} = nothing,
)::Tuple{Vector{CollectionIdentifier},Bool,String}
    col_path = joinpath(c.base_path, collection_id)
    isdir(col_path) || return CollectionIdentifier[], false, ""

    results = CollectionIdentifier[]
    for name in readdir(col_path)
        item_path = joinpath(col_path, name)
        isdir(item_path) || continue
        name == FILE_INDEX_DIR && continue
        child_id = _rel_posix(item_path, c.base_path)
        if tag !== nothing
            meta_path = _fs_collection_meta_path(c, child_id)
            isfile(meta_path) || continue
            meta = _load_collection_meta(meta_path)
            meta_tags = _parse_fs_tags(get(meta, "tags", Any[]))
            _has_tag(meta_tags, tag) || continue
        end
        push!(results, CollectionIdentifier(child_id, name))
    end
    sort!(results; by = x -> x.id)
    return results, false, ""
end

function client_collection_tags(
    c::FileSystemClient, collection_id::AbstractString
)::Vector{Tag}
    meta_path = _fs_collection_meta_path(c, collection_id)
    isfile(meta_path) || return Tag[]
    meta = _load_collection_meta(meta_path)
    return _parse_fs_tags(get(meta, "tags", Any[]))
end

function client_collection_tag_add(
    c::FileSystemClient, collection_id::AbstractString, tag::Tag
)
    meta_path = _fs_collection_meta_path(c, collection_id)
    collection_key = last(split(String(collection_id), '/'))
    tags = if isfile(meta_path)
        _parse_fs_tags(get(_load_collection_meta(meta_path), "tags", Any[]))
    else
        Tag[]
    end
    if !_has_tag(tags, tag)
        push!(tags, tag)
        _save_collection_meta(meta_path, collection_id, collection_key, tags)
    end
    return nothing
end

function client_collection_tag_delete(
    c::FileSystemClient, collection_id::AbstractString, tag_key::AbstractString
)
    meta_path = _fs_collection_meta_path(c, collection_id)
    isfile(meta_path) || return nothing
    meta = _load_collection_meta(meta_path)
    tags = filter(t -> t.key != tag_key, _parse_fs_tags(get(meta, "tags", Any[])))
    _save_collection_meta(
        meta_path, String(meta["collection_id"]), String(meta["collection_key"]), tags
    )
    return nothing
end

# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

function client_collection_documents(
    c::FileSystemClient,
    collection_id::AbstractString,
    ::AbstractString,
    tag::Union{Nothing,Tag} = nothing;
    include_data::Bool = false,
    include_tags::Bool = false,
)::Tuple{Vector{CollectionDocumentIdentifier},Bool,String}
    col_path = joinpath(c.base_path, collection_id)
    isdir(col_path) || return CollectionDocumentIdentifier[], false, ""

    results = CollectionDocumentIdentifier[]
    for name in readdir(col_path)
        endswith(name, ".doc.json") || continue
        doc_path = joinpath(col_path, name)
        data, doc_tags = _load_doc_file(doc_path)
        if tag !== nothing && !_has_tag(doc_tags, tag)
            continue
        end
        raw_stem = name[1:(end - length(".doc.json"))]
        doc_id = string(collection_id, "/", raw_stem)
        doc_key = percent_decode(raw_stem)
        encoded = include_data ? dict_to_base64(data) : nothing
        tags_dict =
            include_tags ? Dict{String,String}(t.key => t.value for t in doc_tags) : nothing
        push!(results, CollectionDocumentIdentifier(doc_id, doc_key, encoded, tags_dict))
    end
    sort!(results; by = x -> x.id)
    return results, false, ""
end

function client_document_reference(
    c::FileSystemClient, collection_id::AbstractString, doc_key::AbstractString
)::Union{Nothing,CollectionDocumentIdentifier}
    path = _fs_doc_path(c, collection_id, doc_key)
    isfile(path) || return nothing
    doc_id = string(collection_id, "/", percent_encode(doc_key))
    return CollectionDocumentIdentifier(doc_id, String(doc_key))
end

function client_document_exists(c::FileSystemClient, doc_id::AbstractString)::Bool
    return isfile(_fs_doc_path_from_id(c, doc_id))
end

function client_document_get(
    c::FileSystemClient, doc_id::AbstractString
)::Union{Nothing,String}
    path = _fs_doc_path_from_id(c, doc_id)
    isfile(path) || return nothing
    data, _ = _load_doc_file(path)
    return dict_to_base64(data)
end

function client_document_tags(
    c::FileSystemClient, doc_id::AbstractString
)::Union{Nothing,Dict{String,String}}
    path = _fs_doc_path_from_id(c, doc_id)
    isfile(path) || return nothing
    _, tags = _load_doc_file(path)
    return Dict{String,String}(t.key => t.value for t in tags)
end

function client_document_set(
    c::FileSystemClient,
    collection_id::AbstractString,
    doc_key::AbstractString,
    encoded_data::AbstractString,
)
    path = _fs_doc_path(c, collection_id, doc_key)
    data = base64_to_dict(encoded_data)
    tags = isfile(path) ? _load_doc_file(path)[2] : Tag[]
    _save_doc_file(path, data, tags)
    return nothing
end

function client_document_delete(c::FileSystemClient, doc_id::AbstractString)
    path = _fs_doc_path_from_id(c, doc_id)
    isfile(path) && rm(path; force = true)
    return nothing
end

function client_document_tag_add(c::FileSystemClient, doc_id::AbstractString, tag::Tag)
    path = _fs_doc_path_from_id(c, doc_id)
    isfile(path) || return nothing
    data, tags = _load_doc_file(path)
    if !_has_tag(tags, tag)
        push!(tags, tag)
    end
    _save_doc_file(path, data, tags)
    return nothing
end

function client_document_tag_delete(
    c::FileSystemClient, doc_id::AbstractString, tag_key::AbstractString
)
    path = _fs_doc_path_from_id(c, doc_id)
    isfile(path) || return nothing
    data, tags = _load_doc_file(path)
    tags = filter(t -> t.key != tag_key, tags)
    _save_doc_file(path, data, tags)
    return nothing
end

# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

function client_collection_files(
    c::FileSystemClient,
    collection_id::AbstractString,
    ::AbstractString,
    tag::Union{Nothing,Tag} = nothing,
)::Tuple{Vector{CollectionFileIdentifier},Bool,String}
    col_path = joinpath(c.base_path, collection_id)
    isdir(col_path) || return CollectionFileIdentifier[], false, ""

    results = CollectionFileIdentifier[]
    for name in readdir(col_path)
        endswith(name, ".file.meta.json") || continue
        file_id, file_key, file_tags = _load_file_meta(joinpath(col_path, name))
        if tag !== nothing && !_has_tag(file_tags, tag)
            continue
        end
        push!(results, CollectionFileIdentifier(file_id, file_key))
    end
    sort!(results; by = x -> x.id)
    return results, false, ""
end

function client_file_reference(
    c::FileSystemClient, collection_id::AbstractString, file_key::AbstractString
)::CollectionFileIdentifier
    meta_path = _fs_file_meta_path(c, collection_id, file_key)
    if isfile(meta_path)
        file_id, _, _ = _load_file_meta(meta_path)
        return CollectionFileIdentifier(file_id, String(file_key))
    end
    file_id = percent_encode(string(collection_id, "_", file_key))
    idx_path = _fs_file_index_path(c, file_id)
    _atomic_write_text(
        idx_path,
        JSON3.write(
            Dict("collection_id" => String(collection_id), "file_key" => String(file_key))
        ),
    )
    _save_file_meta(meta_path, file_id, file_key, Tag[])
    return CollectionFileIdentifier(file_id, String(file_key))
end

function client_file_exists(c::FileSystemClient, file_id::AbstractString)::Bool
    entry = _load_file_index(c, file_id)
    entry === nothing && return false
    col_id, file_key, _ = entry
    return isfile(_fs_file_data_path(c, col_id, file_key))
end

function client_file_tags(
    c::FileSystemClient, file_id::AbstractString
)::Union{Nothing,Dict{String,String}}
    entry = _load_file_index(c, file_id)
    entry === nothing && return nothing
    col_id, file_key, _ = entry
    meta_path = _fs_file_meta_path(c, col_id, file_key)
    isfile(meta_path) || return nothing
    _, _, tags = _load_file_meta(meta_path)
    return Dict{String,String}(t.key => t.value for t in tags)
end

function client_file_download_url(
    c::FileSystemClient, file_id::AbstractString
)::Union{Nothing,String}
    entry = _load_file_index(c, file_id)
    entry === nothing && return nothing
    col_id, file_key, _ = entry
    data_path = _fs_file_data_path(c, col_id, file_key)
    isfile(data_path) || return nothing
    abs_path = replace(abspath(data_path), '\\' => '/')
    prefix = startswith(abs_path, "/") ? "file://" : "file:///"
    return prefix * abs_path
end

function client_file_save(
    c::FileSystemClient,
    file_id::AbstractString,
    data::Union{AbstractString,AbstractVector{UInt8}},
)
    entry = _load_file_index(c, file_id)
    entry === nothing && throw(NumerousFileError("File index entry not found: $(file_id)"))
    col_id, file_key, _ = entry
    data_path = _fs_file_data_path(c, col_id, file_key)
    if data isa AbstractString
        _atomic_write_text(data_path, data)
    else
        _atomic_write_bytes(data_path, data)
    end
    return nothing
end

function client_file_read_bytes(c::FileSystemClient, file_id::AbstractString)::Vector{UInt8}
    entry = _load_file_index(c, file_id)
    entry === nothing && throw(NumerousFileError("File not found: $(file_id)"))
    col_id, file_key, _ = entry
    data_path = _fs_file_data_path(c, col_id, file_key)
    isfile(data_path) || throw(NumerousFileError("File data not found: $(file_id)"))
    return read(data_path)
end

function client_file_read_text(c::FileSystemClient, file_id::AbstractString)::String
    return String(client_file_read_bytes(c, file_id))
end

function client_file_read_range(
    c::FileSystemClient,
    file_id::AbstractString,
    start_byte::Integer,
    end_byte::Union{Nothing,Integer} = nothing,
)::Vector{UInt8}
    start_byte < 0 && throw(ArgumentError("Range start must be >= 0, got $(start_byte)"))
    if end_byte !== nothing && end_byte < start_byte
        throw(ArgumentError("Range end ($(end_byte)) must be >= start ($(start_byte))"))
    end
    entry = _load_file_index(c, file_id)
    entry === nothing && throw(NumerousFileError("File not found: $(file_id)"))
    col_id, file_key, _ = entry
    data_path = _fs_file_data_path(c, col_id, file_key)
    isfile(data_path) || throw(NumerousFileError("File data not found: $(file_id)"))
    return open(data_path, "r") do io
        seek(io, start_byte)
        if end_byte === nothing
            return read(io)
        end
        return read(io, end_byte - start_byte + 1)
    end
end

function client_file_open(c::FileSystemClient, file_id::AbstractString)::IOStream
    entry = _load_file_index(c, file_id)
    entry === nothing && throw(NumerousFileError("File not found: $(file_id)"))
    col_id, file_key, _ = entry
    data_path = _fs_file_data_path(c, col_id, file_key)
    isfile(data_path) || throw(NumerousFileError("File data not found: $(file_id)"))
    return open(data_path, "r")
end

function client_file_delete(c::FileSystemClient, file_id::AbstractString)
    entry = _load_file_index(c, file_id)
    entry === nothing && return nothing
    col_id, file_key, idx_path = entry
    meta_path = _fs_file_meta_path(c, col_id, file_key)
    data_path = _fs_file_data_path(c, col_id, file_key)
    isfile(meta_path) && rm(meta_path; force = true)
    isfile(data_path) && rm(data_path; force = true)
    isfile(idx_path) && rm(idx_path; force = true)
    return nothing
end

function client_file_tag_add(c::FileSystemClient, file_id::AbstractString, tag::Tag)
    entry = _load_file_index(c, file_id)
    entry === nothing && return nothing
    col_id, file_key, _ = entry
    meta_path = _fs_file_meta_path(c, col_id, file_key)
    isfile(meta_path) || return nothing
    fid, fkey, tags = _load_file_meta(meta_path)
    if !_has_tag(tags, tag)
        push!(tags, tag)
    end
    _save_file_meta(meta_path, fid, fkey, tags)
    return nothing
end

function client_file_tag_delete(
    c::FileSystemClient, file_id::AbstractString, tag_key::AbstractString
)
    entry = _load_file_index(c, file_id)
    entry === nothing && return nothing
    col_id, file_key, _ = entry
    meta_path = _fs_file_meta_path(c, col_id, file_key)
    isfile(meta_path) || return nothing
    fid, fkey, tags = _load_file_meta(meta_path)
    tags = filter(t -> t.key != tag_key, tags)
    _save_file_meta(meta_path, fid, fkey, tags)
    return nothing
end
