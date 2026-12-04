# Tutorial: Python Web App with a Julia Simulation Task

A common engineering workflow on Numerous is pairing a **slim Python web UI**
(Streamlit, FastAPI, Dash, Panel, or Marimo) with a **heavy Julia numerical
simulation** (DifferentialEquations.jl, ModelingToolkit.jl, JuMP, etc.).

With **per-task Docker images** (`[[tasks]]` with `docker`) and **`Numerous.jl`**,
your Python web app image stays tiny and fast to deploy/boot while the heavy Julia
runtime and precompiled packages live exclusively in the simulation task's container.

A complete, runnable copy of this project lives in the repository at
`julia/examples/python_app_julia_task/`.

---

## 1. Project Layout

```text
my-sim-app/
├── numerous.toml                    # Slim Python web app + isolated Julia task image
├── requirements.txt                 # streamlit, numerous
├── app.py                           # Python web UI launching the Julia task
└── tasks/
    └── julia_sim/
        ├── Dockerfile               # Builds & precompiles the Julia simulation image
        ├── Project.toml             # Julia dependencies (Numerous.jl, solvers, etc.)
        └── simulate.jl              # Simulation script using Numerous.jl
```

---

## 2. Configure `numerous.toml`

Define your web app under `[python]` and give the Julia simulation its own Docker
image under `[[tasks]]`:

```toml
name = "Python + Julia Simulation App"
description = "Slim Python Streamlit web app running a Julia simulation task"
cover_image = "app_cover.jpg"
port = 8501
exclude = [
  "*venv",
  "venv*",
  ".git",
  ".env",
  "collections",
  "tasks/julia_sim/Manifest.toml",
]

[python]
library = "streamlit"
version = "3.12"
app_file = "app.py"
requirements_file = "requirements.txt"

[[tasks]]
name = "julia_sim"
docker = { dockerfile = "tasks/julia_sim/Dockerfile", context = "tasks/julia_sim" }
```

Key details:

- Because `docker` is set on `[[tasks]]`, `command` is optional—Numerous executes
  the image's `CMD` / `ENTRYPOINT`.
- `docker.dockerfile` and `docker.context` are relative to the app root, and the
  `Dockerfile` must be inside `context`.
- Excluding `collections` prevents local test data from being uploaded during
  `numerous deploy`.

---

## 3. Build & Precompile the Julia Task Image

**Precompiling Julia packages during `docker build` is essential.** Without it,
every task container launch pays JIT/package precompilation latency at runtime.

Create `tasks/julia_sim/Project.toml`:

```toml
name = "JuliaSimTask"
version = "0.1.0"

[deps]
Numerous = "ea0bd59d-f4d1-4d20-8184-265c46196b5d"

[compat]
julia = "1.10"
```

Create `tasks/julia_sim/Dockerfile`:

```dockerfile
FROM julia:1.11-bookworm

RUN useradd --create-home --uid 1000 --shell /bin/bash appuser \
    && mkdir -p /app /opt/julia-depot \
    && chown -R appuser:appuser /app /opt/julia-depot

WORKDIR /app

# Store the compiled depot inside the image so containers start in seconds.
ENV JULIA_DEPOT_PATH=/opt/julia-depot
ENV JULIA_PROJECT=/app

USER appuser

# Install & precompile dependencies in a cached layer before copying simulate.jl.
COPY --chown=appuser:appuser Project.toml ./
RUN julia --project=. -e ' \
    using Pkg; \
    Pkg.add(url="https://github.com/numerous-com/numerous-sdk", subdir="julia"); \
    Pkg.instantiate(); \
    Pkg.precompile()'

COPY --chown=appuser:appuser simulate.jl ./

# Warm the module load cache at build time.
RUN julia --project=. -e 'using Numerous'

CMD ["julia", "--project=.", "simulate.jl"]
```

!!! tip "Heavy packages like ModelingToolkit.jl or DifferentialEquations.jl"
    Add them to `Project.toml` before `Pkg.instantiate(); Pkg.precompile()`, and
    optionally run a tiny 1-step warmup call during `docker build` (or use
    `PrecompileTools.jl`) so first-step compilation happens once per image build
    rather than on every task run.

