"""Streamlit web app that launches a Julia simulation task on Numerous."""

from __future__ import annotations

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
    """
    Local fallback executed when running outside the Numerous Platform.

    On Numerous, `NUMEROUS_EXECUTOR=NUMEROUS_PLATFORM_EXECUTOR` routes calls
    directly to the `julia_sim` Docker image defined in `numerous.toml`.
    """
    ctrl = get_task_controller()
    payload = {
        "run_id": run_id,
        "damping": damping,
        "stiffness": stiffness,
        "t_end": t_end,
        "steps": steps,
    }
    env = os.environ.copy()
    env["NUMEROUS_INPUT_DATA"] = json.dumps(payload)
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


st.title("Python Web App + Julia Simulation Task")

damping = st.slider("Damping coefficient (c)", 0.05, 2.0, 0.25, 0.05)
stiffness = st.slider("Stiffness (k)", 0.5, 10.0, 2.0, 0.5)
t_end = st.slider("Duration (s)", 2.0, 30.0, 10.0, 1.0)
steps = st.number_input("Time steps", min_value=20, max_value=5000, value=200, step=20)

if st.button("Run Julia Simulation"):
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    instance = julia_sim(
        run_id=run_id,
        damping=float(damping),
        stiffness=float(stiffness),
        t_end=float(t_end),
        steps=int(steps),
    )

    progress_bar = st.progress(0.0, text=f"Started task {instance.id} ...")
    while not instance.is_done():
        progress_bar.progress(
            min(max(instance.get_progress(), 0.0), 1.0),
            text=f"Running Julia simulation ({instance.get_progress() * 100:.0f}%)",
        )
        time.sleep(0.5)

    summary = wait_for_completion(instance)
    progress_bar.progress(1.0, text="Simulation complete")
    st.success(f"Completed run `{run_id}`")
    st.json(summary)

    run_col = collection("simulations").collection(run_id)
    csv_text = run_col.file("timeseries.csv").read_text()
    st.download_button(
        "Download timeseries.csv",
        data=csv_text,
        file_name=f"{run_id}-timeseries.csv",
        mime="text/csv",
    )
