using Dates
using Base64: base64encode

@testset "Utils & Errors" begin
    @testset "Base64 JSON round-trip" begin
        original = Dict(
            "a" => 1, "b" => "hello", "nested" => Dict("ok" => true), "arr" => [1, 2]
        )
        encoded = dict_to_base64(original)
        decoded = base64_to_dict(encoded)
        @test decoded["a"] == 1
        @test decoded["b"] == "hello"
        @test decoded["nested"]["ok"] == true
        @test decoded["arr"] == [1, 2]

        not_dict_b64 = base64encode("[1, 2, 3]")
        @test_throws ArgumentError base64_to_dict(not_dict_b64)
    end

    @testset "Percent encoding matches Python quote(safe='._-')" begin
        @test percent_encode("simple_key-1.0") == "simple_key-1.0"
        @test percent_encode("runs/1/status") == "runs%2F1%2Fstatus"
        @test percent_encode("runs__1__status") == "runs__1__status"
        @test percent_encode("runs/1/status") != percent_encode("runs__1__status")
        @test percent_decode(percent_encode("runs/1/status")) == "runs/1/status"
        @test percent_decode(percent_encode("a b%c/d")) == "a b%c/d"
        @test percent_decode("literal%ZZkept") == "literal%ZZkept"
    end

    @testset "Local mode detection" begin
        withenv("NUMEROUS_API_URL" => nothing) do
            @test is_local_mode() == true
        end
        withenv("NUMEROUS_API_URL" => "https://api.numerous.com/query") do
            @test is_local_mode() == false
        end
    end

    @testset "ISO datetime parser" begin
        dt1 = Numerous._parse_iso_datetime("2026-11-30T12:34:56Z")
        @test dt1 == DateTime(2026, 11, 30, 12, 34, 56)
        dt2 = Numerous._parse_iso_datetime("2026-11-30T12:34:56.789123+00:00")
        @test dt2 == DateTime(2026, 11, 30, 12, 34, 56, 789)
        dt3 = Numerous._parse_iso_datetime("not-a-date")
        @test dt3 isa DateTime
    end

    @testset "Error showerror messages" begin
        for err in [
            OrganizationIDMissingError(),
            APIAccessTokenMissingError(),
            DeploymentIDMissingError(),
            ParentCollectionNotFoundError("c1"),
            CollectionNotEmptyError("c1"),
            OrganizationMismatchError("p1", "o1", "o2"),
            DocumentDoesNotExistError("c1", "d1"),
            OrganizationNotFoundError("o1"),
            TaskInstanceNotFoundError("i1"),
            GraphQLError("bad"),
            NumerousFileError("missing"),
            SessionError("invalid"),
            CallerIdentityError("missing"),
        ]
            msg = sprint(showerror, err)
            @test !isempty(msg)
        end
    end
end
