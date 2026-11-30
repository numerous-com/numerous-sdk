"""
Organization resource with 5-minute TTL caching on slug lookups.
"""

const ORG_SLUG_UPDATE_INTERVAL_SECONDS = 300.0

mutable struct Organization
    id::String
    client::AbstractNumerousClient
    _slug::Union{Nothing,String}
    _last_update_time::Float64
    _clock::Function
end

function Organization(
    organization_id::AbstractString, client::AbstractNumerousClient; clock::Function = time
)
    return Organization(String(organization_id), client, nothing, 0.0, clock)
end

"""
    organization_slug(org::Organization) -> String

Return the organization's slug, cached for up to 5 minutes (`ORG_SLUG_UPDATE_INTERVAL_SECONDS`).
"""
function organization_slug(org::Organization)::String
    now_t = Float64(org._clock())
    if org._slug === nothing ||
        (now_t - org._last_update_time) > ORG_SLUG_UPDATE_INTERVAL_SECONDS
        org_data = client_get_organization(org.client, org.id)
        if org_data === nothing
            throw(OrganizationNotFoundError(org.id))
        end
        org._slug = org_data.slug
        org._last_update_time = now_t
    end
    return org._slug::String
end

"""
    organization_from_env(; client=nothing, clock=time) -> Organization

Create an `Organization` from `NUMEROUS_ORGANIZATION_ID`.
"""
function organization_from_env(;
    client::Union{Nothing,AbstractNumerousClient} = nothing, clock::Function = time
)::Organization
    org_id = get(ENV, "NUMEROUS_ORGANIZATION_ID", nothing)
    if org_id === nothing || isempty(org_id)
        throw(OrganizationIDMissingError())
    end
    c = client === nothing ? graphql_client_from_env() : client
    return Organization(org_id, c; clock = clock)
end
