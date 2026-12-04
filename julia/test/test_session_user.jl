using HTTP

@testset "Session & User" begin
    mktempdir() do tmp
        client = FileSystemClient(tmp)

        @testset "User & user_collection" begin
            u = user_from_info(
                Dict(
                    "user_id" => "u-42",
                    "user_full_name" => "Ada Lovelace",
                    "user_email" => "ada@example.com",
                );
                client = client,
            )
            @test u.id == "u-42"
            @test u.name == "Ada Lovelace"
            @test u.email == "ada@example.com"

            ucol = user_collection(u)
            @test ucol.key == "u-42"
            @test ucol.id == "users/u-42"

            u_no_email = user_from_info(
                Dict("user_id" => "u-2", "user_full_name" => "No Email"); client = client
            )
            @test u_no_email.email === nothing
        end

        @testset "Cookie encoding, parsing & Session" begin
            cookies = Dict{String,String}()
            u = User("u-1", "Grace Hopper"; email = "grace@example.com")
            set_user_info_cookie!(cookies, u)
            @test haskey(cookies, USER_INFO_COOKIE_NAME)

            s = Session(
                cookies;
                headers = ["X-Numerous-UI-Session-Id" => " ui-sess-9 "],
                client = client,
            )
            @test session_ui_session_id(s) == "ui-sess-9"
            @test session_cookies(s) == cookies
            su = session_user(s)
            @test su.id == "u-1"
            @test su.name == "Grace Hopper"
            @test su.email == "grace@example.com"
            # Cached on second access
            @test session_user(s) === su

            # Missing or malformed cookie throws SessionError
            @test_throws SessionError session_user(Session(Dict{String,String}()))
            @test_throws SessionError session_user(
                Session(Dict(USER_INFO_COOKIE_NAME => "!!!not-base64!!!"))
            )
            @test_throws SessionError session_user(
                Session(Dict(USER_INFO_COOKIE_NAME => dict_to_base64(Dict("foo" => "bar"))))
            )
        end

        @testset "parse_cookie_header, session_from_headers & session_from_request" begin
            parsed = parse_cookie_header("a=1; numerous_user_info=abc==; empty; b=2")
            @test parsed["a"] == "1"
            @test parsed["numerous_user_info"] == "abc=="
            @test parsed["b"] == "2"

            encoded = encode_user_info("u-99", "Alan Turing"; email = "alan@example.com")
            req = HTTP.Request(
                "GET",
                "/",
                [
                    "Cookie" => "other=1; $(USER_INFO_COOKIE_NAME)=$(encoded)",
                    "X-Numerous-UI-Session-Id" => "live-tab-1",
                ],
            )
            s = session_from_request(req; client = client)
            @test session_user(s).id == "u-99"
            @test session_ui_session_id(s) == "live-tab-1"

            # Local mode fallback populates LOCAL_USER when cookie is absent
            withenv("NUMEROUS_API_URL" => nothing) do
                local_req = HTTP.Request("GET", "/", Pair{String,String}[])
                ls = session_from_request(local_req; client = client)
                @test session_user(ls).id == LOCAL_USER.id
                @test session_ui_session_id(ls) === nothing
            end
        end
    end
end
