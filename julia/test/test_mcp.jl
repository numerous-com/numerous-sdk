using HTTP

@testset "MCP CallerIdentity & UISessionStore" begin
    @testset "User-authenticated headers (case-insensitive & trimmed)" begin
        headers = Dict(
            "X-Numerous-Auth-Type" => " user ",
            "X-Numerous-User-Id" => "u-123",
            "X-Numerous-User-Name" => "Ada Lovelace",
            "X-Numerous-User-Email" => "ada@example.com",
            "X-Numerous-Organization-Id" => "org-1",
            "X-Numerous-Organization-Slug" => "acme",
            "X-Numerous-Organization-Name" => "Acme Inc",
            "X-Numerous-UI-Session-Id" => "tab-7",
        )
        caller = caller_from_headers(headers)
        @test is_user(caller)
        @test !is_api_key(caller)
        @test caller.user !== nothing
        @test caller.user.id == "u-123"
        @test caller.user.name == "Ada Lovelace"
        @test caller.user.email == "ada@example.com"
        @test caller.organization_id == "org-1"
        @test caller.organization_slug == "acme"
        @test caller.organization_name == "Acme Inc"
        @test caller.ui_session_id == "tab-7"

        # Missing user id when auth_type == "user" raises CallerIdentityError
        @test_throws CallerIdentityError caller_from_headers(
            Dict("X-Numerous-Auth-Type" => "user")
        )
    end

    @testset "API key authenticated headers" begin
        req = HTTP.Request(
            "POST",
            "/mcp",
            [
                "X-Numerous-Auth-Type" => "api_key",
                "X-Numerous-Organization-Id" => "org-2",
                "X-Numerous-Organization-Slug" => "corp",
                "X-Numerous-API-Key-Id" => "key-9",
                "X-Numerous-API-Key-Name" => "CI Key",
                "X-Numerous-UI-Session-Id" => "ignored-for-apikey",
            ],
        )
        caller = caller_from_request(req)
        @test is_api_key(caller)
        @test !is_user(caller)
        @test caller.user === nothing
        @test caller.api_key_id == "key-9"
        @test caller.api_key_name == "CI Key"
        @test caller.ui_session_id === nothing
    end

    @testset "Cookie fallback, local fallback & strict rejection" begin
        cookie_val = encode_user_info("u-cookie", "Cookie User"; email = "c@example.com")
        caller = caller_from_headers(
            Dict("Cookie" => "$(USER_INFO_COOKIE_NAME)=$(cookie_val)");
            allow_local_fallback = false,
        )
        @test is_user(caller)
        @test caller.user.id == "u-cookie"

        withenv("NUMEROUS_API_URL" => nothing, "NUMEROUS_ORGANIZATION_ID" => "org-local") do
            local_caller = caller_from_headers(Dict{String,String}())
            @test is_user(local_caller)
            @test local_caller.user.id == LOCAL_USER.id
            @test local_caller.organization_id == "org-local"
        end

        withenv("NUMEROUS_API_URL" => "https://api.numerous.com/query") do
            @test_throws CallerIdentityError caller_from_headers(Dict{String,String}())
        end
    end

    @testset "caller_organization" begin
        mock = start_mock_server()
        try
            client = GraphQLClient(mock.gql_url, "org-1", "test-token")
            caller = CallerIdentity("api_key"; organization_id = "org-1")
            org = caller_organization(caller; client = client)
            @test org.id == "org-1"
            @test organization_slug(org) == "acme-slug"
        finally
            stop_mock_server!(mock)
        end
    end

    @testset "UISessionStore CRUD & concurrency" begin
        store = UISessionStore()
        @test ui_session_get(store, nothing) === nothing
        @test ui_session_get(store, "") === nothing
        @test ui_session_get(store, "missing") === nothing

        ui_session_set!(store, "s1", Dict("filter" => "all"))
        @test ui_session_get(store, "s1") == Dict("filter" => "all")

        updated = ui_session_update!(store, "s1"; scenario = "base", step = 2)
        @test updated == Dict("filter" => "all", "scenario" => "base", "step" => 2)
        @test ui_session_get(store, "s1")["step"] == 2

        ui_session_delete!(store, "s1")
        @test ui_session_get(store, "s1") === nothing

        tasks = [
            Threads.@spawn ui_session_set!(store, "t-$(i)", Dict("idx" => i)) for i in 1:16
        ]
        foreach(wait, tasks)
        @test ui_session_get(store, "t-8") == Dict("idx" => 8)

        ui_session_clear!(store)
        @test ui_session_get(store, "t-8") === nothing
    end
end
