"""
User and cookie/header-based Session management for Numerous web apps.
"""

const USER_INFO_COOKIE_NAME = "numerous_user_info"

struct User
    id::String
    name::String
    email::Union{Nothing,String}
    client::Union{Nothing,AbstractNumerousClient}
end

function User(
    id::AbstractString,
    name::AbstractString;
    email::Union{Nothing,AbstractString} = nothing,
    client::Union{Nothing,AbstractNumerousClient} = nothing,
)
    return User(
        String(id), String(name), email === nothing ? nothing : String(email), client
    )
end

const LOCAL_USER = User("local_user", "Local User"; email = nothing, client = nothing)

"""
    user_collection(user::User) -> CollectionReference

Return the user-scoped collection `collection("users").collection(user.id)`.
"""
function user_collection(user::User)::CollectionReference
    return collection(collection("users"; client = user.client), user.id)
end

"""
    user_from_info(user_info::AbstractDict; client=nothing) -> User

Construct a `User` from a decoded `numerous_user_info` dictionary.
"""
function user_from_info(
    user_info::AbstractDict; client::Union{Nothing,AbstractNumerousClient} = nothing
)::User
    email_val = get(user_info, "user_email", nothing)
    return User(
        String(user_info["user_id"]),
        String(user_info["user_full_name"]);
        email = email_val === nothing ? nothing : String(email_val),
        client = client,
    )
end

"""
    encode_user_info(user_id::AbstractString, name::AbstractString; email=nothing) -> String

Encode user info into the Base64-JSON format used in the `numerous_user_info` cookie.
"""
function encode_user_info(
    user_id::AbstractString,
    name::AbstractString;
    email::Union{Nothing,AbstractString} = nothing,
)::String
    payload = Dict{String,Any}(
        "user_id" => String(user_id), "user_full_name" => String(name)
    )
    if email !== nothing
        payload["user_email"] = String(email)
    end
    return base64encode(Vector{UInt8}(codeunits(JSON3.write(payload))))
end

function set_user_info_cookie!(cookies::AbstractDict{String,String}, user::User)
    cookies[USER_INFO_COOKIE_NAME] = encode_user_info(
        user.id, user.name; email = user.email
    )
    return cookies
end

"""
    parse_cookie_header(cookie_header::AbstractString) -> Dict{String, String}

Parse an HTTP `Cookie` header into a `Dict{String, String}`.
"""
function parse_cookie_header(cookie_header::AbstractString)::Dict{String,String}
    result = Dict{String,String}()
    for part in split(String(cookie_header), ';')
        trimmed = strip(part)
        isempty(trimmed) && continue
        idx = findfirst('=', trimmed)
        idx === nothing && continue
        k = strip(trimmed[1:prevind(trimmed, idx)])
        v = strip(trimmed[nextind(trimmed, idx):end])
        isempty(k) && continue
        result[String(k)] = String(v)
    end
    return result
end

function _normalize_headers(headers)::Dict{String,String}
    lowered = Dict{String,String}()
    if headers isa AbstractDict
        for (k, v) in pairs(headers)
            lowered[lowercase(String(k))] = String(v)
        end
    else
        for pair in headers
            k, v = pair
            lowered[lowercase(String(k))] = String(v)
        end
    end
    return lowered
end

mutable struct Session
    _cookies::Dict{String,String}
    _headers::Dict{String,String}
    _user::Union{Nothing,User}
    _client::Union{Nothing,AbstractNumerousClient}
end

function Session(
    cookies::AbstractDict;
    headers = Dict{String,String}(),
    client::Union{Nothing,AbstractNumerousClient} = nothing,
)
    cookie_dict = Dict{String,String}(String(k) => String(v) for (k, v) in pairs(cookies))
    return Session(cookie_dict, _normalize_headers(headers), nothing, client)
end

function session_cookies(s::Session)::Dict{String,String}
    return copy(s._cookies)
end

function session_ui_session_id(s::Session)::Union{Nothing,String}
    return _non_empty(get(s._headers, "x-numerous-ui-session-id", nothing))
end

function session_user(s::Session)::User
    if s._user !== nothing
        return s._user::User
    end
    raw = get(s._cookies, USER_INFO_COOKIE_NAME, nothing)
    if raw === nothing || isempty(strip(raw))
        throw(SessionError("Invalid user info in cookie or cookie is missing"))
    end
    decoded = try
        parsed = JSON3.read(String(base64decode(raw)))
        if !(parsed isa AbstractDict)
            throw(SessionError("Invalid user info in cookie or cookie is missing"))
        end
        _to_plain_value(parsed)::Dict{String,Any}
    catch err
        err isa SessionError && rethrow()
        throw(SessionError("Invalid user info in cookie or cookie is missing"))
    end
    if !haskey(decoded, "user_id") || !haskey(decoded, "user_full_name")
        throw(SessionError("Invalid user info in cookie or cookie is missing"))
    end
    u = user_from_info(decoded; client = s._client)
    s._user = u
    return u
end

"""
    session_from_headers(headers; cookies=nothing, client=nothing, allow_local_fallback=true) -> Session

Construct a `Session` from HTTP headers (automatically parsing the `Cookie` header if
`cookies` is not supplied) with local-mode fallback when `NUMEROUS_API_URL` is unset.
"""
function session_from_headers(
    headers;
    cookies::Union{Nothing,AbstractDict} = nothing,
    client::Union{Nothing,AbstractNumerousClient} = nothing,
    allow_local_fallback::Bool = true,
)::Session
    lowered = _normalize_headers(headers)
    cookie_dict = if cookies !== nothing
        Dict{String,String}(String(k) => String(v) for (k, v) in pairs(cookies))
    else
        cookie_hdr = get(lowered, "cookie", "")
        isempty(cookie_hdr) ? Dict{String,String}() : parse_cookie_header(cookie_hdr)
    end
    if allow_local_fallback &&
        is_local_mode() &&
        !haskey(cookie_dict, USER_INFO_COOKIE_NAME)
        set_user_info_cookie!(cookie_dict, LOCAL_USER)
    end
    return Session(cookie_dict; headers = lowered, client = client)
end

"""
    session_from_request(req::HTTP.Request; client=nothing, allow_local_fallback=true) -> Session

Extract a verified `Session` from an `HTTP.Request`.
"""
function session_from_request(
    req::HTTP.Request;
    client::Union{Nothing,AbstractNumerousClient} = nothing,
    allow_local_fallback::Bool = true,
)::Session
    return session_from_headers(
        req.headers; client = client, allow_local_fallback = allow_local_fallback
    )
end
