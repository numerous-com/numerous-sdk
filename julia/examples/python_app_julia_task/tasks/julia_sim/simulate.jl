"""
Standalone Julia RK4 damped-oscillator simulation task for Numerous.

Works identically both locally (`NUMEROUS_INPUT_DATA='{"run_id":"local"}' julia --project=. simulate.jl`)
and inside a Numerous Platform task container (`NUMEROUS_TASK_INSTANCE_ID` set).
"""

using Numerous

function rk4_step(x::Float64, v::Float64, dt::Float64, c::Float64, k::Float64)
    a(pos, vel) = -c * vel - k * pos

    k1_x = v
    k1_v = a(x, v)

    k2_x = v + 0.5 * dt * k1_v
    k2_v = a(x + 0.5 * dt * k1_x, v + 0.5 * dt * k1_v)

    k3_x = v + 0.5 * dt * k2_v
    k3_v = a(x + 0.5 * dt * k2_x, v + 0.5 * dt * k2_v)

    k4_x = v + dt * k3_v
    k4_v = a(x + dt * k3_x, v + dt * k3_v)

    x_next = x + (dt / 6.0) * (k1_x + 2.0 * k2_x + 2.0 * k3_x + k4_x)
    v_next = v + (dt / 6.0) * (k1_v + 2.0 * k2_v + 2.0 * k3_v + k4_v)
    return x_next, v_next
end

run_task_entrypoint() do inputs, ctrl
    run_id = String(get(inputs, "run_id", "default-run"))
    c = Float64(get(inputs, "damping", 0.25))
    k = Float64(get(inputs, "stiffness", 2.0))
    t_end = Float64(get(inputs, "t_end", 10.0))
    steps = Int(get(inputs, "steps", 200))

    dt = t_end / steps
    x = 1.0
    v = 0.0
    max_abs_x = abs(x)

    csv_buf = IOBuffer()
    println(csv_buf, "t,position,velocity")
    println(csv_buf, "0.0,$(x),$(v)")

    report_every = max(1, steps ÷ 10)
    for i in 1:steps
        x, v = rk4_step(x, v, dt, c, k)
        t = i * dt
        max_abs_x = max(max_abs_x, abs(x))
        println(csv_buf, "$(t),$(x),$(v)")

        if i % report_every == 0
            set_progress!(ctrl, i / steps; message = "Simulated step $(i)/$(steps)")
        end
    end

    # Store full time-series and summary in the shared Numerous Collection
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
