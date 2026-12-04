"""
Task execution context backed by Julia's `task_local_storage()` with automatic
platform environment fallback (`NUMEROUS_TASK_INSTANCE_ID`, `NUMEROUS_INPUT_DATA`,
and legacy `TASK_DATA_INPUT`).
"""

const _TLS_CONTROLLER_KEY = :_numerous_task_controller
const _TLS_INPUTS_KEY = :_numerous_task_inputs

function _with_task_context(
    fn::Function, controller::AbstractTaskController, inputs::Dict{String,Any}
)
    tls = task_local_storage()
    had_ctrl = haskey(tls, _TLS_CONTROLLER_KEY)
    prev_ctrl = had_ctrl ? tls[_TLS_CONTROLLER_KEY] : nothing
    had_inputs = haskey(tls, _TLS_INPUTS_KEY)
    prev_inputs = had_inputs ? tls[_TLS_INPUTS_KEY] : nothing

    tls[_TLS_CONTROLLER_KEY] = controller
    tls[_TLS_INPUTS_KEY] = inputs
    try
        return fn()
    finally
        if had_ctrl
            tls[_TLS_CONTROLLER_KEY] = prev_ctrl
        else
            delete!(tls, _TLS_CONTROLLER_KEY)
        end
        if had_inputs
            tls[_TLS_INPUTS_KEY] = prev_inputs
        else
            delete!(tls, _TLS_INPUTS_KEY)
        end
    end
end

"""
    get_task_inputs() -> Dict{String, Any}

Return the inputs dictionary for the currently running task. Falls back to
`NUMEROUS_INPUT_DATA` (then legacy `TASK_DATA_INPUT`) when running inside a
platform task container.
"""
function get_task_inputs()::Dict{String,Any}
    tls = task_local_storage()
    if haskey(tls, _TLS_INPUTS_KEY) && tls[_TLS_INPUTS_KEY] !== nothing
        return tls[_TLS_INPUTS_KEY]::Dict{String,Any}
    end
    raw = get(ENV, "NUMEROUS_INPUT_DATA", nothing)
    if raw === nothing || isempty(raw)
        raw = get(ENV, "TASK_DATA_INPUT", nothing)
    end
    inputs = if (raw !== nothing && !isempty(raw))
        deserialize_task_inputs(raw)
    else
        Dict{String,Any}()
    end
    tls[_TLS_INPUTS_KEY] = inputs
    return inputs
end

"""
    get_task_controller(; client=nothing, local_fallback=false) -> AbstractTaskController

Return the active `AbstractTaskController` for the current task execution, or
construct a `PlatformTaskController` when `NUMEROUS_TASK_INSTANCE_ID` is set.
When `local_fallback=true`, standalone local scripts (e.g. `julia simulate.jl`)
receive a `LocalTaskController` instead of throwing.
"""
function get_task_controller(;
    client::Union{Nothing,AbstractNumerousClient} = nothing, local_fallback::Bool = false
)::AbstractTaskController
    tls = task_local_storage()
    if haskey(tls, _TLS_CONTROLLER_KEY) && tls[_TLS_CONTROLLER_KEY] !== nothing
        return tls[_TLS_CONTROLLER_KEY]::AbstractTaskController
    end

    instance_id = get(ENV, "NUMEROUS_TASK_INSTANCE_ID", nothing)
    if instance_id === nothing || isempty(instance_id)
        if local_fallback
            state = TaskInstanceState(
                string(uuid4()),
                "local",
                TASK_RUNNING,
                0.0,
                get_task_inputs(),
                WORKLOAD_LOCAL,
                Dates.now(Dates.UTC),
            )
            ctrl = LocalTaskController(state)
            state.controller = ctrl
            tls[_TLS_CONTROLLER_KEY] = ctrl
            return ctrl
        end
        throw(
            ErrorException(
                "No task controller available. Must be called within a task execution context, or NUMEROUS_TASK_INSTANCE_ID must be set (platform mode).",
            ),
        )
    end

    c = client === nothing ? graphql_client_from_env() : client
    backend_inst = client_task_instance(c, instance_id)
    if backend_inst === nothing
        throw(TaskInstanceNotFoundError(instance_id))
    end
    state = TaskInstanceState(
        instance_id,
        backend_inst.task_id,
        TASK_RUNNING,
        0.0,
        get_task_inputs(),
        WORKLOAD_REMOTE,
        Dates.now(Dates.UTC),
    )
    ctrl = PlatformTaskController(state, c)
    state.controller = ctrl
    tls[_TLS_CONTROLLER_KEY] = ctrl
    return ctrl
end
