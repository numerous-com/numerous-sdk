"""
Deployment environment helpers.
"""

"""
    get_deployment_id_from_env() -> String

Read `NUMEROUS_DEPLOYMENT_ID` from the process environment or throw
`DeploymentIDMissingError`.
"""
function get_deployment_id_from_env()::String
    deploy_id = get(ENV, "NUMEROUS_DEPLOYMENT_ID", nothing)
    if deploy_id === nothing || isempty(deploy_id)
        throw(DeploymentIDMissingError())
    end
    return String(deploy_id)
end
