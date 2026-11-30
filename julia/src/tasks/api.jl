"""
High-level Task management API: registration, `@numerous_task`, execution,
waiting, stopping, and task log retrieval.
"""

const _TASK_RUNTIME_LOCK = ReentrantLock()
const _TASK_STORE = Ref{Union{Nothing,AbstractTaskStore}}(nothing)
const _TASK_EXECUTOR = Ref{Union{Nothing,AbstractTaskExecutor}}(nothing)
const _TASK_CLIENT = Ref{Union{Nothing,AbstractNumerousClient}}(nothing)

function _is_platform_executor_mode()::Bool
    return get(ENV, "NUMEROUS_EXECUTOR", "") == "NUMEROUS_PLATFORM_EXECUTOR"
end

function _is_platform_task_instance()::Bool
    return haskey(ENV, "NUMEROUS_TASK_INSTANCE_ID") &&
           !isempty(ENV["NUMEROUS_TASK_INSTANCE_ID"])
end

function _init_task_runtime!(;
    client::Union{Nothing,AbstractNumerousClient} = nothing, poll_interval::Real = 5.0
)
    lock(_TASK_RUNTIME_LOCK) do
        if _TASK_STORE[] !== nothing && _TASK_EXECUTOR[] !== nothing
            return nothing
        end
        if _is_platform_executor_mode()
            org_id = get(ENV, "NUMEROUS_ORGANIZATION_ID", nothing)
            if org_id === nothing || isempty(org_id)
                throw(OrganizationIDMissingError())
            end
            c = client === nothing ? graphql_client_from_env() : client
            deploy_id = get_deployment_id_from_env()
            org_data = client_get_organization(c, org_id)
            if org_data === nothing
                throw(OrganizationNotFoundError(org_id))
            end
            store = PlatformTaskStore(c, org_data.slug, deploy_id)
            exec = PlatformExecutor(
                c, org_data.slug, deploy_id, store; poll_interval = poll_interval
            )
            _TASK_CLIENT[] = c
            _TASK_STORE[] = store
            _TASK_EXECUTOR[] = exec
        else
            _TASK_CLIENT[] = client
            _TASK_STORE[] = InMemoryTaskStore()
            _TASK_EXECUTOR[] = LocalTaskExecutor()
        end
    end
    return nothing
end

function reset_task_runtime!()
    lock(_TASK_RUNTIME_LOCK) do
        _TASK_STORE[] = nothing
        _TASK_EXECUTOR[] = nothing
        _TASK_CLIENT[] = nothing
    end
    return nothing
end

function _get_task_store()::AbstractTaskStore
    _init_task_runtime!()
    return _TASK_STORE[]::AbstractTaskStore
end

function _get_task_executor()::AbstractTaskExecutor
    _init_task_runtime!()
    return _TASK_EXECUTOR[]::AbstractTaskExecutor
end

function create_task_definition(
    func::Function;
    name::Union{Nothing,AbstractString} = nothing,
    app_id::Union{Nothing,AbstractString} = nothing,
)::TaskDefinition
    resolved_name = name === nothing ? string(nameof(func)) : String(name)
    return TaskDefinition(string(uuid4()), resolved_name, func; app_id = app_id)
end

function create_task_instance(
    task_def::TaskDefinition, inputs::AbstractDict; workload::TaskWorkload = WORKLOAD_LOCAL
)::TaskInstanceState
    return TaskInstanceState(
        string(uuid4()),
        task_def.id,
        TASK_PENDING,
        0.0,
        inputs,
        workload,
        Dates.now(Dates.UTC),
    )
end

function register_task(task_def::TaskDefinition)::TaskDefinition
    return store_register_task!(_get_task_store(), task_def)
end

function register_task(
    func::Function;
    name::Union{Nothing,AbstractString} = nothing,
    app_id::Union{Nothing,AbstractString} = nothing,
)::TaskDefinition
    def = create_task_definition(func; name = name, app_id = app_id)
    return register_task(def)
end

