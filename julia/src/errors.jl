"""
Exception types raised by Numerous.jl.
"""

abstract type NumerousError <: Exception end

struct OrganizationIDMissingError <: NumerousError end
function Base.showerror(io::IO, ::OrganizationIDMissingError)
    print(
        io,
        "OrganizationIDMissingError: NUMEROUS_ORGANIZATION_ID environment variable is not set",
    )
end

struct APIAccessTokenMissingError <: NumerousError end
function Base.showerror(io::IO, ::APIAccessTokenMissingError)
    print(
        io,
        "APIAccessTokenMissingError: NUMEROUS_API_ACCESS_TOKEN environment variable is not set",
    )
end

struct DeploymentIDMissingError <: NumerousError end
function Base.showerror(io::IO, ::DeploymentIDMissingError)
    print(
        io,
        "DeploymentIDMissingError: NUMEROUS_DEPLOYMENT_ID environment variable is not set",
    )
end

struct ParentCollectionNotFoundError <: NumerousError
    collection_id::String
end
function Base.showerror(io::IO, e::ParentCollectionNotFoundError)
    print(io, "ParentCollectionNotFoundError: Collection not found: ", e.collection_id)
end

struct CollectionNotEmptyError <: NumerousError
    collection_id::String
end
function Base.showerror(io::IO, e::CollectionNotEmptyError)
    print(
        io,
        "CollectionNotEmptyError: Collection '",
        e.collection_id,
        "' is not empty and cannot be deleted.",
    )
end

struct OrganizationMismatchError <: NumerousError
    parent_id::String
    parent_organization_id::String
    requested_organization_id::String
end
function Base.showerror(io::IO, e::OrganizationMismatchError)
    print(
        io,
        "OrganizationMismatchError: Parent collection '",
        e.parent_id,
        "' belongs to organization '",
        e.parent_organization_id,
        "', not '",
        e.requested_organization_id,
        "'",
    )
end

struct DocumentDoesNotExistError <: NumerousError
    collection_id::String
    key::String
end
function Base.showerror(io::IO, e::DocumentDoesNotExistError)
    print(
        io,
        "DocumentDoesNotExistError: Document '",
        e.key,
        "' does not exist in collection '",
        e.collection_id,
        "'",
    )
end

struct OrganizationNotFoundError <: NumerousError
    organization_id::String
end
function Base.showerror(io::IO, e::OrganizationNotFoundError)
    print(io, "OrganizationNotFoundError: Organization not found: ", e.organization_id)
end

struct TaskInstanceNotFoundError <: NumerousError
    instance_id::String
end
function Base.showerror(io::IO, e::TaskInstanceNotFoundError)
    print(io, "TaskInstanceNotFoundError: Task instance not found: ", e.instance_id)
end

struct GraphQLError <: NumerousError
    message::String
    errors::Vector{Any}
end
GraphQLError(message::AbstractString) = GraphQLError(String(message), Any[])
function Base.showerror(io::IO, e::GraphQLError)
    print(io, "GraphQLError: ", e.message)
end

struct NumerousFileError <: NumerousError
    message::String
end
function Base.showerror(io::IO, e::NumerousFileError)
    print(io, "NumerousFileError: ", e.message)
end

struct SessionError <: NumerousError
    message::String
end
function Base.showerror(io::IO, e::SessionError)
    print(io, "SessionError: ", e.message)
end

struct CallerIdentityError <: NumerousError
    message::String
end
function Base.showerror(io::IO, e::CallerIdentityError)
    print(io, "CallerIdentityError: ", e.message)
end
