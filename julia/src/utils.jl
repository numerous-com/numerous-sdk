"""
Internal and public utility helpers for Base64JSON encoding, local mode detection,
percent-encoding, and crash-safe atomic file writes.
"""

const DECODED_JSON_NOT_DICT = "Decoded JSON is not a dictionary"

"""
    is_local_mode() -> Bool

Return `true` when `NUMEROUS_API_URL` is not set in the process environment.
"""
function is_local_mode()::Bool
    return !haskey(ENV, "NUMEROUS_API_URL")
end

"""
    _to_plain_value(x)

Recursively convert `JSON3.Object` / `JSON3.Array` into standard mutable Julia
`Dict{String, Any}` and `Vector{Any}` containers.
"""
function _to_plain_value(x)
    if x isa AbstractDict
        d = Dict{String,Any}()
        for (k, v) in pairs(x)
            d[String(k)] = _to_plain_value(v)
        end
        return d
    elseif x isa AbstractVector
        return Any[_to_plain_value(el) for el in x]
    else
        return x
    end
end

"""
    dict_to_base64(input_dict::AbstractDict) -> String

Serialize a dictionary to UTF-8 JSON and encode it as standard Base64.
"""
function dict_to_base64(input_dict::AbstractDict)::String
    json_str = JSON3.write(input_dict)
    return base64encode(Vector{UInt8}(codeunits(json_str)))
end

"""
    base64_to_dict(base64_str::AbstractString) -> Dict{String, Any}

Decode a Base64-encoded UTF-8 JSON object into a `Dict{String, Any}`.
Throws `ArgumentError` if the payload is not a JSON object.
"""
function base64_to_dict(base64_str::AbstractString)::Dict{String,Any}
    raw_bytes = base64decode(String(base64_str))
    json_str = String(raw_bytes)
    parsed = JSON3.read(json_str)
    if !(parsed isa AbstractDict)
        throw(ArgumentError(DECODED_JSON_NOT_DICT))
    end
    return _to_plain_value(parsed)::Dict{String,Any}
end

"""
    percent_encode(key::AbstractString) -> String

Percent-encode all bytes except `[A-Za-z0-9._-]`, matching Python's
`urllib.parse.quote(key, safe="._-")` for cross-SDK `FileSystemClient` compatibility.
"""
function percent_encode(key::AbstractString)::String
    io = IOBuffer()
    for b in codeunits(String(key))
        is_safe =
            (0x41 <= b <= 0x5a) || # A-Z
            (0x61 <= b <= 0x7a) || # a-z
            (0x30 <= b <= 0x39) || # 0-9
            b == UInt8('.') ||
            b == UInt8('_') ||
            b == UInt8('-')
        if is_safe
            write(io, b)
        else
            write(io, UInt8('%'))
            write(io, uppercase(string(b; base = 16, pad = 2)))
        end
    end
    return String(take!(io))
end

"""
    percent_decode(encoded::AbstractString) -> String

Inverse of `percent_encode`, matching Python's `urllib.parse.unquote`.
"""
function percent_decode(encoded::AbstractString)::String
    bytes = codeunits(String(encoded))
    out = UInt8[]
    sizehint!(out, length(bytes))
    i = 1
    n = length(bytes)
    while i <= n
        if bytes[i] == UInt8('%') && i + 2 <= n
            hi = _hex_val(bytes[i + 1])
            lo = _hex_val(bytes[i + 2])
            if hi >= 0 && lo >= 0
                push!(out, UInt8((hi << 4) | lo))
                i += 3
                continue
            end
        end
        push!(out, bytes[i])
        i += 1
    end
    return String(out)
end

function _hex_val(b::UInt8)::Int
    if 0x30 <= b <= 0x39
        return Int(b - 0x30)
    elseif 0x41 <= b <= 0x46
        return Int(b - 0x41) + 10
    elseif 0x61 <= b <= 0x66
        return Int(b - 0x61) + 10
    end
    return -1
end

"""
    _atomic_write_bytes(path::AbstractString, data::AbstractVector{UInt8})

Write bytes atomically using a temporary file in the destination directory
followed by `mv(..., force=true)`.
"""
function _atomic_write_bytes(path::AbstractString, data::AbstractVector{UInt8})
    parent_dir = dirname(path)
    if !isempty(parent_dir)
        mkpath(parent_dir)
    end
    tmp_path = joinpath(parent_dir, ".tmp-" * string(uuid4()))
    try
        open(tmp_path, "w") do io
            write(io, data)
            flush(io)
        end
        mv(tmp_path, path; force = true)
    catch
        isfile(tmp_path) && rm(tmp_path; force = true)
        rethrow()
    end
    return nothing
end

function _atomic_write_text(path::AbstractString, content::AbstractString)
    return _atomic_write_bytes(path, Vector{UInt8}(codeunits(String(content))))
end

function _parse_iso_datetime(raw::AbstractString)::DateTime
    s = strip(String(raw))
    # Strip trailing Z or timezone offset like +00:00 / -05:00
    s = replace(s, r"Z$" => "")
    s = replace(s, r"[+-]\d{2}:\d{2}$" => "")
    # Truncate sub-millisecond precision (Julia DateTime supports up to 3 fractional digits)
    m = match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?$", s)
    if m !== nothing
        base = m.captures[1]
        frac = m.captures[2]
        if frac === nothing
            return DateTime(base, dateformat"yyyy-mm-ddTHH:MM:SS")
        else
            ms = rpad(frac[1:min(3, length(frac))], 3, '0')
            return DateTime("$(base).$(ms)", dateformat"yyyy-mm-ddTHH:MM:SS.sss")
        end
    end
    return Dates.now(Dates.UTC)
end

function _non_empty(val::Union{Nothing,AbstractString})::Union{Nothing,String}
    val === nothing && return nothing
    s = strip(String(val))
    return isempty(s) ? nothing : String(s)
end
