@testset "Bulk Upload & Download" begin
    @testset "Key validation" begin
        @test is_valid_collection_key("valid-key_1.0")
        @test !is_valid_collection_key("")
        @test !is_valid_collection_key("   ")
        @test !is_valid_collection_key(" leading")
        @test !is_valid_collection_key("trailing ")
        @test !is_valid_collection_key(".")
        @test !is_valid_collection_key("..")
        @test !is_valid_collection_key("has space")
        @test !is_valid_collection_key("has/slash")
        @test !is_valid_collection_key("bad*char")
        @test !is_valid_collection_key("ctrl\nchar")
    end

    @testset "Round-trip upload & download with .numerous-ignore" begin
        mktempdir() do tmp
            fs_dir = joinpath(tmp, "store")
            src_base = joinpath(tmp, "src")
            dst_base = joinpath(tmp, "dst")
            col_dir = joinpath(src_base, "myproj")
            mkpath(joinpath(col_dir, "nested"))
            mkpath(joinpath(col_dir, "ignored_dir"))

            write(
                joinpath(col_dir, ".numerous-ignore"),
                """
                # Comment line
                *.log
                ignored_dir/
                !keep.log
                """,
            )
            write(joinpath(col_dir, "data.txt"), "hello bulk")
            write(joinpath(col_dir, "debug.log"), "should ignore")
            write(joinpath(col_dir, "keep.log"), "negated keep")
            write(joinpath(col_dir, "config.collection-doc.json"), """{"version": 2}""")
            write(joinpath(col_dir, "bad.collection-doc.json"), "{invalid json")
            write(joinpath(col_dir, "bad key.txt"), "invalid key name")
            write(joinpath(col_dir, "ignored_dir", "secret.txt"), "skip me")
            write(joinpath(col_dir, "nested", "inner.bin"), UInt8[0x01, 0x02, 0x03])
            write(
                joinpath(col_dir, "nested", "meta.collection-doc.json"),
                """{"nested": true}""",
            )

            client = FileSystemClient(fs_dir)
            root = collection("myproj"; client = client)

            @test_throws SystemError bulk_upload(
                collection("nonexistent"; client = client); local_base_path = src_base
            )

            bulk_upload(root; local_base_path = src_base)

            # Verify uploaded contents
            uploaded_files = Dict(f.key => read_text(f) for f in files(root))
            @test uploaded_files["data.txt"] == "hello bulk"
            @test uploaded_files["keep.log"] == "negated keep"
            @test !haskey(uploaded_files, "debug.log")
            @test !haskey(uploaded_files, ".numerous-ignore")
            @test !haskey(uploaded_files, "bad key.txt")

            @test get_doc(document(root, "config")) == Dict("version" => 2)
            @test !exists(document(root, "bad"))

            sub_names = [c.key for c in collections(root)]
            @test sub_names == ["nested"]

            # Bulk download into dst_base
            bulk_download(root; local_base_path = dst_base)
            dl_root = joinpath(dst_base, "myproj")
            @test read(joinpath(dl_root, "data.txt"), String) == "hello bulk"
            @test read(joinpath(dl_root, "keep.log"), String) == "negated keep"
            @test isfile(joinpath(dl_root, "config.collection-doc.json"))
            @test read(joinpath(dl_root, "nested", "inner.bin")) == UInt8[0x01, 0x02, 0x03]
            @test isfile(joinpath(dl_root, "nested", "meta.collection-doc.json"))
        end
    end
end