---

## 4. Write the Julia Simulation (`tasks/julia_sim/simulate.jl`)

Use `run_task_entrypoint` so the exact same script runs both locally and inside a
Numerous Platform container:

```julia
using Numerous

function rk4_step(x::Float64, v::Float64, dt::Float64, c::Float64, k::Float64)
    a(pos, vel) = -c * vel - k * pos
    k1_x, k1_v = v, a(x, v)
    k2_x, k2_v = v + 0.5 * dt * k1_v, a(x + 0.5 * dt * k1_x, v + 0.5 * dt * k1_v)
    k3_x, k3_v = v + 0.5 * dt * k2_v, a(x + 0.5 * dt * k2_x, v + 0.5 * dt * k2_v)
    k4_x, k4_v = v + dt * k3_v, a(x + dt * k3_x, v + dt * k3_v)
    return (
        x + (dt / 6.0) * (k1_x + 2.0 * k2_x + 2.0 * k3_x + k4_x),
        v + (dt / 6.0) * (k1_v + 2.0 * k2_v + 2.0 * k3_v + k4_v),
    )
end

run_task_entrypoint() do inputs, ctrl
    run_id = String(get(inputs, "run_id", "default-run"))
    c = Float64(get(inputs, "damping", 0.25))
    k = Float64(get(inputs, "stiffness", 2.0))
    t_end = Float64(get(inputs, "t_end", 10.0))
    steps = Int(get(inputs, "steps", 200))

    dt = t_end / steps
    x, v = 1.0, 0.0
    max_abs_x = abs(x)

    csv_buf = IOBuffer()
    println(csv_buf, "t,position,velocity")
    println(csv_buf, "0.0,$(x),$(v)")

    report_every = max(1, steps ÷ 10)
    for i in 1:steps
        x, v = rk4_step(x, v, dt, c, k)
        max_abs_x = max(max_abs_x, abs(x))
        println(csv_buf, "$(i * dt),$(x),$(v)")

        if i % report_every == 0
            set_progress!(ctrl, i / steps; message = "Simulated step $(i)/$(steps)")
        end
    end

    # Persist large artifacts in a shared Collection readable by the Python web app
    run_col = collection(collection("simulations"), run_id)
    save_file!(run_col, "timeseries.csv", String(take!(csv_buf)))

    summary = Dict{String,Any}(
        "run_id" => run_id,
        "steps" => steps,
        "final_position" => x,
        "final_velocity" => v,
        "peak_displacement" => max_abs_x,
    )
    set_doc!(document(run_col, "summary"), summary)
    set_progress!(ctrl, 1.0; message = "Saved simulation results")

    return Dict("result" => summary)
end
```

How data flows between Python and Julia:

1. **Inputs**: Python passes a dictionary to `julia_sim(...)`. On Numerous,
   `PlatformExecutor` serializes it and the backend injects it into
   `NUMEROUS_INPUT_DATA`. `Numerous.jl` automatically accepts both raw UTF-8 JSON
   (from `numerous task instance create` or local dev) and Base64 JSON (from the
   Python SDK).
2. **Progress & summary output**: `set_progress!` and `set_output!` update the
   task instance over GraphQL so the Python app sees live progress and
   `wait_for_completion(instance)` receives `summary`.
3. **Large artifacts (CSV/Parquet/Arrow/plots)**: Saved directly to
   `collection("simulations")` via presigned URLs (with `(30s, 300s)` timeouts and
   3x transient retry) and read back in Python via `collection("simulations")`.

---

## 5. Trigger the Julia Task from Python (`app.py`)

Decorate a Python function with `@task(name="julia_sim")` whose name matches
`[[tasks]] name = "julia_sim"` in `numerous.toml`.

- **When deployed on Numerous**, `NUMEROUS_EXECUTOR=NUMEROUS_PLATFORM_EXECUTOR`
  routes `julia_sim(...)` directly to the platform's Julia Docker image (the
  Python body is not executed).
