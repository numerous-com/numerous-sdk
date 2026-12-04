"""
Core mutable task types and local/platform TaskController implementations.
"""

abstract type AbstractTaskController end

struct TaskDefinition
    id::String
    name::String
    func::Function
    app_id::Union{Nothing,String}
    app_version_id::Union{Nothing,String}
    command::Union{Nothing,Vector{String}}
end

function TaskDefinition(
    id::AbstractString,
    name::AbstractString,
    func::Function;
    app_id::Union{Nothing,AbstractString} = nothing,
    app_version_id::Union{Nothing,AbstractString} = nothing,
    command::Union{Nothing,Vector{String}} = nothing,
)
    return TaskDefinition(
        String(id),
        String(name),
        func,
        app_id === nothing ? nothing : String(app_id),
        app_version_id === nothing ? nothing : String(app_version_id),
        command,
    )
end

mutable struct TaskInstanceState
    id::String
    task_id::String
    status::TaskStatus
    progress::Float64
    progress_message::Union{Nothing,String}
    inputs::Dict{String,Any}
    workload::TaskWorkload
    created_at::DateTime
    output::Union{Nothing,Dict{String,Any}}
    result::Any
    error::Union{Nothing,Exception}
    task::Union{Nothing,Task}
    controller::Union{Nothing,AbstractTaskController}
    lock::ReentrantLock
end

function TaskInstanceState(
    id::AbstractString,
    task_id::AbstractString,
    status::TaskStatus,
    progress::Real,
    inputs::AbstractDict,
    workload::TaskWorkload,
    created_at::DateTime;
    progress_message::Union{Nothing,AbstractString} = nothing,
    output::Union{Nothing,AbstractDict} = nothing,
    result = nothing,
    error::Union{Nothing,Exception} = nothing,
    task::Union{Nothing,Task} = nothing,
    controller::Union{Nothing,AbstractTaskController} = nothing,
)
    return TaskInstanceState(
        String(id),
        String(task_id),
        status,
        Float64(progress),
        progress_message === nothing ? nothing : String(progress_message),
        Dict{String,Any}(String(k) => v for (k, v) in pairs(inputs)),
        workload,
        created_at,
        if output === nothing
            nothing
        else
            Dict{String,Any}(String(k) => v for (k, v) in pairs(output))
        end,
        result,
        error,
        task,
        controller,
        ReentrantLock(),
    )
end

function is_done(state::TaskInstanceState)::Bool
    return lock(state.lock) do
        state.status in (TASK_COMPLETED, TASK_FAILED, TASK_CANCELLED)
    end
end

function get_progress(state::TaskInstanceState)::Float64
    return lock(state.lock) do
        state.progress
    end
end

function get_status(state::TaskInstanceState)::TaskStatus
    return lock(state.lock) do
        state.status
    end
end

function get_output(state::TaskInstanceState)::Union{Nothing,Dict{String,Any}}
    return lock(state.lock) do
        state.output === nothing ? nothing : copy(state.output)
    end
end

function stop!(state::TaskInstanceState)
    if state.controller !== nothing
        request_stop!(state.controller)
    end
    return state
end

# ---------------------------------------------------------------------------
# LocalTaskController
# ---------------------------------------------------------------------------

mutable struct LocalTaskController <: AbstractTaskController
    state::TaskInstanceState
    _should_stop::Bool
    LocalTaskController(state::TaskInstanceState) = new(state, false)
end

function should_stop(ctrl::LocalTaskController)::Bool
    return lock(ctrl.state.lock) do
        ctrl._should_stop
    end
end

function request_stop!(ctrl::LocalTaskController)
    lock(ctrl.state.lock) do
        ctrl._should_stop = true
    end
    return nothing
end

function set_progress!(
    ctrl::LocalTaskController,
    progress::Real;
    message::Union{Nothing,AbstractString} = nothing,
)
    p = Float64(progress)
    if !(0.0 <= p <= 1.0)
        throw(ArgumentError("Progress must be between 0 and 1"))
    end
    lock(ctrl.state.lock) do
        ctrl.state.progress = p
        if message !== nothing
            ctrl.state.progress_message = String(message)
        end
    end
    return nothing
end

function set_status!(ctrl::LocalTaskController, status::Union{AbstractString,TaskStatus})
    resolved = status isa TaskStatus ? status : parse_task_status(status)
    lock(ctrl.state.lock) do
        ctrl.state.status = resolved
    end
    return nothing
end

function set_output!(ctrl::LocalTaskController, output::AbstractDict)
    out_dict = Dict{String,Any}(String(k) => v for (k, v) in pairs(output))
    lock(ctrl.state.lock) do
        ctrl.state.output = out_dict
        ctrl.state.result = get(out_dict, "result", nothing)
    end
    return nothing
end

# ---------------------------------------------------------------------------
# PlatformTaskController
# ---------------------------------------------------------------------------

mutable struct PlatformTaskController <: AbstractTaskController
    state::TaskInstanceState
    client::AbstractNumerousClient
    _should_stop::Bool
    PlatformTaskController(state::TaskInstanceState, client::AbstractNumerousClient) =
        new(state, client, false)
end

should_stop(ctrl::PlatformTaskController)::Bool = ctrl._should_stop

function request_stop!(ctrl::PlatformTaskController)
    ctrl._should_stop = true
    client_task_stop(ctrl.client, ctrl.state.id)
    return nothing
end

function set_progress!(
    ctrl::PlatformTaskController,
    progress::Real;
    message::Union{Nothing,AbstractString} = nothing,
)
    p = Float64(progress)
    if !(0.0 <= p <= 1.0)
        throw(ArgumentError("Progress must be between 0 and 1"))
    end
    client_task_instance_update_progress(
        ctrl.client, ctrl.state.id; value = p * 100.0, message = message
    )
    lock(ctrl.state.lock) do
        ctrl.state.progress = p
        if message !== nothing
            ctrl.state.progress_message = String(message)
        end
    end
    return nothing
end

function set_status!(::PlatformTaskController, ::Union{AbstractString,TaskStatus})
    throw(
        ErrorException(
            "Cannot set status in platform mode. Status is determined by the backend based on task execution state.",
        ),
    )
end

function set_output!(ctrl::PlatformTaskController, output::AbstractDict)
    out_dict = Dict{String,Any}(String(k) => v for (k, v) in pairs(output))
    encoded = serialize_task_output(out_dict)
    client_task_instance_set_output(ctrl.client, ctrl.state.id, encoded)
    lock(ctrl.state.lock) do
        ctrl.state.output = out_dict
        ctrl.state.result = get(out_dict, "result", nothing)
    end
    return nothing
end
