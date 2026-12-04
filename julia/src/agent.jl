"""
Safe client-side `<script>` generator for the Numerous Agent UI bridge.
"""

"""
    encode_agent_context_json(context::AbstractDict) -> String

Serialize `context` as JSON safe for embedding directly inside a `<script>` tag
(escaping `</`, `<!--`, U+2028, and U+2029).
"""
function encode_agent_context_json(context::AbstractDict)::String
    plain = Dict{String,Any}(String(k) => v for (k, v) in pairs(context))
    raw = JSON3.write(plain)
    s = replace(raw, "</" => "<\\/")
    s = replace(s, "<!--" => "<\\!--")
    s = replace(s, "\u2028" => "\\u2028")
    s = replace(s, "\u2029" => "\\u2029")
    return s
end

"""
    agent_context_script(context=nothing; actions=nothing) -> String

Build a `<script>` tag publishing structured app context and optional named
JavaScript actions to `window.__numerousAgentContext` / `window.__numerousAgent`.
"""
function agent_context_script(
    context::Union{Nothing,AbstractDict} = nothing;
    actions::Union{Nothing,AbstractDict} = nothing,
)::String
    parts = String["(function () {"]

    if context !== nothing
        encoded = encode_agent_context_json(context)
        push!(parts, "  var ctx = $(encoded);")
        push!(parts, "  window.__numerousAgentContext = function () { return ctx; };")
        push!(
            parts,
            "  if (window.__numerousAgent && window.__numerousAgent.setContext) {" *
            " window.__numerousAgent.setContext(function () { return ctx; }); }",
        )
    end

    if actions !== nothing
        for (name, js_body) in pairs(actions)
            encoded_name = replace(JSON3.write(String(name)), "</" => "<\\/")
            safe_body = replace(String(js_body), "</" => "<\\/")
            push!(
                parts,
                "  if (window.__numerousAgent && window.__numerousAgent.registerAction) {" *
                " window.__numerousAgent.registerAction($(encoded_name), $(safe_body)); }",
            )
        end
    end

    push!(parts, "})();")
    return "<script>\n" * join(parts, "\n") * "\n</script>"
end