- **When running locally**, the Python body runs as a local fallback that shells
  out to `julia`, sharing the exact same `./collections` directory:

```python
import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import streamlit as st
from numerous.collections import collection
from numerous.tasks import get_task_controller, task, wait_for_completion

JULIA_TASK_DIR = Path(__file__).parent / "tasks" / "julia_sim"


@task(name="julia_sim")
def julia_sim(
    run_id: str,
    damping: float = 0.25,
    stiffness: float = 2.0,
    t_end: float = 10.0,
    steps: int = 200,
) -> dict[str, Any]:
    """Local dev fallback; on Numerous, the Julia Docker image runs instead."""
    ctrl = get_task_controller()
    env = os.environ.copy()
    env["NUMEROUS_INPUT_DATA"] = json.dumps(
        {
            "run_id": run_id,
            "damping": damping,
            "stiffness": stiffness,
            "t_end": t_end,
            "steps": steps,
        }
    )
    env.setdefault("NUMEROUS_COLLECTIONS_BASE_PATH", "collections")

    ctrl.set_progress(0.1)
    subprocess.run(
        ["julia", f"--project={JULIA_TASK_DIR}", str(JULIA_TASK_DIR / "simulate.jl")],
        env=env,
        check=True,
    )
    ctrl.set_progress(1.0)

    summary = collection("simulations").collection(run_id).document("summary").get() or {}
    ctrl.set_output({"result": summary})
    return summary


if st.button("Run Julia Simulation"):
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    instance = julia_sim(run_id=run_id, damping=0.25, stiffness=2.0, t_end=10.0, steps=200)

    bar = st.progress(0.0, text=f"Started {instance.id}")
    while not instance.is_done():
        bar.progress(instance.get_progress())
        time.sleep(0.5)

    summary = wait_for_completion(instance)
    st.json(summary)
    csv_text = collection("simulations").collection(run_id).file("timeseries.csv").read_text()
    st.download_button("Download CSV", data=csv_text, file_name="timeseries.csv")
```

---

## 6. Run Locally, Then Deploy

### Local development (no Docker required)

1. Instantiate the Julia task environment once:
   ```bash
   julia --project=tasks/julia_sim -e 'using Pkg; Pkg.add(url="https://github.com/numerous-com/numerous-sdk", subdir="julia"); Pkg.instantiate()'
   ```
2. Test the Julia simulation standalone:
   ```bash
   NUMEROUS_INPUT_DATA='{"run_id":"local-1","steps":100}' \
     julia --project=tasks/julia_sim tasks/julia_sim/simulate.jl
   ```
3. Launch the Python web app locally:
   ```bash
   streamlit run app.py
   ```
   Both Python and Julia share `./collections` automatically via `FileSystemClient`.

### Deploy to Numerous

```bash
numerous deploy
```

Inspect registered tasks and trigger/watch instances via CLI:

```bash
numerous task list
numerous task instance create julia_sim --input '{"run_id":"cli-1","steps":500}'
numerous task instance logs <instance-id>
```

---

## 7. Common Pitfalls & Best Practices

- **Task name must match `numerous.toml` exactly**: `@task(name="julia_sim")` in
  Python must match `[[tasks]] name = "julia_sim"`.
- **Keep task outputs small, store bulk data in Collections**: Put lightweight
  metrics/JSON summaries in `set_output!`, and write multi-MB CSV/Parquet/Arrow
  time-series files to `collection(...)` via `save_file!`.
- **Don't exclude task files in `numerous.toml`**: Top-level `exclude` applies to
  the whole uploaded project archive before task images are built. Exclude local
  caches (`collections`, `Manifest.toml` if OS-specific), not `tasks/julia_sim/`.
- **Precompile in `Dockerfile`**: Always set `ENV JULIA_DEPOT_PATH=/opt/julia-depot`
  and run `Pkg.precompile()` during `docker build` so ECS task containers start
  in seconds.
- **Standalone local testing**: Use `run_task_entrypoint` (or
  `get_task_controller(; local_fallback = true)`) so your Julia script works
  outside a platform container without requiring `NUMEROUS_TASK_INSTANCE_ID`.
