"""
Proxy-verified caller identity parsing for Numerous App MCP and API requests,
plus thread-safe in-memory live UI session correlation (`UISessionStore`).
"""

const HEADER_AUTH_TYPE = "x-numerous-auth-type"
const HEADER_USER_ID = "x-numerous-user-id"
const HEADER_USER_EMAIL = "x-numerous-user-email"
const HEADER_USER_NAME = "x-numerous-user-name"
const HEADER_ORGANIZATION_ID = "x-numerous-organization-id"
const HEADER_ORGANIZATION_SLUG = "x-numerous-organization-slug"
const HEADER_ORGANIZATION_NAME = "x-numerous-organization-name"
const HEADER_API_KEY_ID = "x-numerous-api-key-id"
const HEADER_API_KEY_NAME = "x-numerous-api-key-name"
const HEADER_UI_SESSION_ID = "x-numerous-ui-session-id"

struct CallerIdentity
    auth_type::String
    user::Union{Nothing,User}
    organization_id::Union{Nothing,String}
    organization_slug::Union{Nothing,String}
    organization_name::Union{Nothing,String}
    api_key_id::Union{Nothing,String}
    api_key_name::Union{Nothing,String}
    ui_session_id::Union{Nothing,String}
end

function CallerIdentity(
    auth_type::AbstractString;
    user::Union{Nothing,User} = nothing,
    organization_id::Union{Nothing,AbstractString} = nothing,
    organization_slug::Union{Nothing,AbstractString} = nothing,
    organization_name::Union{Nothing,AbstractString} = nothing,
    api_key_id::Union{Nothing,AbstractString} = nothing,
    api_key_name::Union{Nothing,AbstractString} = nothing,
    ui_session_id::Union{Nothing,AbstractString} = nothing,
)
    return CallerIdentity(
        String(auth_type),
        user,
        organization_id === nothing ? nothing : String(organization_id),
        organization_slug === nothing ? nothing : String(organization_slug),
        organization_name === nothing ? nothing : String(organization_name),
        api_key_id === nothing ? nothing : String(api_key_id),
        api_key_name === nothing ? nothing : String(api_key_name),
        ui_session_id === nothing ? nothing : String(ui_session_id),
    )
end

is_user(c::CallerIdentity)::Bool = c.auth_type == "user" && c.user !== nothing
is_api_key(c::CallerIdentity)::Bool = c.auth_type == "api_key"

function caller_organization(
    c::CallerIdentity; client::Union{Nothing,AbstractNumerousClient} = nothing
)::Organization
    if c.organization_id !== nothing && !isempty(c.organization_id)
        org_client = client === nothing ? graphql_client_from_env() : client
        return Organization(c.organization_id, org_client)
    end
    return organization_from_env(; client = client)
end

function _decode_user_info_cookie(raw_cookie::AbstractString)::Union{Nothing,User}
    parsed = try
        obj = JSON3.read(String(base64decode(String(raw_cookie))))
        obj isa AbstractDict ? _to_plain_value(obj) : nothing
    catch
        nothing
    end
    if !(parsed isa AbstractDict) || !haskey(parsed, "user_id")
        return nothing
    end
    email_val = get(parsed, "user_email", nothing)
    return User(
        String(parsed["user_id"]),
        String(get(parsed, "user_full_name", ""));
        email = email_val === nothing ? nothing : String(email_val),
    )
end

function _decode_header(value)::Union{Nothing,String}
    raw = _non_empty(value)
    raw === nothing && return nothing
    return _non_empty(percent_decode(raw))
end

