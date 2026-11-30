"""
Abstract client interface and environment-based client factory.
"""

abstract type AbstractNumerousClient end

const DEFAULT_NUMEROUS_API_URL = "https://api.numerous.com/query"
const COLLECTED_OBJECTS_NUMBER = 100
const DEFAULT_CONNECT_TIMEOUT = 30.0
const DEFAULT_READ_TIMEOUT = 300.0
const DEFAULT_MAX_RETRIES = 3
const DEFAULT_RETRY_BASE_DELAY = 1.0

const _GLOBAL_CLIENT_LOCK = ReentrantLock()
const _GLOBAL_CLIENT = Ref{Union{Nothing,AbstractNumerousClient}}(nothing)

"""
    reset_client!()

Clear the cached singleton client (primarily for testing).
"""
function reset_client!()
    lock(_GLOBAL_CLIENT_LOCK) do
        _GLOBAL_CLIENT[] = nothing
    end
    return nothing
end

"""
    graphql_client_from_env() -> GraphQLClient

Create a `GraphQLClient` from `NUMEROUS_API_URL`, `NUMEROUS_ORGANIZATION_ID`,
and `NUMEROUS_API_ACCESS_TOKEN`.
"""
function graphql_client_from_env()::GraphQLClient
    api_url = get(ENV, "NUMEROUS_API_URL", DEFAULT_NUMEROUS_API_URL)
    organization_id = get(ENV, "NUMEROUS_ORGANIZATION_ID", nothing)
    access_token = get(ENV, "NUMEROUS_API_ACCESS_TOKEN", nothing)

    if organization_id === nothing || isempty(organization_id)
        throw(OrganizationIDMissingError())
    end
    if access_token === nothing || isempty(access_token)
        throw(APIAccessTokenMissingError())
    end

    return GraphQLClient(api_url, organization_id, access_token)
end

"""
    get_client() -> AbstractNumerousClient

Return a cached `GraphQLClient` when platform credentials are configured,
otherwise fall back to a local `FileSystemClient` rooted at
`NUMEROUS_COLLECTIONS_BASE_PATH` (default `"collections"`).
"""
function get_client()::AbstractNumerousClient
    return lock(_GLOBAL_CLIENT_LOCK) do
        if _GLOBAL_CLIENT[] !== nothing
            return _GLOBAL_CLIENT[]::AbstractNumerousClient
        end
        client = try
            graphql_client_from_env()
        catch e
            if e isa OrganizationIDMissingError || e isa APIAccessTokenMissingError
                base_path = get(ENV, "NUMEROUS_COLLECTIONS_BASE_PATH", "collections")
                FileSystemClient(base_path)
            else
                rethrow()
            end
        end
        _GLOBAL_CLIENT[] = client
        return client
    end
end
