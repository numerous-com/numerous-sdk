@testset "GraphQLClient against live mock server" begin
    mock = start_mock_server()
    try
        client = GraphQLClient(
            mock.gql_url,
            "org-1",
            "test-token";
            connect_timeout = 5.0,
            read_timeout = 10.0,
            max_retries = 3,
            retry_base_delay = 0.01,
        )

        @testset "graphql_client_from_env & get_client" begin
            reset_client!()
            withenv(
                "NUMEROUS_API_URL" => mock.gql_url,
                "NUMEROUS_ORGANIZATION_ID" => nothing,
                "NUMEROUS_API_ACCESS_TOKEN" => "test-token",
            ) do
                @test_throws OrganizationIDMissingError graphql_client_from_env()
            end
            withenv(
                "NUMEROUS_API_URL" => mock.gql_url,
                "NUMEROUS_ORGANIZATION_ID" => "org-1",
                "NUMEROUS_API_ACCESS_TOKEN" => nothing,
            ) do
                @test_throws APIAccessTokenMissingError graphql_client_from_env()
            end
            withenv(
                "NUMEROUS_API_URL" => mock.gql_url,
                "NUMEROUS_ORGANIZATION_ID" => "org-1",
                "NUMEROUS_API_ACCESS_TOKEN" => "test-token",
            ) do
                c = get_client()
                @test c isa GraphQLClient
                @test c.api_url == mock.gql_url
                @test c.organization_id == "org-1"
            end
            reset_client!()
        end

        @testset "Collections CRUD, pagination, tags, and union errors" begin
            root = collection("root"; client = client)
            @test root.id == "col-root"
            @test root.key == "root"

            child = collection(root, "child")
            @test child.id == "col-root/child"

            @test_throws ParentCollectionNotFoundError collection(root, "missing-parent")
            @test_throws OrganizationMismatchError collection(root, "wrong-org")
            @test_throws GraphQLError collection(root, "gql-error")
            @test_throws GraphQLError collection(root, "http-500")

            @test tags(root) == Dict("env" => "prod")
            tag!(root, "k", "v")
            tag_delete!(root, "k")

            missing_col = CollectionReference("col-missing", "missing", client)
            @test_throws ParentCollectionNotFoundError tags(missing_col)
            @test_throws ParentCollectionNotFoundError tag!(missing_col, "k", "v")
            @test_throws ParentCollectionNotFoundError tag_delete!(missing_col, "k")
            @test_throws ParentCollectionNotFoundError delete!(missing_col)
            @test_throws CollectionNotEmptyError delete!(
                CollectionReference("col-nonempty", "ne", client)
            )
            delete!(root)

            # Multi-page cursor pagination
            subs = collect(collections(root))
            @test [s.key for s in subs] == ["alpha", "beta"]
        end

        @testset "Documents CRUD, pagination, and batch reads avoiding N+1" begin
            root = collection("root"; client = client)
            doc = document(root, "sample")
            @test doc.id == "doc-sample"
            @test exists(doc)
            @test get_doc(doc) == Dict("hello" => "world")
            @test tags(doc) == Dict("k1" => "v1")

            set_doc!(doc, Dict("x" => 123))
            tag!(doc, "a", "b")
            tag_delete!(doc, "a")
            delete!(doc)

            missing_doc = document(root, "missing-doc")
            @test missing_doc.id === nothing
            @test !exists(missing_doc)

            @test_throws ParentCollectionNotFoundError document(
                CollectionReference("col-missing", "m", client), "x"
            )

            # Standard paginated docs
            plain_docs = collect(documents(root))
            @test [d.key for d in plain_docs] == ["d1", "d2"]

            # Batch docs avoid extra CollectionDocument queries
            req_before = length(mock.requests)
            batch_docs = collect(documents(root; include_data = true, include_tags = true))
            req_after_list = length(mock.requests)
            @test [d.key for d in batch_docs] == ["d1", "d2"]
            @test get_doc(batch_docs[1]) == Dict("k" => 1)
            @test tags(batch_docs[1]) == Dict("tier" => "gold")
            @test get_doc(batch_docs[2]) == Dict("k" => 2)
            @test tags(batch_docs[2]) == Dict("tier" => "silver")
            # No additional GraphQL queries were issued for get_doc / tags!
            @test length(mock.requests) == req_after_list
            @test req_after_list == req_before + 2
        end

        @testset "Files: presigned upload/download, Range reads, retries & errors" begin
            root = collection("root"; client = client)
            listed = collect(files(root))
            @test [f.key for f in listed] == ["report.txt"]

            f1 = file(root, "file-1")
            @test exists(f1)
            @test tags(f1) == Dict("fmt" => "csv")
            @test read_text(f1) == "hello world 0123456789"
            @test String(read_range(f1, 0, 4)) == "hello"
            @test String(read_range(f1, 12)) == "0123456789"
            @test presigned_url(f1) == "$(mock.base_url)/download/file-1"

            opened_text = open(f1) do io
                read(io, String)
            end
            @test opened_text == "hello world 0123456789"

            # Upload new content
            f_new = file(root, "file-new")
            save!(f_new, "brand new text")
            @test read_text(f_new) == "brand new text"
            save!(f_new, Vector{UInt8}([0xde, 0xad, 0xbe, 0xef]))
            @test read_bytes(f_new) == UInt8[0xde, 0xad, 0xbe, 0xef]
            tag!(f_new, "t", "v")
            tag_delete!(f_new, "t")
            delete!(f_new)

            # Retry on transient 503 during upload (succeeds on 3rd attempt)
            f_flaky = file(root, "file-flaky-503")
            save!(f_flaky, "retried payload")
            @test mock.attempt_counts["put:file-flaky-503"] == 3
            @test read_text(f_flaky) == "retried payload"

            # Retry on transient 429 during download (succeeds on 2nd attempt)
            f_flaky_dl = file(root, "file-flaky-dl")
            @test read_text(f_flaky_dl) == "recovered-download-body"
            @test mock.attempt_counts["get:file-flaky-dl"] == 2

            # No retry on 403
            f_403 = file(root, "file-forbidden-403")
            @test_throws NumerousFileError save!(f_403, "nope")
            @test mock.attempt_counts["put:file-forbidden-403"] == 1

            # Exhausts retries on persistent 503
            f_503 = file(root, "file-always-503")
            @test_throws NumerousFileError save!(f_503, "nope")
            @test mock.attempt_counts["put:file-always-503"] == 3

            # Missing file & missing URLs
            f_missing = FileReference("file-missing", "missing", client)
            @test !exists(f_missing)
            @test_throws NumerousFileError read_bytes(f_missing)

            f_no_urls = FileReference("file-no-urls", "nourls", client)
            @test !exists(f_no_urls)
            @test presigned_url(f_no_urls) === nothing
            @test_throws NumerousFileError save!(f_no_urls, "x")
            @test_throws NumerousFileError read_bytes(f_no_urls)
        end
    finally
        stop_mock_server!(mock)
    end
end
