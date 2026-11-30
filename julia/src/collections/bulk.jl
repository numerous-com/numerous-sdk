"""
Bulk recursive download and upload operations for Numerous collections,
including `.numerous-ignore` gitignore-style matching and key validation.
"""

const DEFAULT_IGNORE_FILE = ".numerous-ignore"
const DEFAULT_DOCUMENT_SUFFIX = ".collection-doc.json"
const _ASCII_CONTROL_THRESHOLD = 32
const _INVALID_KEY_CHARS = Set(['<', '>', ':', '"', '|', '?', '*', '/', '\\', ' '])

"""
    is_valid_collection_key(key_name::AbstractString) -> Bool

Validate whether `key_name` is a permissible collection/document/file key:
- Non-empty and no leading/trailing whitespace
- Not `.` or `..`
- No ASCII control characters (< 32)
- None of `< > : " | ? * / \\` or spaces
"""
function is_valid_collection_key(key_name::AbstractString)::Bool
    s = String(key_name)
    (isempty(s) || strip(s) != s) && return false
    (s == "." || s == "..") && return false
    for ch in s
        if ch in _INVALID_KEY_CHARS || Int(ch) < _ASCII_CONTROL_THRESHOLD
            return false
        end
    end
    return true
end

function _is_document_file(filename::AbstractString, document_suffix::AbstractString)::Bool
    return endswith(filename, document_suffix)
end

function _document_key_from_filename(
    filename::AbstractString, document_suffix::AbstractString
)::String
    s = String(filename)
    if endswith(s, document_suffix)
        return s[1:(end - length(document_suffix))]
    end
    return s
end

# ---------------------------------------------------------------------------
# Gitignore / gitwildmatch matcher for `.numerous-ignore`
# ---------------------------------------------------------------------------

struct _IgnoreRule
    pattern::String
    negated::Bool
    dir_only::Bool
    anchored::Bool
    regex::Regex
end

function _glob_to_regex_str(glob::AbstractString)::String
    io = IOBuffer()
    chars = collect(glob)
    i = 1
    n = length(chars)
    while i <= n
        c = chars[i]
        if c == '*'
            if i + 1 <= n && chars[i + 1] == '*'
                if i + 2 <= n && chars[i + 2] == '/'
                    write(io, "(?:.*/)?")
                    i += 3
                else
                    write(io, ".*")
                    i += 2
                end
            else
                write(io, "[^/]*")
                i += 1
            end
        elseif c == '?'
            write(io, "[^/]")
            i += 1
        elseif c == '['
            j = i + 1
            if j <= n && (chars[j] == '!' || chars[j] == '^')
                j += 1
            end
            if j <= n && chars[j] == ']'
                j += 1
            end
            while j <= n && chars[j] != ']'
                j += 1
            end
            if j <= n
                inner = String(chars[(i + 1):(j - 1)])
                if startswith(inner, "!")
                    inner = "^" * inner[2:end]
                end
                write(io, "[", inner, "]")
                i = j + 1
            else
                write(io, "\\[")
                i += 1
            end
        elseif c in ('.', '+', '^', '$', '(', ')', '{', '}', '|', '\\')
            write(io, '\\', c)
            i += 1
        else
            write(io, c)
            i += 1
        end
    end
    return String(take!(io))
end

function _compile_ignore_rule(raw_line::AbstractString)::Union{Nothing,_IgnoreRule}
    line = strip(String(raw_line))
    (isempty(line) || startswith(line, "#")) && return nothing

    negated = false
    if startswith(line, "!")
        negated = true
        line = line[2:end]
    end
    isempty(line) && return nothing

    dir_only = endswith(line, "/")
    if dir_only
        line = line[1:(end - 1)]
    end
    isempty(line) && return nothing

    anchored = startswith(line, "/") || occursin('/', line)
    if startswith(line, "/")
        line = line[2:end]
    end
    isempty(line) && return nothing

    body = _glob_to_regex_str(line)
    full = if anchored
        dir_only ? "^$(body)(?:/.*)?\$" : "^$(body)(?:/.*)?\$"
    else
        dir_only ? "^(?:.*/)?$(body)(?:/.*)?\$" : "^(?:.*/)?$(body)(?:/.*)?\$"
    end
    return _IgnoreRule(String(raw_line), negated, dir_only, anchored, Regex(full))
end

function load_ignore_patterns(ignore_file_path::AbstractString)::Vector{_IgnoreRule}
    isfile(ignore_file_path) || return _IgnoreRule[]
    rules = _IgnoreRule[]
    for line in eachline(ignore_file_path)
        rule = _compile_ignore_rule(line)
        rule !== nothing && push!(rules, rule)
    end
    return rules
end

