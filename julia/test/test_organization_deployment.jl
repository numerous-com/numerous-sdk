@testset "Organization & Deployment" begin
    mock = start_mock_server()
    try
        client = GraphQLClient(mock.gql_url, "org-1", "test-token")

        @testset "Organization slug 5-minute TTL cache" begin
            now_ref = Ref(1000.0)
            org = Organization("org-1", client; clock = () -> now_ref[])

            req_before = length(mock.requests)
            @test organization_slug(org) == "acme-slug"
            @test length(mock.requests) == req_before + 1

            # Cached within 300s
            now_ref[] = 1200.0
            @test organization_slug(org) == "acme-slug"
            @test length(mock.requests) == req_before + 1

            # Refreshed after > 300s
            now_ref[] = 1301.0
            @test organization_slug(org) == "acme-slug"
            @test length(mock.requests) == req_before + 2

            missing_org = Organization("org-missing", client)
            @test_throws OrganizationNotFoundError organization_slug(missing_org)
        end

        @testset "organization_from_env & get_deployment_id_from_env" begin
            withenv("NUMEROUS_ORGANIZATION_ID" => nothing) do
                @test_throws OrganizationIDMissingError organization_from_env(;
                    client = client
                )
            end
            withenv("NUMEROUS_ORGANIZATION_ID" => "org-1") do
                org = organization_from_env(; client = client)
                @test org.id == "org-1"
                @test organization_slug(org) == "acme-slug"
            end

            withenv("NUMEROUS_DEPLOYMENT_ID" => nothing) do
                @test_throws DeploymentIDMissingError get_deployment_id_from_env()
            end
            withenv("NUMEROUS_DEPLOYMENT_ID" => "deploy-123") do
                @test get_deployment_id_from_env() == "deploy-123"
            end
        end
    finally
        stop_mock_server!(mock)
    end
end
