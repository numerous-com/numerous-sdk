"""
In-memory and platform-backed task stores.
"""

abstract type AbstractTaskStore end

# ---------------------------------------------------------------------------
# InMemoryTaskStore
# ---------------------------------------------------------------------------

struct InMemoryTaskStore <: AbstractTaskStore
    _definitions::Dict{String,TaskDefinition}
    _instances::Dict{String,TaskInstanceState}
    lock::ReentrantLock
    InMemoryTaskStore() = new(
        Dict{String,TaskDefinition}(), Dict{String,TaskInstanceState}(), ReentrantLock()
    )
end

function store_register_task!(
    store::InMemoryTaskStore, task_def::TaskDefinition
)::TaskDefinition
    lock(store.lock) do
        store._definitions[task_def.id] = task_def
    end
    return task_def
end

function store_get_task_definition(
    store::InMemoryTaskStore, task_id::AbstractString
)::Union{Nothing,TaskDefinition}
    return lock(store.lock) do
        get(store._definitions, String(task_id), nothing)
    end
end

function store_list_task_definitions(store::InMemoryTaskStore)::Vector{TaskDefinition}
    return lock(store.lock) do
        collect(values(store._definitions))
    end
end

function store_register_instance!(
    store::InMemoryTaskStore, state::TaskInstanceState
)::TaskInstanceState
    lock(store.lock) do
        store._instances[state.id] = state
    end
    return state
end

function store_get_task_instance(
    store::InMemoryTaskStore, instance_id::AbstractString
)::Union{Nothing,TaskInstanceState}
    return lock(store.lock) do
        get(store._instances, String(instance_id), nothing)
    end
end

function store_list_task_instances(
    store::InMemoryTaskStore, task_id::Union{Nothing,AbstractString} = nothing
)::Vector{TaskInstanceState}
    return lock(store.lock) do
        if task_id !== nothing
            tid = String(task_id)
            return TaskInstanceState[
                inst for inst in values(store._instances) if inst.task_id == tid
            ]
        end
        return collect(values(store._instances))
    end
end

# ---------------------------------------------------------------------------
# PlatformTaskStore
# ---------------------------------------------------------------------------

function _platform_task_placeholder(args...; kwargs...)
    throw(
        ErrorException(
            "This task function should not be called directly. Task execution happens on the platform backend.",
        ),
    )
end

struct PlatformTaskStore <: AbstractTaskStore
    client::AbstractNumerousClient
    organization_slug::String
    deploy_id::String
end

function PlatformTaskStore(
    client::AbstractNumerousClient,
    organization_slug::AbstractString,
    deploy_id::AbstractString,
)
    return PlatformTaskStore(client, String(organization_slug), String(deploy_id))
end

store_register_task!(::PlatformTaskStore, task_def::TaskDefinition)::TaskDefinition =
    TaskDefinition(
        task_def.name,
        task_def.name,
        task_def.func;
        app_id = task_def.app_id,
        command = task_def.command,
    )

store_register_instance!(::PlatformTaskStore, state::TaskInstanceState)::TaskInstanceState =
    state

function store_list_task_definitions(store::PlatformTaskStore)::Vector{TaskDefinition}
    backend_tasks = client_deployment_tasks(
        store.client, store.organization_slug, store.deploy_id
    )
    return TaskDefinition[
        TaskDefinition(bt.id, bt.id, _platform_task_placeholder; command = bt.command) for
        bt in backend_tasks
    ]
end

function store_get_task_definition(
    store::PlatformTaskStore, task_id::AbstractString
)::Union{Nothing,TaskDefinition}
    tid = String(task_id)
    for def in store_list_task_definitions(store)
        if def.id == tid
            return def
        end
    end
    return nothing
end

function _map_backend_status(
    backend_status::AbstractString, exit_code::Union{Nothing,Int}
)::TaskStatus
    if exit_code !== nothing
        return exit_code == 0 ? TASK_COMPLETED : TASK_FAILED
    end
    upper = uppercase(String(backend_status))
    if upper == "PENDING"
        return TASK_PENDING
    elseif upper == "RUNNING"
        return TASK_RUNNING
    elseif upper == "STOPPED"
        return TASK_CANCELLED
    else
        return TASK_FAILED
    end
end

function _backend_to_state(
    store::PlatformTaskStore, inst::BackendTaskInstance
)::TaskInstanceState
    inputs =
        inst.input !== nothing ? deserialize_task_inputs(inst.input) : Dict{String,Any}()
    output =
        inst.output !== nothing ? deserialize_task_output(inst.output) : Dict{String,Any}()
    result = get(output, "result", nothing)
    status = _map_backend_status(inst.workload_status, inst.exit_code)
    progress = inst.progress_value === nothing ? 0.0 : inst.progress_value / 100.0
    created_at = if inst.created_at !== nothing
        _parse_iso_datetime(inst.created_at)
    else
        Dates.now(Dates.UTC)
    end
    state = TaskInstanceState(
        inst.id,
        inst.task_id,
        status,
        progress,
        inputs,
        WORKLOAD_REMOTE,
        created_at;
        output = output,
        result = result,
    )
    state.controller = PlatformTaskController(state, store.client)
    return state
end

function store_get_task_instance(
    store::PlatformTaskStore, instance_id::AbstractString
)::Union{Nothing,TaskInstanceState}
    raw = client_task_instance(store.client, instance_id)
    raw === nothing && return nothing
    return _backend_to_state(store, raw)
end

function store_list_task_instances(
    store::PlatformTaskStore, task_id::Union{Nothing,AbstractString} = nothing
)::Vector{TaskInstanceState}
    if task_id === nothing
        throw(
            ArgumentError(
                "Platform store requires task_id to list instances. Cannot list all instances across all tasks.",
            ),
        )
    end
    raw_list = client_task_instances(
        store.client, store.organization_slug, store.deploy_id, task_id
    )
    return TaskInstanceState[_backend_to_state(store, inst) for inst in raw_list]
end
