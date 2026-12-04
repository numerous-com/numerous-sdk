"""
Local concurrent (`Threads.@spawn`) and Platform polling task executors.
"""

abstract type AbstractTaskExecutor end

struct LocalTaskExecutor <: AbstractTaskExecutor end

function _invoke_local_task_func(
    f::Function, ctrl::AbstractTaskController, inputs::Dict{String,Any}
)
    kw = Pair{Symbol,Any}[Symbol(k) => v for (k, v) in pairs(inputs)]
    if hasmethod(f, Tuple{})
        m = which(f, Tuple{})
        kw_names = Base.kwarg_decl(m)
        has_var_kw = any(s -> endswith(String(s), "..."), kw_names)
        accepts_ctrl = (:task_controller in kw_names) || has_var_kw
        if accepts_ctrl
            if has_var_kw
                return f(; task_controller = ctrl, kw...)
            end
            filtered = Pair{Symbol,Any}[p for p in kw if p.first in kw_names]
            return f(; task_controller = ctrl, filtered...)
        end
        if has_var_kw || all(p -> p.first in kw_names, kw)
            return f(; kw...)
        end
        if isempty(kw_names) && hasmethod(f, Tuple{Dict{String,Any}})
            return f(inputs)
        end
        filtered = Pair{Symbol,Any}[p for p in kw if p.first in kw_names]
        return f(; filtered...)
    elseif hasmethod(f, Tuple{Dict{String,Any}})
        return f(inputs)
    end
    return f(; kw...)
end

function _execute_local_task(task_def::TaskDefinition, state::TaskInstanceState)
    lock(state.lock) do
        state.status = TASK_RUNNING
        if state.controller === nothing
            state.controller = LocalTaskController(state)
        end
    end
    ctrl = state.controller::AbstractTaskController

    try
        _with_task_context(ctrl, state.inputs) do
            ret = _invoke_local_task_func(task_def.func, ctrl, state.inputs)
            lock(state.lock) do
                if state.output === nothing && ret !== nothing
                    state.result = ret
                end
            end
        end
    catch err
        ex = err isa Exception ? err : ErrorException(string(err))
        lock(state.lock) do
            state.error = ex
            state.status = TASK_FAILED
        end
        rethrow()
    end

    lock(state.lock) do
        state.status = should_stop(ctrl) ? TASK_CANCELLED : TASK_COMPLETED
    end
    return state.result
end

function executor_submit(
    ::LocalTaskExecutor, task_def::TaskDefinition, state::TaskInstanceState
)::Task
    t = Threads.@spawn _execute_local_task(task_def, state)
    state.task = t
    return t
end

# ---------------------------------------------------------------------------
# PlatformExecutor
# ---------------------------------------------------------------------------

struct PlatformExecutor <: AbstractTaskExecutor
    client::AbstractNumerousClient
    organization_slug::String
    deploy_id::String
    store::PlatformTaskStore
    poll_interval::Float64
end

function PlatformExecutor(
    client::AbstractNumerousClient,
    organization_slug::AbstractString,
    deploy_id::AbstractString,
    store::PlatformTaskStore;
    poll_interval::Real = 5.0,
)
    return PlatformExecutor(
        client, String(organization_slug), String(deploy_id), store, Float64(poll_interval)
    )
end

function _poll_platform_completion(
    exec::PlatformExecutor, instance_id::String, state::TaskInstanceState
)
    while true
        inst = store_get_task_instance(exec.store, instance_id)
        if inst === nothing
            err = TaskInstanceNotFoundError(instance_id)
            lock(state.lock) do
                state.error = err
                state.status = TASK_FAILED
            end
            throw(err)
        end

        lock(state.lock) do
            state.status = inst.status
            state.progress = inst.progress
            state.result = inst.result
            state.error = inst.error
            state.output = inst.output
            state.controller = inst.controller
        end

        if is_done(inst)
            if inst.error !== nothing
                throw(inst.error)
            end
            return inst.result
        end

        sleep(exec.poll_interval)
    end
end

function executor_submit(
    exec::PlatformExecutor, task_def::TaskDefinition, state::TaskInstanceState
)::Task
    input_encoded = isempty(state.inputs) ? nothing : serialize_task_inputs(state.inputs)
    instance_id = client_task_start(
        exec.client, exec.organization_slug, exec.deploy_id, task_def.name, input_encoded
    )
    lock(state.lock) do
        state.id = instance_id
        state.workload = WORKLOAD_REMOTE
        state.controller = PlatformTaskController(state, exec.client)
    end
    t = @async _poll_platform_completion(exec, instance_id, state)
    state.task = t
    return t
end
