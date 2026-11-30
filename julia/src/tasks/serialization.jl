"""
Task input, output, and progress serialization utilities.
Supports both raw UTF-8 JSON objects (as injected into `NUMEROUS_INPUT_DATA`)
and Base64-encoded JSON objects (as returned by GraphQL `input`/`output` fields).
"""

function serialize_task_data(data::AbstractDict)::String
    return dict_to_base64(data)
end

function deserialize_task_data(raw::Union{Nothing,AbstractString})::Dict{String,Any}
    (raw === nothing || isempty(raw)) && return Dict{String,Any}()
    s = String(raw)

    # 1. Try direct UTF-8 JSON object (platform injects raw JSON into NUMEROUS_INPUT_DATA)
    direct = try
        JSON3.read(s)
    catch
        nothing
    end
    if direct isa AbstractDict
        return _to_plain_value(direct)::Dict{String,Any}
    end

    # 2. Try Base64-encoded UTF-8 JSON (strict base64 + valid UTF-8 check)
    trimmed = strip(s)
    if isempty(trimmed) ||
        length(trimmed) % 4 != 0 ||
        !occursin(r"^[A-Za-z0-9+/]*={0,2}$", trimmed)
        return Dict{String,Any}("_raw" => s)
    end
    decoded_bytes = try
        base64decode(trimmed)
    catch
        return Dict{String,Any}("_raw" => s)
    end
    decoded_str = String(decoded_bytes)
    if !isvalid(String, decoded_str)
        return Dict{String,Any}("_raw" => s)
    end

    parsed = try
        JSON3.read(decoded_str)
    catch
        return Dict{String,Any}("_raw" => decoded_str)
    end
    if parsed isa AbstractDict
        return _to_plain_value(parsed)::Dict{String,Any}
    end
    return Dict{String,Any}("_raw" => decoded_str)
end

serialize_task_inputs(inputs::AbstractDict)::String = serialize_task_data(inputs)
deserialize_task_inputs(raw::Union{Nothing,AbstractString})::Dict{String,Any} =
    deserialize_task_data(raw)
serialize_task_output(output::AbstractDict)::String = serialize_task_data(output)
deserialize_task_output(raw::Union{Nothing,AbstractString})::Dict{String,Any} =
    deserialize_task_data(raw)

function serialize_task_progress(
    value::Real; message::Union{Nothing,AbstractString} = nothing
)::Dict{String,Any}
    v = Float64(value)
    if !(0.0 <= v <= 1.0)
        throw(ArgumentError("Progress value must be between 0 and 1, got $(value)"))
    end
    out = Dict{String,Any}("value" => v * 100.0)
    if message !== nothing
        out["message"] = String(message)
    end
    return out
end
