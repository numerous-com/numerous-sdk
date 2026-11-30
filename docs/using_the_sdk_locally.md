# Using the SDK locally

When you deploy your app to the Numerous Platform, the SDK will automatically
connect to the server so that collections, documents, and files are stored
remotely.

When run locally, the SDK uses "local mode", but you can also connect the SDK
to the platform. This can be useful if you want to create scripts that update
or generate data for your app.

## Using local mode

By default, when you use the SDK locally on your local machine, it will be in
"local mode". It will store collections, documents, and files on the file system.
This is primarily intended for testing.

By default, the folder `collections` is used to store the data, but if you set
the environment variable `NUMEROUS_COLLECTIONS_BASE_PATH`, the value will be
used as the folder for storing the data.

!!! tip "Sharing local collections between Python and Julia"
    Both the Python SDK (`numerous`) and Julia SDK (`Numerous.jl`) use the same
    on-disk `FileSystemClient` layout under `NUMEROUS_COLLECTIONS_BASE_PATH`
    (default `collections`). A Python web app and a Julia simulation task running
    locally can read and write the exact same documents, files, and tags without
    needing Docker or a remote platform connection.

## Connecting the SDK to the platform locally

To connect the SDK to the platform locally, it needs to be configured
with an access token and an organization ID. You can generate these values
using the CLI.

### Generating an access token

First, create an access token. Here, we create an access token named `sdk-local`.

```{ .optional-language-as-class .no-copy }
$ numerous token create -n sdk-local
✓ Created personal access token "sdk-local": num_bS6KjPnMA52R3O73xHhWoekbUUXwMI1fVrp40LNe
Make sure to copy your access token now. You won't be able to see it again!
```

### Finding the organization ID

Now, we find the organization ID by listing all organizations we are member of
using the CLI.

```{ .optional-language-as-class .no-copy }
$ numerous organization list
Name: John Doe's Organization
Slug: john-doe-abcd1234
Role: ADMIN
ID:   f656cb0bba274a3193b121d0c3415d1b
```

### Creating a `.env` file to store credentials

We create a `.env` file that contains the values we just found.

Of course, you need to substitute these example values with your actual access
token and organization ID.

```
NUMEROUS_API_ACCESS_TOKEN=num_bS6KjPnMA52R3O73xHhWoekbUUXwMI1fVrp40LNe
NUMEROUS_ORGANIZATION_ID=f656cb0bba274a3193b121d0c3415d1b
```

!!! warning
Remember to make sure that the `.env` file with your credentials is not
checked into your version control.

    `numerous init` will have added a `.gitignore` rule that ignores `.env`
    already, and it is also added to the `exclude` section of your app manifest
    `numerous.toml` by default.

### Loading the credentials in your app or script

=== "Python"

    First, install `python-dotenv`. Do this with `pip` in the terminal or with the integrated tooling of your IDE.

    Next, load the `.env` file locally (wrapped in a `try-except` block so it still works when deployed remotely):

    ```python
    from numerous.collections import collection

    try:
        import dotenv
        dotenv.load_dotenv()
    except ModuleNotFoundError:
        pass

    col_ref = collection("my-collection")

    # Use the collection reference ...
    ```

=== "Julia"

    Export the `.env` variables in your shell (for example `set -a; source .env; set +a`), then call `Numerous` APIs directly. `Numerous.jl` automatically uses the GraphQL client whenever `NUMEROUS_ORGANIZATION_ID` and `NUMEROUS_API_ACCESS_TOKEN` are set, and falls back to local mode otherwise:

    ```julia
    using Numerous

    col = collection("my-collection")
    set_doc!(document(col, "status"), Dict("ready" => true))
    ```

## Running tasks locally

### Python

By default, tasks defined with the `@task` decorator run in-process using a
local thread executor. This is the behavior when the `NUMEROUS_EXECUTOR`
environment variable is not set.

To route task execution through the Numerous Platform instead, set:

```
NUMEROUS_EXECUTOR=NUMEROUS_PLATFORM_EXECUTOR
```

When `NUMEROUS_EXECUTOR` is not set (or set to any value other than
`NUMEROUS_PLATFORM_EXECUTOR`), tasks run locally inside the current Python
process, which is useful for development and testing without a platform
connection.

### Julia

For standalone Julia task scripts (such as a simulation running in its own
Docker image on Numerous), wrap your script in `run_task_entrypoint` (or pass
`local_fallback = true` to `get_task_controller`). When
`NUMEROUS_TASK_INSTANCE_ID` is not set, `Numerous.jl` uses a `LocalTaskController`
so you can run and test your script directly from the terminal:

```bash
NUMEROUS_INPUT_DATA='{"run_id":"local-1","steps":100}' \
  julia --project=tasks/julia_sim tasks/julia_sim/simulate.jl
```

See the [Python App + Julia Simulation Task tutorial](tutorials/python_app_julia_task.md)
for a full local-to-production workflow.
