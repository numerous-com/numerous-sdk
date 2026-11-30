using Aqua

@testset "Aqua.jl quality checks" begin
    Aqua.test_all(Numerous; deps_compat = (ignore = [:Base64, :Dates, :UUIDs],))
end
