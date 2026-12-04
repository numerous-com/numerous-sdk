# Numerous Software Development Kit

[![pypi badge](https://img.shields.io/pypi/v/numerous)](https://pypi.python.org/pypi/numerous)
[![Validate workflow badge](https://github.com/numerous-com/numerous-sdk/actions/workflows/validate.yml/badge.svg)](https://github.com/numerous-com/numerous-sdk/actions/workflows/validate.yml)
[![Julia SDK CI badge](https://github.com/numerous-com/numerous-sdk/actions/workflows/julia.yml/badge.svg)](https://github.com/numerous-com/numerous-sdk/actions/workflows/julia.yml)
[![Polyglot Conformance CI badge](https://github.com/numerous-com/numerous-sdk/actions/workflows/conformance.yml/badge.svg)](https://github.com/numerous-com/numerous-sdk/actions/workflows/conformance.yml)
[![Release workflow badge](https://github.com/numerous-com/numerous-sdk/actions/workflows/release.yml/badge.svg)](https://github.com/numerous-com/numerous-sdk/actions/workflows/release.yml)
![cli coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/numerous-com/numerous-sdk/badges/cli-coverage.json)
![sdk coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/numerous-com/numerous-sdk/badges/sdk-coverage.json)

Welcome to the Numerous Developer Documentation page!

This is the documentation for the Numerous SDKs and CLI. If you are looking for an overview of the
Numerous platform, please visit the
[Numerous platform documentation](https://numerous.com/docs).

📥 **Python SDK & CLI** — install into your Python environment with:

    pip install numerous

📥 **Julia SDK (`Numerous.jl`)** — install into your Julia project with:

```julia
using Pkg
Pkg.add(url="https://github.com/numerous-com/numerous-sdk", subdir="julia")
```

## Command Line Interface (CLI): A tool for managing your apps

Use the CLI to deploy and manage apps on the Numerous platform:

- `numerous init` - Create a new Numerous app
- `numerous deploy` - Deploy your app to production
- `numerous task list` / `numerous task instance ...` - Inspect and manage background tasks

## Language SDKs: Integrate Numerous features into your apps and tasks

Both the **Python SDK** and **Julia SDK (`Numerous.jl`)** provide parity across core platform features:

- Store and organize data (JSON documents, files, tags, and bulk sync) with [Collections](https://github.com/numerous-com/numerous-sdk/blob/main/docs/collections.md).
- Run heavy computations in background containers (including Julia simulations triggered from a Python web app!) with [Tasks](https://github.com/numerous-com/numerous-sdk/blob/main/docs/tasks.md).
- Access proxy-verified user [Sessions](https://github.com/numerous-com/numerous-sdk/blob/main/docs/sessions.md) and MCP caller identity (plus Agent UI bridge helpers in Julia).
- See the [Julia SDK guide](https://github.com/numerous-com/numerous-sdk/blob/main/docs/julia.md) and the [Python App + Julia Simulation Task tutorial](https://github.com/numerous-com/numerous-sdk/blob/main/docs/tutorials/python_app_julia_task.md).

# SDK Development

This section contains information about how to develop the SDK itself for
developers interested in contributing to the SDK.

Most common tasks are defined in the `Makefile`. Use `make help` to get an
overview.

To setup pre-commit hooks, use [pre-commit](https://pre-commit.com/)
to setup hooks for linters and tests. This requires pre-commit to be installed and it is included in the Python SDK development dependencies.

To install pre-commit and pre-push hooks:

    pre-commit install

And you can run them on demand:

    pre-commit run --all

## Development of Python SDK 🐍

Create a virtual environment and activate it:

    python -m venv ./venv
    ./venv/bin/activate

Install the package in editable mode (including development dependencies):

    pip install -e ./python[dev]

Run the tests:

    make sdk-test

And the linters:

    make sdk-lint

## Development of Go CLI 🐹

To build, run `make cli-build`. The executable is stored as `build/numerous`.

While developing, you can run the CLI like below:

    # Run the CLI
    go run .

    # e.g.
    go run . init
    go run . dev

You can lint with:

    make cli-lint

And you can run tests with:

    make cli-test

## Development of Julia SDK

The Julia SDK lives under `julia/` (`Numerous.jl`). Requires Julia 1.10+.

Run the test suite with coverage:

```bash
cd julia
julia --project=. -e 'using Pkg; Pkg.test(; coverage=true)'
```

Check formatting with `JuliaFormatter`:

```bash
julia -e 'using Pkg; Pkg.activate(; temp=true); Pkg.add("JuliaFormatter"); using JuliaFormatter; @assert format("julia"; overwrite=false)'
```

## Polyglot Conformance Suite

All language SDKs share a mechanical contract under `conformance/` (`contract.json`,
language-agnostic test vectors, a schema-validating Go mock server, and cross-SDK
interop checks) enforced in CI by `.github/workflows/conformance.yml`.

Validate all SDK GraphQL queries against `shared/schema.gql` and check cross-SDK operation parity:

```bash
go test -tags conformance -v ./conformance/...
```

Verify bidirectional local `FileSystemClient` interoperability between Python and Julia:

```bash
bash conformance/run_fs_interop.sh
```

See `conformance/README.md` for details on running the shared mock server and adding a new SDK language.
