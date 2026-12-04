#!/usr/bin/env bash
set -euo pipefail

# Bidirectional local FileSystemClient interoperability test:
#   1. Python writes a nested collection, tagged document, and tagged file -> Julia reads them.
#   2. Julia runs the simulation task example -> Python reads the summary document and CSV file.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
JULIA_BIN="${JULIA_BIN:-julia}"

TMP_COL="$(mktemp -d)"
trap 'rm -rf "$TMP_COL"' EXIT

export NUMEROUS_COLLECTIONS_BASE_PATH="$TMP_COL"
unset NUMEROUS_API_URL NUMEROUS_API_ACCESS_TOKEN NUMEROUS_ORGANIZATION_ID

echo "==> [1/2] Python writes -> Julia reads"
"$PYTHON_BIN" - <<'PY'
from numerous.collections import collection

run_col = collection("interop").collection("from_python")
run_col.tag("origin", "python")

doc = run_col.document("params")
doc.set({"dt": 0.05, "steps": 25, "label": "py-to-jl"})
doc.tag("stage", "input")

f = run_col.file("input.csv")
f.save("t,x\n0.0,1.0\n")
f.tag("fmt", "csv")
PY

"$JULIA_BIN" --project="$REPO_ROOT/julia" -e '
using Numerous
using Test

run_col = collection(collection("interop"), "from_python")
@test tags(run_col) == Dict("origin" => "python")

doc = document(run_col, "params")
@test exists(doc)
@test get_doc(doc) == Dict("dt" => 0.05, "steps" => 25, "label" => "py-to-jl")
@test tags(doc) == Dict("stage" => "input")

f = file(run_col, "input.csv")
@test exists(f)
@test read_text(f) == "t,x\n0.0,1.0\n"
@test tags(f) == Dict("fmt" => "csv")
println("OK: Julia read Python-written local collection")
'

echo "==> [2/2] Julia writes (simulation example) -> Python reads"
NUMEROUS_INPUT_DATA='{"run_id":"interop-sim","damping":0.2,"stiffness":3.0,"t_end":4.0,"steps":40}' \
  "$JULIA_BIN" --project="$REPO_ROOT/julia" \
  "$REPO_ROOT/julia/examples/python_app_julia_task/tasks/julia_sim/simulate.jl"

"$PYTHON_BIN" - <<'PY'
from numerous.collections import collection

run_col = collection("simulations").collection("interop-sim")
summary = run_col.document("summary").get()
assert summary is not None
assert summary["run_id"] == "interop-sim"
assert summary["steps"] == 40

csv_lines = run_col.file("timeseries.csv").read_text().splitlines()
assert csv_lines[0] == "t,position,velocity"
assert len(csv_lines) == 42
print("OK: Python read Julia-written simulation collection")
PY
