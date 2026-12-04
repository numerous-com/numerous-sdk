@testset "Agent UI Bridge" begin
    @testset "XSS-safe JSON escaping" begin
        payload = Dict(
            "html" => "</script><script>alert(1)</script>",
            "comment" => "<!-- sneaky -->",
            "sep" => "a\u2028b\u2029c",
        )
        encoded = encode_agent_context_json(payload)
        @test !occursin("</script>", encoded)
        @test occursin("<\\/script>", encoded)
        @test !occursin("<!--", encoded)
        @test occursin("<\\!--", encoded)
        @test !occursin("\u2028", encoded)
        @test !occursin("\u2029", encoded)
        @test occursin("\\u2028", encoded)
        @test occursin("\\u2029", encoded)
    end

    @testset "agent_context_script output" begin
        script = agent_context_script(
            Dict("run" => "r-1");
            actions = Dict("refresh" => "function () { return true; }"),
        )
        @test startswith(script, "<script>\n(function () {")
        @test endswith(script, "})();\n</script>")
        @test occursin(
            "window.__numerousAgentContext = function () { return ctx; };", script
        )
        @test occursin("window.__numerousAgent.setContext", script)
        @test occursin("window.__numerousAgent.registerAction(\"refresh\"", script)

        # Actions-only script omits context block
        actions_only = agent_context_script(
            nothing; actions = Dict("a</script>" => "function () { return '</script>'; }")
        )
        @test !occursin("var ctx =", actions_only)
        @test !occursin("</script>'", actions_only)
        @test occursin("<\\/script>", actions_only)
    end
end