function should_ignore_path(
    path_to_check::AbstractString, rules::Vector{_IgnoreRule}, base_path::AbstractString
)::Bool
    isempty(rules) && return false
    abs_target = abspath(path_to_check)
    abs_base = abspath(base_path)
    rel = relpath(abs_target, abs_base)
    startswith(rel, "..") && return false
    rel_posix = replace(rel, '\\' => '/')
    is_dir = isdir(abs_target)

    ignored = false
    for rule in rules
        if rule.dir_only && !is_dir
            # A dir_only rule still ignores files inside a matching parent directory
            parent_dir = dirname(rel_posix)
            if isempty(parent_dir) || parent_dir == "."
                continue
            end
            matched = occursin(rule.regex, parent_dir)
        else
            matched = occursin(rule.regex, rel_posix)
        end
        if matched
            ignored = !rule.negated
        end
    end
    return ignored
end

# ---------------------------------------------------------------------------
# Bulk download & upload
# ---------------------------------------------------------------------------

"""
    bulk_download(collection_ref::CollectionReference; local_base_path="collections", document_suffix=".collection-doc.json")

Recursively download all files, documents, and nested sub-collections into
`joinpath(local_base_path, collection_ref.key)`.
"""
function bulk_download(
    collection_ref::CollectionReference;
    local_base_path::AbstractString = "collections",
    document_suffix::AbstractString = DEFAULT_DOCUMENT_SUFFIX,
)
    root_dir = joinpath(String(local_base_path), collection_ref.key)
    mkpath(root_dir)

    function _download_recursive(col::CollectionReference, target_dir::AbstractString)
        mkpath(target_dir)

        try
            for f in files(col)
                try
                    local_file_path = joinpath(target_dir, f.key)
                    data = read_bytes(f)
                    _atomic_write_bytes(local_file_path, data)
                catch err
                    @error "Error downloading file" file_key = f.key collection_key =
                        col.key exception = err
                end
            end
        catch err
            @error "Error listing files for collection" collection_key = col.key exception =
                err
        end

        try
            for doc in documents(col)
                try
                    doc_data = get_doc(doc)
                    if doc_data !== nothing
                        local_doc_path = joinpath(
                            target_dir, "$(doc.key)$(document_suffix)"
                        )
                        buf = IOBuffer()
                        JSON3.pretty(buf, doc_data)
                        _atomic_write_text(local_doc_path, String(take!(buf)))
                    else
                        @warn "Document is empty, skipping save" doc_key = doc.key collection_key =
                            col.key
                    end
                catch err
                    @error "Error downloading document" doc_key = doc.key collection_key =
                        col.key exception = err
                end
            end
        catch err
            @error "Error listing documents for collection" collection_key = col.key exception =
                err
        end

        try
            for sub_col in collections(col)
                _download_recursive(sub_col, joinpath(target_dir, sub_col.key))
            end
        catch err
            @error "Error listing sub-collections" collection_key = col.key exception = err
        end
    end

    _download_recursive(collection_ref, root_dir)
    return nothing
end

"""
    bulk_upload(collection_ref::CollectionReference; local_base_path="collections", ignore_file_name=".numerous-ignore", document_suffix=".collection-doc.json")

Recursively upload `joinpath(local_base_path, collection_ref.key)` into `collection_ref`,
respecting `.numerous-ignore` patterns, document suffixes, and key validation rules.
"""
function bulk_upload(
    collection_ref::CollectionReference;
    local_base_path::AbstractString = "collections",
    ignore_file_name::AbstractString = DEFAULT_IGNORE_FILE,
    document_suffix::AbstractString = DEFAULT_DOCUMENT_SUFFIX,
)
    source_root = joinpath(String(local_base_path), collection_ref.key)
    if !isdir(source_root)
        throw(
            SystemError(
                "Source directory '$(source_root)' not found or not a directory.",
                Base.Libc.ENOENT,
            ),
        )
    end

    ignore_file_path = abspath(joinpath(source_root, ignore_file_name))
    rules = load_ignore_patterns(ignore_file_path)

    function _upload_recursive(current_dir::AbstractString, target_col::CollectionReference)
        for name in readdir(current_dir)
            item_path = abspath(joinpath(current_dir, name))
            if item_path == ignore_file_path
                continue
            end
            if should_ignore_path(item_path, rules, source_root)
                continue
            end
            if !is_valid_collection_key(name)
                @warn "Skipping invalid collection key" path = item_path key = name
                continue
            end

            if isdir(item_path)
                try
                    sub_col = collection(target_col, name)
                    _upload_recursive(item_path, sub_col)
                catch err
                    @error "Error creating/accessing sub-collection" key = name exception =
                        err
                end
            elseif isfile(item_path)
                try
                    if _is_document_file(name, document_suffix)
                        parsed = try
                            _to_plain_value(JSON3.read(read(item_path, String)))
                        catch err
                            @error "Error decoding JSON document, skipping" path = item_path exception = err
                            continue
                        end
                        if !(parsed isa AbstractDict)
                            @warn "JSON document is not an object, skipping" path =
                                item_path
                            continue
                        end
                        doc_key = _document_key_from_filename(name, document_suffix)
                        doc_ref = document(target_col, doc_key)
                        set_doc!(doc_ref, parsed)
                    else
                        file_ref = file(target_col, name)
                        save!(file_ref, read(item_path))
                    end
                catch err
                    @error "Error uploading item" key = name exception = err
                end
            end
        end
    end

    _upload_recursive(source_root, collection_ref)
    return nothing
end
