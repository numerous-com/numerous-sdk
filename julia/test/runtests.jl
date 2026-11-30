using Test
using Numerous

include("mock_server.jl")

@testset "Numerous.jl" begin
    include("test_aqua.jl")
    include("test_utils.jl")
    include("test_fs_client.jl")
    include("test_graphql_client.jl")
    include("test_bulk.jl")
    include("test_organization_deployment.jl")
    include("test_session_user.jl")
    include("test_mcp.jl")
    include("test_agent_bridge.jl")
    include("test_tasks.jl")
    include("test_conformance.jl")
end
