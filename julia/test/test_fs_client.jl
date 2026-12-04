@testset "FileSystemClient & Collections" begin
    mktempdir() do tmp
        client = FileSystemClient(tmp)

        @testset "Nested collections, tags, and listing" begin
            root = collection("project"; client = client)
            @test root.key == "project"
            @test isempty(tags(root))

            tag!(root, "env", "dev")
            tag!(root, "env", "dev") # idempotent
            tag!(root, "team", "sim")
            @test tags(root) == Dict("env" => "dev", "team" => "sim")

            tag_delete!(root, "env")
            @test tags(root) == Dict("team" => "sim")

            sub_a = collection(root, "alpha")
            sub_b = collection(root, "beta")
            tag!(sub_a, "kind", "inputs")
            all_subs = collect(collections(root))
            @test [c.key for c in all_subs] == ["alpha", "beta"]

            filtered_subs = collect(
                collections(root; tag_key = "kind", tag_value = "inputs")
            )
            @test [c.key for c in filtered_subs] == ["alpha"]
        end

        @testset "Documents: CRUD, tags, batch reads, collision-free keys" begin
            col = collection("docs_col"; client = client)
            d1 = document(col, "runs/1/status")
            d2 = document(col, "runs__1__status")
            @test !exists(d1)
            @test get_doc(d1) === nothing
            @test tags(d1) == Dict{String,String}()
            @test_throws DocumentDoesNotExistError delete!(d1)
            @test_throws DocumentDoesNotExistError tag!(d1, "k", "v")
            @test_throws DocumentDoesNotExistError tag_delete!(d1, "k")

            set_doc!(d1, Dict("kind" => "slash"))
            set_doc!(d2, Dict("kind" => "underscore"))
            @test exists(d1)
            @test exists(d2)
            @test get_doc(d1) == Dict("kind" => "slash")
            @test get_doc(d2) == Dict("kind" => "underscore")

            tag!(d1, "stage", "final")
            @test tags(d1) == Dict("stage" => "final")

            # Batch listing with include_data & include_tags
            batched = collect(documents(col; include_data = true, include_tags = true))
            @test length(batched) == 2
            by_key = Dict(d.key => d for d in batched)
            @test get_doc(by_key["runs/1/status"]) == Dict("kind" => "slash")
            @test tags(by_key["runs/1/status"]) == Dict("stage" => "final")
            @test get_doc(by_key["runs__1__status"]) == Dict("kind" => "underscore")

            # Filter by tag
            tagged_docs = collect(documents(col; tag_key = "stage", tag_value = "final"))
            @test [d.key for d in tagged_docs] == ["runs/1/status"]

            # Update & delete tag & delete doc
            set_doc!(d1, Dict("kind" => "updated"))
            @test get_doc(d1) == Dict("kind" => "updated")
            tag_delete!(d1, "stage")
            @test tags(d1) == Dict{String,String}()
            delete!(d1)
            @test !exists(d1)
            delete!(d2)
        end

        @testset "Files: CRUD, range reads, presigned URI, open do-block, index cleanup" begin
            col = collection("files_col"; client = client)
            f1 = file(col, "sub/data.bin")
            f2 = file(col, "sub__data.bin")
            @test !exists(f1)
            @test presigned_url(f1) === nothing

            save!(f1, "0123456789abcdef")
            save!(f2, Vector{UInt8}([0x01, 0x02, 0x03]))
            @test exists(f1)
            @test read_text(f1) == "0123456789abcdef"
            @test read_bytes(f2) == UInt8[0x01, 0x02, 0x03]
            @test String(read_range(f1, 2, 5)) == "2345"
            @test String(read_range(f1, 10)) == "abcdef"
            @test_throws ArgumentError read_range(f1, -1, 5)
            @test_throws ArgumentError read_range(f1, 5, 2)

            url = presigned_url(f1)
            @test url !== nothing && startswith(url, "file://")

            content_via_open = open(f1) do io
                read(io, String)
            end
            @test content_via_open == "0123456789abcdef"

            # save_file! via IO & CollectionReference helper
            save_file!(f1, IOBuffer("streamed text"))
            @test read_text(f1) == "streamed text"
            f3 = save_file!(col, "quick.txt", "quick content")
            @test read_text(f3) == "quick content"

            tag!(f1, "fmt", "txt")
            @test tags(f1) == Dict("fmt" => "txt")
            filtered_files = collect(files(col; tag_key = "fmt", tag_value = "txt"))
            @test [f.key for f in filtered_files] == ["sub/data.bin"]
            tag_delete!(f1, "fmt")
            @test tags(f1) == Dict{String,String}()

            idx_path = joinpath(tmp, Numerous.FILE_INDEX_DIR, f1.id)
            @test isfile(idx_path)
            delete!(f1)
            @test !isfile(idx_path)
            @test !exists(f1)
            @test_throws NumerousFileError tags(f1)

            delete!(f2)
            delete!(f3)
        end

        @testset "Empty collection delete" begin
            col = collection("deletable"; client = client)
            d = document(col, "item")
            set_doc!(d, Dict("v" => 1))
            @test_throws CollectionNotEmptyError delete!(col)

            delete!(d)
            delete!(col)
            @test !isdir(joinpath(tmp, "deletable"))
            @test_throws ParentCollectionNotFoundError delete!(col)
        end

        @testset "Python FileSystemClient cross-SDK on-disk interop" begin
            # Simulate a nested collection & file written by Python's FileSystemClient
            py_col_dir = joinpath(tmp, "py_sims", "run_1")
            mkpath(py_col_dir)
            write(
                joinpath(py_col_dir, "params.doc.json"),
                """{"data": {"dt": 0.01, "steps": 50}, "tags": [{"key": "src", "value": "python"}]}""",
            )
            legacy_file_id = "py_sims__run_1_trace.csv"
            write(
                joinpath(tmp, Numerous.FILE_INDEX_DIR, legacy_file_id),
                """{"collection_id": "py_sims/run_1", "file_key": "trace.csv"}""",
            )
            write(
                joinpath(py_col_dir, "trace.csv.file.meta.json"),
                """{"file_id": "$(legacy_file_id)", "file_key": "trace.csv", "tags": [{"key": "lang", "value": "py"}]}""",
            )
            write(joinpath(py_col_dir, "trace.csv.file.data"), "t,y\n0,1.0\n")

            run_col = collection(collection("py_sims"; client = client), "run_1")
            doc = document(run_col, "params")
            @test exists(doc)
            @test get_doc(doc) == Dict("dt" => 0.01, "steps" => 50)
            @test tags(doc) == Dict("src" => "python")

            f = file(run_col, "trace.csv")
            @test exists(f)
            @test read_text(f) == "t,y\n0,1.0\n"
            @test tags(f) == Dict("lang" => "py")
        end

        @testset "get_client() environment fallback" begin
            reset_client!()
            withenv(
                "NUMEROUS_ORGANIZATION_ID" => nothing,
                "NUMEROUS_API_ACCESS_TOKEN" => nothing,
                "NUMEROUS_COLLECTIONS_BASE_PATH" => tmp,
            ) do
                c = get_client()
                @test c isa FileSystemClient
                @test c.base_path == tmp
                @test get_client() === c
            end
            reset_client!()
        end
    end
end
