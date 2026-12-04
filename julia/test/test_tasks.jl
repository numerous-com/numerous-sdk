using Base64
using Dates

@numerous_task "macro_double" function _macro_double_fn(; x = 0)
    ctrl = get_task_controller()
    inputs = get_task_inputs()
    set_progress!(ctrl, 0.5; message = "Halfway")
    set_output!(ctrl, Dict("result" => inputs["x"] * 2))
    set_progress!(ctrl, 1.0; message = "Done")
    return inputs["x"] * 2
end

@testset "Tasks (Serialization, Local & Platform)" begin
    @testset "Task serialization & status helpers" begin
        @test task_status_name(TASK_RUNNING) == "running"
        @test parse_task_status("COMPLETED") == TASK_COMPLETED
        @test_throws ArgumentError parse_task_status("not_a_status")

        # Raw UTF-8 JSON (platform NUMEROUS_INPUT_DATA)
        @test deserialize_task_inputs("""{"x": 42, "label": "ok"}""") ==
            Dict("x" => 42, "label" => "ok")

        # Base64 JSON (GraphQL fields)
        enc = serialize_task_inputs(Dict("alpha" => 3.5))
        @test deserialize_task_inputs(enc) == Dict("alpha" => 3.5)

        out_enc = serialize_task_output(Dict("result" => [1, 2, 3]))
        @test deserialize_task_output(out_enc) == Dict("result" => [1, 2, 3])

        # Fallbacks & empty
        @test deserialize_task_inputs(nothing) == Dict{String,Any}()
        @test deserialize_task_inputs("") == Dict{String,Any}()
        @test deserialize_task_inputs("not!valid!base64!") ==
            Dict("_raw" => "not!valid!base64!")
        @test deserialize_task_inputs(Base64.base64encode("[1,2]")) ==
            Dict("_raw" => "[1,2]")
        @test deserialize_task_inputs(Base64.base64encode("plain text")) ==
            Dict("_raw" => "plain text")

        # Progress scaling
        @test serialize_task_progress(0.25) == Dict("value" => 25.0)
        @test serialize_task_progress(0.5; message = "Working") ==
            Dict("value" => 50.0, "message" => "Working")
        @test_throws ArgumentError serialize_task_progress(-0.1)
        @test_throws ArgumentError serialize_task_progress(1.1)
    end

    @testset "Local execution, @numerous_task, stop, and errors" begin
        reset_task_runtime!()
        withenv("NUMEROUS_EXECUTOR" => nothing, "NUMEROUS_TASK_INSTANCE_ID" => nothing) do
            # Register via helper & macro definition
            def = register_task(_macro_double_fn; name = "double_it")
            @test get_task_definition(def.id) == def
            @test any(d -> d.id == def.id, list_task_definitions())

            inst = run_task(def, Dict("x" => 21); block = true)
            @test is_done(inst)
            @test get_status(inst) == TASK_COMPLETED
            @test get_progress(inst) == 1.0
            @test inst.progress_message == "Done"
            @test get_output(inst) == Dict("result" => 42)
            @test wait_for_completion(inst) == 42
            @test get_task_instance(inst.id) === inst
            @test length(list_task_instances(def.id)) == 1
            @test !isempty(list_task_instances())

            # Cooperative cancellation
            started = Channel{Bool}(1)
            can_exit = Channel{Bool}(1)
            cancel_def = register_task(
                (; task_controller) -> begin
                    put!(started, true)
                    take!(can_exit)
                    return should_stop(task_controller)
                end;
                name = "cancellable",
            )
            c_inst = run_task(cancel_def, Dict{String,Any}())
            take!(started)
            stop_task_instance!(c_inst.id)
            put!(can_exit, true)
            wait_for_completion(c_inst)
            @test get_status(c_inst) == TASK_CANCELLED

            # Failing task sets TASK_FAILED
            fail_def = register_task(() -> throw(ErrorException("boom")); name = "failing")
            f_inst = run_task(fail_def, Dict{String,Any}())
            @test_throws TaskFailedException wait_for_completion(f_inst)
            @test get_status(f_inst) == TASK_FAILED
            @test f_inst.error !== nothing

            # LocalTaskController validation & status setter
            local_ctrl = LocalTaskController(inst)
            @test_throws ArgumentError set_progress!(local_ctrl, 2.0)
            set_status!(local_ctrl, "running")
            @test get_status(inst) == TASK_RUNNING

            # get_task_controller outside context without env throws
            @test_throws ErrorException get_task_controller()
        end
        reset_task_runtime!()
    end

    @testset "Platform store, controller, executor, context & task logs" begin
        mock = start_mock_server()
        reset_task_runtime!()
        try
            client = GraphQLClient(mock.gql_url, "org-1", "test-token")
            store = PlatformTaskStore(client, "acme-slug", "deploy-1")

            defs = Numerous.store_list_task_definitions(store)
            @test [d.id for d in defs] == ["sim-task", "etl-task"]
            @test Numerous.store_get_task_definition(store, "sim-task").command ==
                ["julia", "run.jl"]
            @test Numerous.store_get_task_definition(store, "nope") === nothing
            @test_throws ErrorException defs[1].func()

            @test_throws ArgumentError Numerous.store_list_task_instances(store, nothing)
            instances = Numerous.store_list_task_instances(store, "sim-task")
            @test length(instances) == 1
            @test instances[1].status == TASK_COMPLETED
            @test instances[1].result == 25

            failed = Numerous.store_get_task_instance(store, "inst-failed")
            @test failed.status == TASK_FAILED

            # PlatformTaskController mutations
            ctrl = PlatformTaskController(instances[1], client)
            @test !should_stop(ctrl)
            set_progress!(ctrl, 0.75; message = "Post-processing")
            @test mock.task_progress_updates[end]["value"] == 75.0
            @test mock.task_progress_updates[end]["message"] == "Post-processing"
            @test_throws ArgumentError set_progress!(ctrl, 1.5)
            @test_throws ErrorException set_status!(ctrl, TASK_RUNNING)

            set_output!(ctrl, Dict("result" => 99))
            @test deserialize_task_output(mock.task_outputs["inst-1"]) ==
                Dict("result" => 99)

            request_stop!(ctrl)
            @test should_stop(ctrl)
            @test "inst-1" in mock.stopped_tasks

            # PlatformExecutor polling from RUNNING -> COMPLETED
            exec = PlatformExecutor(
                client, "acme-slug", "deploy-1", store; poll_interval = 0.01
            )
            sim_def = TaskDefinition("sim-task", "sim-task", () -> nothing)
            state = create_task_instance(
                sim_def, Dict("x" => 10); workload = WORKLOAD_REMOTE
            )
            t = Numerous.executor_submit(exec, sim_def, state)
            res = fetch(t)
            @test res == 42
            @test get_status(state) == TASK_COMPLETED
            @test get_progress(state) == 1.0

            # TaskInstanceNotFoundError when polled instance disappears
            vanish_def = TaskDefinition("vanishing-task", "vanishing-task", () -> nothing)
            v_state = create_task_instance(vanish_def, Dict{String,Any}())
            vt = Numerous.executor_submit(exec, vanish_def, v_state)
            @test_throws TaskFailedException fetch(vt)
            @test v_state.error isa TaskInstanceNotFoundError

            # Task logs
            page = get_task_logs("inst-1"; last = 50, client = client)
            @test length(page.entries) == 2
            @test page.entries[1].text == "Step 1 started"
            @test page.end_cursor == "2026-11-30T12:00:02Z"
            @test page.has_next_page == false

            page_after = get_task_logs(
                "inst-1";
                last = 10,
                after = DateTime(2026, 11, 30, 12, 0, 0),
                client = client,
            )
            @test length(page_after.entries) == 2

            # Platform context: NUMEROUS_INPUT_DATA preferred over TASK_DATA_INPUT
            tls = task_local_storage()
            delete!(tls, Numerous._TLS_INPUTS_KEY)
            delete!(tls, Numerous._TLS_CONTROLLER_KEY)
            withenv(
                "NUMEROUS_API_URL" => mock.gql_url,
                "NUMEROUS_ORGANIZATION_ID" => "org-1",
                "NUMEROUS_API_ACCESS_TOKEN" => "test-token",
                "NUMEROUS_TASK_INSTANCE_ID" => "inst-1",
                "NUMEROUS_INPUT_DATA" => """{"param": "primary"}""",
                "TASK_DATA_INPUT" => serialize_task_inputs(Dict("param" => "legacy")),
            ) do
                @test get_task_inputs() == Dict("param" => "primary")
                p_ctrl = get_task_controller(; client = client)
                @test p_ctrl isa PlatformTaskController
            end
            delete!(tls, Numerous._TLS_INPUTS_KEY)
            delete!(tls, Numerous._TLS_CONTROLLER_KEY)

            # Legacy TASK_DATA_INPUT fallback when NUMEROUS_INPUT_DATA is absent
            withenv(
                "NUMEROUS_INPUT_DATA" => nothing,
                "TASK_DATA_INPUT" => serialize_task_inputs(Dict("param" => "legacy")),
            ) do
                @test get_task_inputs() == Dict("param" => "legacy")
            end
            delete!(tls, Numerous._TLS_INPUTS_KEY)

            # Full platform runtime initialization via ENV
            reset_task_runtime!()
            withenv(
                "NUMEROUS_EXECUTOR" => "NUMEROUS_PLATFORM_EXECUTOR",
                "NUMEROUS_API_URL" => mock.gql_url,
                "NUMEROUS_ORGANIZATION_ID" => "org-1",
                "NUMEROUS_API_ACCESS_TOKEN" => "test-token",
                "NUMEROUS_DEPLOYMENT_ID" => "deploy-1",
            ) do
                @test length(list_task_definitions()) == 2
            end

            # Standalone run_task_entrypoint works locally (local_fallback=true)
            delete!(tls, Numerous._TLS_INPUTS_KEY)
            delete!(tls, Numerous._TLS_CONTROLLER_KEY)
            withenv(
                "NUMEROUS_TASK_INSTANCE_ID" => nothing,
                "NUMEROUS_INPUT_DATA" => """{"steps": 4}""",
            ) do
                res = run_task_entrypoint() do inputs, ctrl
                    @test ctrl isa LocalTaskController
                    set_progress!(ctrl, 0.5; message = "Half")
                    return Dict("result" => inputs["steps"] * 10)
                end
                @test res == Dict("result" => 40)
                cached_ctrl = get_task_controller(; local_fallback = true)
                @test get_output(cached_ctrl.state) == Dict("result" => 40)
                @test get_progress(cached_ctrl.state) == 0.5
            end
            delete!(tls, Numerous._TLS_INPUTS_KEY)
            delete!(tls, Numerous._TLS_CONTROLLER_KEY)
        finally
            reset_task_runtime!()
            stop_mock_server!(mock)
        end
    end
end