function get_task_definition(task_id::AbstractString)::Union{Nothing,TaskDefinition}
    return store_get_task_definition(_get_task_store(), task_id)
end

function list_task_definitions()::Vector{TaskDefinition}
    return store_list_task_definitions(_get_task_store())
end

function get_task_instance(instance_id::AbstractString)::Union{Nothing,TaskInstanceState}
    return store_get_task_instance(_get_task_store(), instance_id)
end

function list_task_instances(
    task_id::Union{Nothing,AbstractString} = nothing
)::Vector{TaskInstanceState}
    return store_list_task_instances(_get_task_store(), task_id)
end

function run_task(
    task_def::TaskDefinition,
    inputs::AbstractDict = Dict{String,Any}();
    block::Bool = false,
    workload::TaskWorkload = WORKLOAD_LOCAL,
)::TaskInstanceState
    state = create_task_instance(task_def, inputs; workload = workload)
    store_register_instance!(_get_task_store(), state)
    t = executor_submit(_get_task_executor(), task_def, state)
    if block
        fetch(t)
    end
    return state
end

function wait_for_completion(state::TaskInstanceState)
    if state.task !== nothing
        return fetch(state.task)
    end
    return state.result
end

function stop_task_instance!(instance_id::AbstractString)::Union{Nothing,TaskInstanceState}
    state = get_task_instance(instance_id)
    if state !== nothing
        stop!(state)
    end
    return state
end

function get_task_logs(
    instance_id::AbstractString;
    last::Union{Nothing,Integer} = nothing,
    after::Union{Nothing,DateTime,AbstractString} = nothing,
    client::Union{Nothing,AbstractNumerousClient} = nothing,
)::TaskLogsPage
    c = if client !== nothing
        client
    elseif _TASK_CLIENT[] !== nothing
        _TASK_CLIENT[]::AbstractNumerousClient
    else
        graphql_client_from_env()
    end
    return client_task_instance_logs(c, instance_id; last = last, after = after)
end

"""
    run_task_entrypoint(fn::Function; local_fallback=true, client=nothing)

Run a standalone Julia task script entrypoint `fn(inputs, ctrl)` so it behaves
identically both locally (`julia simulate.jl`) and inside a Numerous platform
task container (`NUMEROUS_TASK_INSTANCE_ID` set).

If `fn` returns a `Dict` and `set_output!` was not already called on `ctrl`,
the returned dictionary is automatically stored via `set_output!`.
"""
function run_task_entrypoint(
    fn::Function;
    local_fallback::Bool = true,
    client::Union{Nothing,AbstractNumerousClient} = nothing,
)
    inputs = get_task_inputs()
    ctrl = get_task_controller(; client = client, local_fallback = local_fallback)
    ret = fn(inputs, ctrl)
    if ret isa AbstractDict && ctrl.state.output === nothing
        set_output!(ctrl, ret)
    end
    return ret
end

"""
    @numerous_task function my_task(; x=1) ... end
    @numerous_task "custom_name" function my_task(; x=1) ... end

Define a function and automatically register it as a Numerous `TaskDefinition`.
Returns the registered `TaskDefinition`.
"""
macro numerous_task(expr)
    return _numerous_task_macro(nothing, expr)
end

macro numerous_task(name, expr)
    return _numerous_task_macro(name, expr)
end

function _numerous_task_macro(name, expr)
    if !(expr isa Expr && (expr.head == :function || expr.head == :(=)))
        throw(ArgumentError("@numerous_task must decorate a function definition"))
    end
    sig = expr.args[1]
    fname = if sig isa Expr && sig.head == :call
        sig.args[1]
    elseif sig isa Expr && sig.head == :(::) && sig.args[1] isa Expr
        sig.args[1].args[1]
    else
        throw(ArgumentError("Could not extract function name in @numerous_task"))
    end
    name_expr = name === nothing ? string(fname) : name
    return esc(
        quote
            $expr
            $(Numerous).register_task($fname; name = $name_expr)
        end,
    )
end
