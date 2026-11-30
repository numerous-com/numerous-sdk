using JSON3

const _CONFORMANCE_DIR = normpath(joinpath(@__DIR__, "..", "..", "conformance"))

function _load_vector(relpath_parts...)
    path = joinpath(_CONFORMANCE_DIR, relpath_parts...)
    return Numerous._to_plain_value(JSON3.read(read(path, String)))
end

@testset "Shared Polyglot Conformance Contract" begin
    @test isdir(_CONFORMANCE_DIR)

    @testset "contract.json constants match Numerous.jl" begin
        contract = _load_vector("contract.json")
        @test Numerous.DEFAULT_NUMEROUS_API_URL == contract["default_api_url"]
        @test Numerous.COLLECTED_OBJECTS_NUMBER == contract["page_size"]
        @test Numerous.DEFAULT_IGNORE_FILE == contract["default_ignore_file"]
        @test Numerous.DEFAULT_DOCUMENT_SUFFIX == contract["default_document_suffix"]
        @test USER_INFO_COOKIE_NAME == contract["user_info_cookie_name"]

        hdrs = contract["headers"]
        @test HEADER_AUTH_TYPE == hdrs["auth_type"]
        @test HEADER_USER_ID == hdrs["user_id"]
        @test HEADER_USER_EMAIL == hdrs["user_email"]
        @test HEADER_USER_NAME == hdrs["user_name"]
        @test HEADER_ORGANIZATION_ID == hdrs["organization_id"]
        @test HEADER_ORGANIZATION_SLUG == hdrs["organization_slug"]
        @test HEADER_ORGANIZATION_NAME == hdrs["organization_name"]
        @test HEADER_API_KEY_ID == hdrs["api_key_id"]
        @test HEADER_API_KEY_NAME == hdrs["api_key_name"]
        @test HEADER_UI_SESSION_ID == hdrs["ui_session_id"]

        lu = contract["local_user"]
        @test LOCAL_USER.id == lu["id"]
        @test LOCAL_USER.name == lu["name"]
        @test LOCAL_USER.email === lu["email"]
    end

    @testset "vectors/base64_json.json" begin
        vec = _load_vector("vectors", "base64_json.json")
        for c in vec["valid"]
            encoded = dict_to_base64(c["data"])
            @test base64_to_dict(encoded) == c["data"]
        end
        for c in vec["invalid_base64_payloads"]
            @test_throws ArgumentError base64_to_dict(c["base64"])
        end
    end

    @testset "vectors/collection_keys.json" begin
        vec = _load_vector("vectors", "collection_keys.json")
        for c in vec["cases"]
            @test is_valid_collection_key(c["key"]) == c["valid"]
        end
    end

    @testset "vectors/bulk_ignore.json" begin
        vec = _load_vector("vectors", "bulk_ignore.json")
        mktempdir() do tmp
            ignore_path = joinpath(tmp, ".numerous-ignore")
            write(ignore_path, join(String[string(l) for l in vec["ignore_lines"]], "\n"))
            rules = Numerous.load_ignore_patterns(ignore_path)
            for c in vec["cases"]
                target = joinpath(tmp, c["path"])
                if c["is_dir"]
                    mkpath(target)
                else
                    mkpath(dirname(target))
                    write(target, "x")
                end
                @test Numerous.should_ignore_path(target, rules, tmp) == c["ignored"]
            end
        end
    end

    @testset "vectors/tasks_serialization.json" begin
        vec = _load_vector("vectors", "tasks_serialization.json")
        for c in vec["base64_roundtrip"]
            @test deserialize_task_inputs(serialize_task_inputs(c["data"])) == c["data"]
            @test deserialize_task_output(serialize_task_output(c["data"])) == c["data"]
        end
        for c in vec["raw_utf8_json_inputs"]
            @test deserialize_task_inputs(c["raw"]) == c["expected"]
        end
        for c in vec["deserialize_fallbacks"]
            @test deserialize_task_inputs(c["raw"]) == c["expected"]
        end
        for c in vec["progress_valid"]
            res = serialize_task_progress(c["fraction"]; message = c["message"])
            @test res["value"] ≈ c["expected_percent"]
            if c["message"] !== nothing
                @test res["message"] == c["message"]
            end
        end
        for bad in vec["progress_invalid"]
            @test_throws ArgumentError serialize_task_progress(bad)
        end
        for c in vec["status_mapping"]
            ec = c["exit_code"] === nothing ? nothing : Int(c["exit_code"])
            mapped = Numerous._map_backend_status(c["backend_status"], ec)
            @test task_status_name(mapped) == c["expected"]
        end
    end

    @testset "vectors/headers_and_cookies.json" begin
        vec = _load_vector("vectors", "headers_and_cookies.json")
        for c in vec["user_info_cookie_cases"]
            encoded = encode_user_info(
                c["user_id"], c["user_full_name"]; email = c["user_email"]
            )
            s = Session(Dict(USER_INFO_COOKIE_NAME => encoded))
            u = session_user(s)
            @test u.id == c["user_id"]
            @test u.name == c["user_full_name"]
            @test u.email == c["user_email"]
        end

        for c in vec["caller_cases"]
            api_url_env = c["local_mode"] ? nothing : "https://api.numerous.com/query"
            withenv(
                "NUMEROUS_API_URL" => api_url_env, "NUMEROUS_ORGANIZATION_ID" => nothing
            ) do
                if c["expect_error"]
                    @test_throws CallerIdentityError caller_from_headers(
                        c["headers"]; cookies = c["cookies"]
                    )
                else
                    caller = caller_from_headers(c["headers"]; cookies = c["cookies"])
                    exp = c["expected"]
                    @test caller.auth_type == exp["auth_type"]
                    @test (caller.user === nothing ? nothing : caller.user.id) ==
                        exp["user_id"]
                    @test (caller.user === nothing ? nothing : caller.user.name) ==
                        exp["user_name"]
                    @test (caller.user === nothing ? nothing : caller.user.email) ==
                        exp["user_email"]
                    @test caller.organization_id == exp["organization_id"]
                    @test caller.organization_slug == exp["organization_slug"]
                    @test caller.organization_name == exp["organization_name"]
                    @test caller.api_key_id == exp["api_key_id"]
                    @test caller.api_key_name == exp["api_key_name"]
                    @test caller.ui_session_id == exp["ui_session_id"]
                end
            end
        end
    end

    @testset "vectors/agent_bridge.json" begin
        vec = _load_vector("vectors", "agent_bridge.json")
        for c in vec["escape_cases"]
            encoded = encode_agent_context_json(c["context"])
            for forbidden in c["must_not_contain"]
                @test !occursin(forbidden, encoded)
            end
            for required in c["must_contain"]
                @test occursin(required, encoded)
            end
        end
        for c in vec["script_cases"]
            script = agent_context_script(c["context"]; actions = c["actions"])
            for required in c["must_contain"]
                @test occursin(required, script)
            end
        end
    end

    server_url = get(ENV, "NUMEROUS_CONFORMANCE_SERVER_URL", "")
    if !isempty(server_url)
        @testset "Live Go conformance/mock-server wire tests" begin
            client = GraphQLClient(
                server_url * "/query", "org-1", "conformance-token"; retry_base_delay = 0.01
            )

            root = collection("root"; client = client)
            @test root.id == "col-root"
            @test tags(root) == Dict("env" => "conformance")
            @test [c.key for c in collections(root)] == ["alpha", "beta"]

            docs = collect(documents(root; include_data = true, include_tags = true))
            @test [d.key for d in docs] == ["d1", "d2"]
            @test get_doc(docs[1]) == Dict("n" => 1)
            @test tags(docs[1]) == Dict("tier" => "gold")

            f = file(root, "file-1")
            @test read_text(f) == "hello conformance 0123456789"
            @test String(read_range(f, 0, 4)) == "hello"

            f_flaky = file(root, "file-flaky-503")
            save!(f_flaky, "retried-via-go-server")
            @test read_text(f_flaky) == "retried-via-go-server"

            f_dl = file(root, "file-flaky-dl")
            @test read_text(f_dl) == "recovered-download-body"

            org = Organization("org-1", client)
            @test organization_slug(org) == "conformance-org"

            store = PlatformTaskStore(client, "conformance-org", "deploy-1")
            @test [d.id for d in Numerous.store_list_task_definitions(store)] == ["sim-task"]
            exec = PlatformExecutor(
                client, "conformance-org", "deploy-1", store; poll_interval = 0.01
            )
            sim_def = TaskDefinition("sim-task", "sim-task", () -> nothing)
            state = create_task_instance(sim_def, Dict("steps" => 10))
            @test fetch(Numerous.executor_submit(exec, sim_def, state)) == 42
            @test get_status(state) == TASK_COMPLETED

            logs = get_task_logs("inst-1"; last = 10, client = client)
            @test [e.text for e in logs.entries] == ["conformance log 1", "conformance log 2"]
        end
    end
end
