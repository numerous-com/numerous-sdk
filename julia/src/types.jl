"""
Core value types shared across clients, collections, organizations, and tasks.
"""

struct Tag
    key::String
    value::String
end

struct CollectionIdentifier
    id::String
    key::String
end

struct CollectionDocumentIdentifier
    id::String
    key::String
    data::Union{Nothing,String}
    tags::Union{Nothing,Dict{String,String}}
end

function CollectionDocumentIdentifier(id::AbstractString, key::AbstractString)
    return CollectionDocumentIdentifier(String(id), String(key), nothing, nothing)
end

struct CollectionFileIdentifier
    id::String
    key::String
end

struct OrganizationData
    id::String
    slug::String
end

@enum TaskStatus begin
    TASK_PENDING
    TASK_RUNNING
    TASK_COMPLETED
    TASK_FAILED
    TASK_CANCELLED
end

const _TASK_STATUS_NAMES = Dict{TaskStatus,String}(
    TASK_PENDING => "pending",
    TASK_RUNNING => "running",
    TASK_COMPLETED => "completed",
    TASK_FAILED => "failed",
    TASK_CANCELLED => "cancelled",
)

const _NAME_TO_TASK_STATUS = Dict{String,TaskStatus}(
    "pending" => TASK_PENDING,
    "running" => TASK_RUNNING,
    "completed" => TASK_COMPLETED,
    "failed" => TASK_FAILED,
    "cancelled" => TASK_CANCELLED,
)

function task_status_name(status::TaskStatus)::String
    return _TASK_STATUS_NAMES[status]
end

function parse_task_status(name::AbstractString)::TaskStatus
    lowered = lowercase(strip(String(name)))
    if haskey(_NAME_TO_TASK_STATUS, lowered)
        return _NAME_TO_TASK_STATUS[lowered]
    end
    throw(ArgumentError("Invalid TaskStatus: $(name)"))
end

@enum TaskWorkload begin
    WORKLOAD_LOCAL
    WORKLOAD_REMOTE
end

struct TaskLogEntry
    timestamp::DateTime
    text::String
end

struct TaskLogsPage
    entries::Vector{TaskLogEntry}
    end_cursor::Union{Nothing,String}
    has_next_page::Bool
end

struct BackendTaskDefinition
    id::String
    command::Vector{String}
end

struct BackendTaskInstance
    id::String
    task_id::String
    created_at::Union{Nothing,String}
    input::Union{Nothing,String}
    output::Union{Nothing,String}
    progress_value::Union{Nothing,Float64}
    workload_status::String
    exit_code::Union{Nothing,Int}
end
