module Numerous

using Base64: base64decode, base64encode
using Dates: Dates, DateTime, @dateformat_str
using HTTP: HTTP
using JSON3: JSON3
using UUIDs: uuid4

include("errors.jl")
include("utils.jl")
include("types.jl")
include("queries.jl")
include("client/abstract.jl")
include("client/graphql_client.jl")
include("client/fs_client.jl")
include("collections/references.jl")
include("collections/bulk.jl")
include("organization.jl")
include("deployment.jl")
include("session.jl")
include("mcp.jl")
include("agent.jl")
include("tasks/serialization.jl")
include("tasks/controller.jl")
include("tasks/store.jl")
include("tasks/context.jl")
include("tasks/executor.jl")
include("tasks/api.jl")

# Errors
export NumerousError,
    OrganizationIDMissingError,
    APIAccessTokenMissingError,
    DeploymentIDMissingError,
    ParentCollectionNotFoundError,
    CollectionNotEmptyError,
    OrganizationMismatchError,
    DocumentDoesNotExistError,
    OrganizationNotFoundError,
    TaskInstanceNotFoundError,
    GraphQLError,
    NumerousFileError,
    SessionError,
    CallerIdentityError

# Utils & Clients
export is_local_mode,
    dict_to_base64,
    base64_to_dict,
    percent_encode,
    percent_decode,
    AbstractNumerousClient,
    GraphQLClient,
    FileSystemClient,
    graphql_client_from_env,
    get_client,
    reset_client!

# Types
export Tag,
    CollectionIdentifier,
    CollectionDocumentIdentifier,
    CollectionFileIdentifier,
    OrganizationData,
    TaskStatus,
    TASK_PENDING,
    TASK_RUNNING,
    TASK_COMPLETED,
    TASK_FAILED,
    TASK_CANCELLED,
    task_status_name,
    parse_task_status,
    TaskWorkload,
    WORKLOAD_LOCAL,
    WORKLOAD_REMOTE,
    TaskLogEntry,
    TaskLogsPage

# Collections & Bulk
export CollectionReference,
    DocumentReference,
    FileReference,
    collection,
    collections,
    document,
    documents,
    file,
    files,
    exists,
    tags,
    tag!,
    tag_delete!,
    set_doc!,
    get_doc,
    read_text,
    read_bytes,
    read_range,
    presigned_url,
    save!,
    save_file!,
    is_valid_collection_key,
    bulk_download,
    bulk_upload

# Organization & Deployment
export Organization, organization_slug, organization_from_env, get_deployment_id_from_env

# Session & User
export User,
    LOCAL_USER,
    user_collection,
    user_from_info,
    encode_user_info,
    set_user_info_cookie!,
    parse_cookie_header,
    Session,
    session_user,
    session_cookies,
    session_ui_session_id,
    session_from_headers,
    session_from_request

# MCP & Live UI Sessions
export HEADER_AUTH_TYPE,
    HEADER_USER_ID,
    HEADER_USER_EMAIL,
    HEADER_USER_NAME,
    HEADER_ORGANIZATION_ID,
    HEADER_ORGANIZATION_SLUG,
    HEADER_ORGANIZATION_NAME,
    HEADER_API_KEY_ID,
    HEADER_API_KEY_NAME,
    HEADER_UI_SESSION_ID,
    USER_INFO_COOKIE_NAME,
    CallerIdentity,
    is_user,
    is_api_key,
    caller_organization,
    caller_from_headers,
    caller_from_request,
    UISessionStore,
    ui_sessions,
    ui_session_set!,
    ui_session_update!,
    ui_session_get,
    ui_session_delete!,
    ui_session_clear!

# Agent UI Bridge
export encode_agent_context_json, agent_context_script

# Tasks
export AbstractTaskController,
    LocalTaskController,
    PlatformTaskController,
    TaskDefinition,
    TaskInstanceState,
    is_done,
    get_progress,
    get_status,
    get_output,
    stop!,
    should_stop,
    request_stop!,
    set_progress!,
    set_status!,
    set_output!,
    AbstractTaskStore,
    InMemoryTaskStore,
    PlatformTaskStore,
    AbstractTaskExecutor,
    LocalTaskExecutor,
    PlatformExecutor,
    serialize_task_inputs,
    deserialize_task_inputs,
    serialize_task_output,
    deserialize_task_output,
    serialize_task_progress,
    get_task_controller,
    get_task_inputs,
    create_task_definition,
    create_task_instance,
    register_task,
    get_task_definition,
    list_task_definitions,
    get_task_instance,
    list_task_instances,
    run_task,
    wait_for_completion,
    stop_task_instance!,
    get_task_logs,
    run_task_entrypoint,
    reset_task_runtime!,
    @numerous_task

end # module Numerous