"""
    caller_from_headers(headers; cookies=nothing, allow_local_fallback=true) -> CallerIdentity

Build a verified `CallerIdentity` from HTTP headers (and optional cookies).
"""
function caller_from_headers(
    headers;
    cookies::Union{Nothing,AbstractDict} = nothing,
    allow_local_fallback::Bool = true,
)::CallerIdentity
    lowered = _normalize_headers(headers)
    auth_type = _non_empty(get(lowered, HEADER_AUTH_TYPE, nothing))
    org_id = _non_empty(get(lowered, HEADER_ORGANIZATION_ID, nothing))
    org_slug = _non_empty(get(lowered, HEADER_ORGANIZATION_SLUG, nothing))
    org_name = _decode_header(get(lowered, HEADER_ORGANIZATION_NAME, nothing))
    ui_session_id = _non_empty(get(lowered, HEADER_UI_SESSION_ID, nothing))

    if auth_type == "api_key"
        return CallerIdentity(
            "api_key";
            user = nothing,
            organization_id = org_id,
            organization_slug = org_slug,
            organization_name = org_name,
            api_key_id = _non_empty(get(lowered, HEADER_API_KEY_ID, nothing)),
            api_key_name = _decode_header(get(lowered, HEADER_API_KEY_NAME, nothing)),
            ui_session_id = nothing,
        )
    end

    user_id = _non_empty(get(lowered, HEADER_USER_ID, nothing))
    if auth_type == "user" || user_id !== nothing
        if user_id === nothing
            throw(
                CallerIdentityError(
                    "Missing X-Numerous-User-Id header for user-authenticated request"
                ),
            )
        end
        user = User(
            user_id,
            something(_decode_header(get(lowered, HEADER_USER_NAME, nothing)), "");
            email = _decode_header(get(lowered, HEADER_USER_EMAIL, nothing)),
        )
        return CallerIdentity(
            "user";
            user = user,
            organization_id = org_id,
            organization_slug = org_slug,
            organization_name = org_name,
            ui_session_id = ui_session_id,
        )
    end

    effective_cookies = if cookies !== nothing
        Dict{String,String}(String(k) => String(v) for (k, v) in pairs(cookies))
    else
        cookie_hdr = get(lowered, "cookie", "")
        isempty(cookie_hdr) ? Dict{String,String}() : parse_cookie_header(cookie_hdr)
    end

    raw_cookie = get(effective_cookies, USER_INFO_COOKIE_NAME, nothing)
    if raw_cookie !== nothing && !isempty(raw_cookie)
        cookie_user = _decode_user_info_cookie(raw_cookie)
        if cookie_user !== nothing
            return CallerIdentity(
                "user";
                user = cookie_user,
                organization_id = org_id,
                organization_slug = org_slug,
                organization_name = org_name,
                ui_session_id = ui_session_id,
            )
        end
    end

    if allow_local_fallback && is_local_mode()
        return CallerIdentity(
            "user";
            user = LOCAL_USER,
            organization_id = something(
                org_id,
                _non_empty(get(ENV, "NUMEROUS_ORGANIZATION_ID", nothing)),
                Some(nothing),
            ),
            organization_slug = org_slug,
            organization_name = org_name,
            ui_session_id = ui_session_id,
        )
    end

    throw(CallerIdentityError("Verified Numerous caller identity headers are missing"))
end

"""
    caller_from_request(req::HTTP.Request; allow_local_fallback=true) -> CallerIdentity

Extract a verified `CallerIdentity` from an `HTTP.Request`.
"""
function caller_from_request(
    req::HTTP.Request; allow_local_fallback::Bool = true
)::CallerIdentity
    return caller_from_headers(req.headers; allow_local_fallback = allow_local_fallback)
end

# ---------------------------------------------------------------------------
# Live UI Session Store
# ---------------------------------------------------------------------------

"""
    UISessionStore()

Thread-safe in-memory store keyed by verified Numerous UI session IDs.
"""
struct UISessionStore
    _lock::ReentrantLock
    _states::Dict{String,Dict{String,Any}}
    UISessionStore() = new(ReentrantLock(), Dict{String,Dict{String,Any}}())
end

function Base.setindex!(
    store::UISessionStore, state::AbstractDict, session_id::AbstractString
)
    lock(store._lock) do
        store._states[String(session_id)] = Dict{String,Any}(
            String(k) => v for (k, v) in pairs(state)
        )
    end
    return store
end

function ui_session_set!(
    store::UISessionStore, session_id::AbstractString, state::AbstractDict
)
    store[session_id] = state
    return nothing
end

function ui_session_update!(
    store::UISessionStore, session_id::AbstractString; kwargs...
)::Dict{String,Any}
    return lock(store._lock) do
        sid = String(session_id)
        current = get!(store._states, sid, Dict{String,Any}())
        for (k, v) in pairs(kwargs)
            current[String(k)] = v
        end
        return copy(current)
    end
end

function ui_session_get(
    store::UISessionStore, session_id::Union{Nothing,AbstractString}
)::Union{Nothing,Dict{String,Any}}
    (session_id === nothing || isempty(session_id)) && return nothing
    return lock(store._lock) do
        state = get(store._states, String(session_id), nothing)
        return state === nothing ? nothing : copy(state)
    end
end

function ui_session_delete!(store::UISessionStore, session_id::AbstractString)
    lock(store._lock) do
        delete!(store._states, String(session_id))
    end
    return nothing
end

function ui_session_clear!(store::UISessionStore)
    lock(store._lock) do
        empty!(store._states)
    end
    return nothing
end

const ui_sessions = UISessionStore()
