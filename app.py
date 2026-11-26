"""LOX Lab mission control (Streamlit user interface).

Run:  streamlit run app.py

This file only handles the interface. Physics lives in loxlab/devices.py and
loxlab/plant.py, and game rules live in loxlab/game.py.
"""

import time

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from loxlab import diagram, game
from loxlab.plant import Plant, Config, Controls

st.set_page_config(page_title="LOX Lab", page_icon="🚀", layout="wide")

COL = dict(lox="#38bdf8", rkt="#2563eb", rp1="#f59e0b", comp="#a78bfa",
           sep="#34d399", liq="#38bdf8", pump="#f59e0b", ok="#34d399",
           warn="#f59e0b", err="#ef4444", grid="#1f2b3d", text="#c8d3e3")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&display=swap');
.stApp { background:#070b12; }
h1,h2,h3,h4, .mono, [data-testid="stMetricLabel"], [data-testid="stMetricValue"] {
  font-family:'JetBrains Mono', ui-monospace, monospace !important; letter-spacing:.03em; }
[data-testid="stMetricValue"] { font-size:1.35rem; color:#e2e8f0; }
[data-testid="stMetricLabel"] { color:#6b7a90; text-transform:uppercase; font-size:.72rem; }
[data-testid="stMetric"] { background:#0d1522; border:1px solid #1f2b3d; border-radius:8px; padding:10px 14px; }
.clock { font-family:'JetBrains Mono',monospace; font-size:2rem; color:#38bdf8; text-align:right; }
.chip { display:inline-block; font-family:'JetBrains Mono',monospace; font-size:.75rem;
        padding:3px 10px; border-radius:999px; border:1px solid; margin-right:6px; }
.panel-title { font-family:'JetBrains Mono',monospace; color:#6b7a90; font-size:.78rem;
               letter-spacing:.12em; margin:2px 0 6px 0; }
.obj { font-family:'JetBrains Mono',monospace; font-size:.85rem; margin:2px 0; }
</style>""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
def new_plant():
    st.session_state.plant = Plant(Config(), Controls(plant_on=False))
    st.session_state.running = False
    st.session_state.result = None       # mission outcome dict
    st.session_state.scrub = None
    st.session_state.trip = None


if "plant" not in st.session_state:
    new_plant()
    st.session_state.mode = "Mission Mode"
    st.session_state.mission = game.MISSIONS[0].key

plant: Plant = st.session_state.plant


def fmt_clock(t):
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    return f"T+ {h:02d}:{m:02d}:{s:02d}"


# ---------------------------------------------------------------------------
# Sidebar: main menu
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### 🚀 LOX LAB")
    st.caption("Falcon 9 propellant plant · AME 310 virtual thermo lab")
    mode = st.radio("MAIN MENU", ["Mission Mode", "Free Play", "Comparison Mode"],
                    key="mode_radio",
                    index=["Mission Mode", "Free Play", "Comparison Mode"].index(st.session_state.mode))
    if mode != st.session_state.mode:
        st.session_state.mode = mode
        new_plant()
        st.rerun()

    if mode == "Mission Mode":
        titles = {m.title: m.key for m in game.MISSIONS}
        cur = game.MISSION_BY_KEY[st.session_state.mission].title
        pick = st.selectbox("MISSION", list(titles), index=list(titles).index(cur))
        if titles[pick] != st.session_state.mission:
            st.session_state.mission = titles[pick]
            new_plant()
            st.rerun()

    if mode != "Comparison Mode":
        st.markdown("---")
        st.markdown('<div class="panel-title">SIM CLOCK</div>', unsafe_allow_html=True)
        speed = st.select_slider("Time warp (sim time per tick)",
                                 options=["1 min", "5 min", "15 min", "30 min", "1 h"],
                                 value="5 min")
        warp = {"1 min": 60, "5 min": 300, "15 min": 900, "30 min": 1800, "1 h": 3600}[speed]
        c1, c2 = st.columns(2)
        finished = st.session_state.result is not None
        if c1.button("⏸ PAUSE" if st.session_state.running else "▶ RUN",
                     width="stretch", disabled=finished):
            st.session_state.running = not st.session_state.running
            st.rerun()
        if c2.button("⟲ RESET", width="stretch"):
            new_plant()
            st.rerun()
        if st.button("⏭ Step one tick", width="stretch",
                     disabled=st.session_state.running or finished):
            plant.step(warp)
            st.rerun()


# ---------------------------------------------------------------------------
# Comparison mode
# ---------------------------------------------------------------------------
def case_controls(label, defaults, key):
    st.markdown(f'<div class="panel-title">{label}</div>', unsafe_allow_html=True)
    d = {}
    d["air_mdot"] = st.slider("Air flow (kg/s)", 1.0, 10.0, defaults["air_mdot"], 0.5, key=key + "m")
    d["inlet_T"] = st.slider("Intake air temperature (K)", 270.0, 320.0, defaults["inlet_T"], 1.0, key=key + "T")
    d["inlet_P"] = st.slider("Intake air pressure (atm)", 0.80, 1.05, defaults["inlet_P"] / 101325, 0.01,
                             key=key + "P") * 101325
    d["pressure_ratio"] = st.slider("Pressure ratio", 2.0, 14.0, defaults["pressure_ratio"], 0.1, key=key + "p")
    d["n_stages"] = st.slider("Compressor stages", 1, 4, defaults["n_stages"], key=key + "n")
    d["intercool"] = st.checkbox("Intercooling", defaults["intercool"], key=key + "i")
    d["recovery"] = st.slider("O₂ recovery", 0.4, 0.95, defaults["recovery"], 0.05, key=key + "r")
    d["eta_compressor"] = st.slider("Compressor η_s", 0.6, 0.95, defaults["eta_compressor"], 0.01, key=key + "e")
    d["eta_separator"] = st.slider("Separator η_II", 0.1, 0.6, defaults["eta_separator"], 0.01, key=key + "s")
    d["liquefier_fom"] = st.slider("Liquefier FOM", 0.15, 0.6, defaults["liquefier_fom"], 0.01, key=key + "f")
    return d


if st.session_state.mode == "Comparison Mode":
    st.markdown("## COMPARISON MODE")
    st.caption("Each case produces enough LOX for a full Falcon 9 load (plus 3% margin), "
               "then pumps it aboard with the plant shut down. Same pad, same tanks.")
    base = dict(air_mdot=5.0, inlet_T=300.0, inlet_P=101325.0, pressure_ratio=6.0, n_stages=2,
                intercool=True, recovery=0.8, eta_compressor=0.85, eta_separator=0.30,
                liquefier_fom=0.35)
    alt = dict(base, pressure_ratio=10.5, n_stages=3, recovery=0.95, air_mdot=8.0)
    ca, cb = st.columns(2)
    with ca:
        A = case_controls("CASE A", base, "A")
    with cb:
        B = case_controls("CASE B", alt, "B")
    if st.button("▶ RUN COMPARISON", type="primary"):
        with st.spinner("Simulating both cases..."):
            st.session_state.cmp = [game.run_scenario(A), game.run_scenario(B)]
    if st.session_state.get("cmp"):
        (pa, ma), (pb, mb) = st.session_state.cmp
        rows = [
            ("Separator feed pressure (bar)", "feed_pressure_bar", "{:.2f}"),
            ("Peak compressor discharge T (K)", "discharge_T", "{:.0f}"),
            ("Tank pressure / temperature", None, "1.01 bar / 90.2 K (saturated LOX)"),
            ("Time to make the load (h)", "time_to_fill_h", "{:.2f}"),
            ("Rocket LOX loaded (kg)", "rocket_lox", "{:,.0f}"),
            ("Rocket LOX volume (m³)", "rocket_lox_volume_m3", "{:.2f}"),
            ("LOX purity (mol O₂)", "purity", "{:.2%}"),
            ("Compressor work (MWh)", "W_comp_mwh", "{:.2f}"),
            ("Separator work (MWh)", "W_sep_mwh", "{:.2f}"),
            ("Liquefier work (MWh)", "W_liq_mwh", "{:.2f}"),
            ("Pump work (MWh)", "W_pumps_mwh", "{:.3f}"),
            ("Total work (MWh)", "energy_mwh", "{:.2f}"),
            ("Heat rejected to ambient (MWh)", "Q_rej_mwh", "{:.2f}"),
            ("Heat leaked into tanks (MWh)", "Q_leak_mwh", "{:.3f}"),
            ("Specific energy (kWh/kg loaded)", "specific_energy_kwh", "{:.3f}"),
            ("Pad 2nd-law efficiency", "pad_efficiency", "{:.1%}"),
            ("Boil-off loss", "boiloff_fraction", "{:.2%}"),
            ("Mass conservation error", "mass_closure", "{:.1e}"),
            ("Energy conservation error", "energy_closure", "{:.1e}"),
        ]
        table = []
        for label, key_, fmt in rows:
            if key_ is None:
                table.append((label, fmt, fmt, "—")); continue
            va, vb = ma[key_], mb[key_]
            diff = "—" if "conservation" in label else (fmt.format(vb - va) if fmt != "{:,.0f}" else f"{vb - va:+,.0f}")
            if diff != "—" and not diff.startswith("-") and not diff.startswith("+"):
                diff = "+" + diff
            table.append((label, fmt.format(va), fmt.format(vb), diff))
        df = pd.DataFrame(table, columns=["Metric", "Case A", "Case B", "B − A"])
        st.dataframe(df, hide_index=True, width="stretch")
        if not ma["purity"] >= game.ROCKET_GRADE or not mb["purity"] >= game.ROCKET_GRADE:
            st.warning("A case below 99.5% purity would be scrubbed in Mission 04.")

        g1, g2 = st.columns(2)
        fig = go.Figure()
        for (p, name, col) in ((pa, "A", COL["comp"]), (pb, "B", COL["lox"])):
            t, m = p.series("store_O2")
            _, n = p.series("store_N2")
            fig.add_scatter(x=t / 3600, y=(m + n) / 1000, name=f"Case {name} storage", line=dict(color=col))
            _, r1 = p.series("rkt_O2"); _, r2 = p.series("rkt_N2")
            fig.add_scatter(x=t / 3600, y=(r1 + r2) / 1000, name=f"Case {name} rocket",
                            line=dict(color=col, dash="dot"))
        fig.update_layout(title="LOX inventory", xaxis_title="Time (h)", yaxis_title="Mass (t)")

        def style(f, h=340):
            f.update_layout(template="plotly_dark", paper_bgcolor="#070b12", plot_bgcolor="#0d1522",
                            height=h, margin=dict(l=50, r=20, t=40, b=40),
                            font=dict(family="JetBrains Mono, monospace", size=11),
                            legend=dict(orientation="h", y=-0.25))
            f.update_xaxes(gridcolor=COL["grid"]); f.update_yaxes(gridcolor=COL["grid"])
            return f
        g1.plotly_chart(style(fig), width="stretch")

        bar = go.Figure()
        for key, lab, col in (("E_comp", "Compressor", COL["comp"]), ("E_sep", "Separator", COL["sep"]),
                              ("E_liq", "Liquefier", COL["liq"]), ("E_pump_lox", "Pumps", COL["pump"])):
            vals = []
            for p in (pa, pb):
                s = p.state()
                v = s[key] + (s["E_pump_rp1"] if key == "E_pump_lox" else 0)
                vals.append(v / 3.6e9)
            bar.add_bar(x=["Case A", "Case B"], y=vals, name=lab, marker_color=col)
        bar.update_layout(barmode="stack", title="Where the energy went", yaxis_title="MWh")
        g2.plotly_chart(style(bar), width="stretch")
    st.stop()


# ---------------------------------------------------------------------------
# Mission / Free Play: controls
# ---------------------------------------------------------------------------
mission = game.MISSION_BY_KEY[st.session_state.mission] if st.session_state.mode == "Mission Mode" else None
locked = mission is not None    # device efficiencies are fixed hardware in missions
finished = st.session_state.result is not None

# ---------------------------------------------------------------------------
# Live dashboard. While the clock runs, st.fragment re-runs just this part on a
# timer, so every tick completes cleanly (no stale elements left on screen).
# ---------------------------------------------------------------------------
def check_mission(plant):
    """Mark the mission complete or failed; returns True if it just ended."""
    if not mission or st.session_state.result is not None:
        return False
    status = game.mission_status(mission.key, plant)
    if status == "success":
        st.session_state.result = dict(kind="goal", ok=True)
    elif status == "failed":
        st.session_state.result = dict(kind="timeout", ok=False,
                                       reason=f"Time limit T+{mission.time_limit_h:.0f} h reached.")
    else:
        return False
    st.session_state.running = False
    return True


RUNNING = bool(st.session_state.running and st.session_state.result is None)


@st.fragment(run_every=0.6 if RUNNING else None)
def dashboard():
    plant = st.session_state.plant
    if st.session_state.running and st.session_state.result is None:
        dt = warp
        if mission:   # don't overshoot the time limit by a whole tick
            dt = min(dt, max(mission.time_limit_h * 3600 - plant.t + 1, 1))
        plant.step(dt)
    if check_mission(plant):
        st.rerun()    # full rerun: stops the timer and updates the sidebar
    finished = st.session_state.result is not None

    # Header
    h1, h2 = st.columns([3, 1])
    with h1:
        st.markdown("## LOX LAB · PAD 1 PROPELLANT CONTROL")
        sub = mission.title if mission else "FREE PLAY"
        st.markdown(f'<span class="mono" style="color:#6b7a90">{sub}</span>', unsafe_allow_html=True)
    with h2:
        st.markdown(f'<div class="clock">{fmt_clock(plant.t)}</div>', unsafe_allow_html=True)
        if mission:
            left = mission.time_limit_h * 3600 - plant.t
            col = COL["ok"] if left > 3600 else COL["warn"] if left > 0 else COL["err"]
            st.markdown(f'<div style="text-align:right"><span class="chip" style="color:{col};border-color:{col}">'
                        f'LIMIT T+{mission.time_limit_h:.0f}:00:00</span></div>', unsafe_allow_html=True)

    warns = game.warnings(plant, purity_matters=(mission is None or
                                                mission.key in ("rocket_grade", "launch_window")))
    state = plant.state()

    # ---------------------------------------------------------------------------
    # Orientation for new players: how it works, the mission, and the next step
    # ---------------------------------------------------------------------------
    with st.expander("👋 NEW HERE? HOW LOX LAB WORKS", expanded=(plant.t == 0 and not finished)):
        st.markdown("""
    **You run the oxygen plant at a Falcon 9 launch pad.** Rockets burn liquid oxygen (LOX), and LOX is made from plain air. Your job is to make it, store it and load it onto the rocket, using as little energy and losing as little to boil-off as you can.

    **How the plant works (follow the diagram left to right):**
    1. **Air intake → Compressor** squeezes air. A higher pressure ratio gives purer oxygen but costs more work and heats the gas (stay under 450 K or it trips).
    2. **Separator** splits the air into oxygen (blue dots) and nitrogen (gray dots, vented out the top).
    3. **Liquefier** chills the oxygen to −183 °C (90 K) so it becomes liquid. This is the most energy-hungry step.
    4. **LOX storage → LOX pump → Falcon 9.** Liquid sitting in a tank slowly boils away, especially in the rocket's thin tank. The **RP-1 pump** loads kerosene fuel.

    **How to play:** pick a mission in the sidebar, flip the **Plant** switch on, press **▶ RUN** to start the clock, then adjust the sliders and watch the numbers. Meet every objective before the time limit. You're graded on real engineering metrics: second-law efficiency, boil-off and time.
    """)

    with st.container(border=True):
        mc1, mc2 = st.columns([1.35, 1])
        with mc1:
            if mission:
                left_s = max(mission.time_limit_h * 3600 - plant.t, 0)
                st.markdown(f'<div class="panel-title">YOUR MISSION · {fmt_clock(left_s).replace("T+ ", "")} LEFT</div>',
                            unsafe_allow_html=True)
                st.markdown(f"#### {mission.title.split('· ')[-1].title()}")
                st.write(mission.briefing)
                for desc, ok in game.objectives(mission.key, plant):
                    col = COL["ok"] if ok else "#c8d3e3"
                    st.markdown(f'<div class="obj" style="color:{col}">{"■" if ok else "□"} {desc}</div>',
                                unsafe_allow_html=True)
            else:
                st.markdown('<div class="panel-title">FREE PLAY</div>', unsafe_allow_html=True)
                st.markdown("#### Experiment")
                st.write("No objectives and no time limit. Device efficiencies, intake air and tank heat "
                         "leaks are unlocked. Try it: what does a fourth compressor stage actually buy you?")
        with mc2:
            res = st.session_state.result
            if not finished:
                hint = game.next_step(mission.key if mission else None, plant, st.session_state.running)
                st.markdown('<div class="panel-title" style="color:#38bdf8">▶ NEXT STEP</div>', unsafe_allow_html=True)
                st.info(hint)
                slot = st.empty()   # fixed slot so a stale button never lingers during auto-run
                if not plant.controls.plant_on and state["store_total"] < 1 and state["rkt_lox_total"] < 1:
                    if slot.button("⚡ Turn the plant on", width="stretch"):
                        plant.set_controls(plant_on=True)
                        T_trip = game.over_temperature(plant)
                        if T_trip:
                            plant.set_controls(plant_on=False)
                            st.session_state.trip = (f"COMPRESSOR TRIP: discharge would reach {T_trip:.0f} K. "
                                                     "Add stages or lower the pressure ratio, then restart.")
                        st.rerun()
                elif not st.session_state.running and plant.t == 0:
                    if slot.button("▶ Start the clock", width="stretch"):
                        st.session_state.running = True
                        st.rerun()
                else:
                    slot.empty()
            if mission and mission.launch and not finished:
                checks = game.launch_checks(plant)
                go_ = all(ok for _, ok in checks)
                st.markdown(f'<span class="chip" style="color:{COL["ok"] if go_ else COL["err"]};'
                            f'border-color:{COL["ok"] if go_ else COL["err"]}">'
                            f'{"GO FOR LAUNCH" if go_ else "NO-GO"}</span>', unsafe_allow_html=True)
                if st.button("🚀 LAUNCH", type="primary", width="stretch"):
                    if go_:
                        st.session_state.result = dict(kind="launch", ok=True,
                                                       delivered=state["rkt_lox_total"])
                        st.session_state.running = False
                        st.balloons()
                    else:
                        st.session_state.scrub = [d for d, ok in checks if not ok]
                    st.rerun()
                if st.session_state.scrub:
                    st.error("SCRUB · " + " · ".join(st.session_state.scrub))
            if res:
                good = res["ok"]
                title = ("LIFTOFF ✔" if res["kind"] == "launch" else "MISSION COMPLETE ✔") if good else "MISSION FAILED ✗"
                st.markdown(f'<div class="panel-title" style="color:{COL["ok"] if good else COL["err"]};'
                            f'font-size:1rem">{title}</div>', unsafe_allow_html=True)
                if not good:
                    st.write(res.get("reason", ""))
                perf, rows = game.scorecard(plant, res.get("delivered"),
                                            mission.time_limit_h if mission else None)
                df = pd.DataFrame([(a_, b_, g_ or "") for a_, b_, g_ in rows], columns=["Metric", "Value", "Grade"])
                st.dataframe(df, hide_index=True, width="stretch")
                st.caption("Pad efficiency = minimum (reversible) work for the LOX you delivered ÷ "
                           "actual work spent. It penalizes device losses, boil-off and overproduction. "
                           "Press ⟲ RESET to try again.")

    for kind, msg in warns:
        {"error": st.error, "warn": st.warning, "info": st.info}[kind](msg)

    components.html(diagram.render(plant, warns), height=420)

    f = state["flows"]
    m = st.columns(6)
    m[0].metric("Storage LOX", f"{max(state['store_total'], 0):,.0f} kg")
    m[1].metric("Rocket LOX", f"{state['rkt_lox_total']:,.0f} kg",
                f"-{f['boil_rocket']:.2f} kg/s boil-off" if f["boil_rocket"] > 0 else None,
                delta_color="normal", delta_arrow="off")
    m[2].metric("Rocket RP-1", f"{state['rkt_RP1']:,.0f} kg")
    m[3].metric("Power draw", f"{f['power_total']/1e3:,.0f} kW")
    m[4].metric("Energy used", f"{state['E_total']/3.6e9:.2f} MWh")
    pur = state["store_purity"] if state["store_total"] > 1 else state["product_purity"]
    m[5].metric("O₂ purity", "—" if np.isnan(pur) else f"{pur:.2%}",
                None if np.isnan(pur) else ("rocket grade" if pur >= game.ROCKET_GRADE else "below spec"),
                delta_color="normal" if (not np.isnan(pur) and pur >= game.ROCKET_GRADE) else "inverse",
                delta_arrow="off")

    left, right = st.columns([1, 1.6])

    with left:
        c = plant.controls
        st.markdown('<div class="panel-title">PLANT CONTROLS</div>', unsafe_allow_html=True)
        new = {}
        t1, t2, t3 = st.columns(3)
        new["plant_on"] = t1.toggle("Plant", c.plant_on, disabled=finished)
        new["lox_pump_on"] = t2.toggle("LOX pump", c.lox_pump_on, disabled=finished)
        new["rp1_pump_on"] = t3.toggle("RP-1 pump", c.rp1_pump_on, disabled=finished)
        with st.expander("Compressor", expanded=True):
            new["air_mdot"] = st.slider("Air flow (kg/s)", 1.0, 10.0, float(c.air_mdot), 0.5, disabled=finished)
            new["pressure_ratio"] = st.slider("Pressure ratio", 2.0, 14.0, float(c.pressure_ratio), 0.1, disabled=finished)
            cc1, cc2 = st.columns(2)
            new["n_stages"] = cc1.number_input("Stages", 1, 4, int(c.n_stages), disabled=finished)
            new["intercool"] = cc2.checkbox("Intercooling", c.intercool, disabled=finished)
        with st.expander("Separator & liquefier", expanded=True):
            new["recovery"] = st.slider("O₂ recovery", 0.4, 0.95, float(c.recovery), 0.05, disabled=finished)
            if locked:
                st.caption(f"Hardware (fixed in missions): compressor η_s {c.eta_compressor:.2f} · "
                           f"separator η_II {c.eta_separator:.2f} · liquefier FOM {c.liquefier_fom:.2f}")
            else:
                new["eta_compressor"] = st.slider("Compressor η_s", 0.6, 0.95, float(c.eta_compressor), 0.01)
                new["eta_separator"] = st.slider("Separator η_II", 0.1, 0.6, float(c.eta_separator), 0.01)
                new["liquefier_fom"] = st.slider("Liquefier FOM", 0.15, 0.6, float(c.liquefier_fom), 0.01)
        with st.expander("Intake air & tanks", expanded=not locked):
            if locked:
                st.caption("Standard day in missions: intake air 300 K, 1.00 atm. Tank heat leaks: "
                           f"storage {plant.cfg.storage_heat_leak/1e3:.1f} kW, rocket "
                           f"{plant.cfg.rocket_heat_leak/1e3:.0f} kW.")
            else:
                new["inlet_T"] = st.slider("Intake air temperature (K)", 270.0, 320.0, float(c.inlet_T), 1.0)
                new["inlet_P"] = st.slider("Intake air pressure (atm)", 0.80, 1.05,
                                           float(c.inlet_P / 101325), 0.01) * 101325
                q_s = st.slider("Storage tank heat leak (kW)", 0.5, 10.0, plant.cfg.storage_heat_leak / 1e3, 0.5)
                q_r = st.slider("Rocket tank heat leak (kW)", 10.0, 100.0, plant.cfg.rocket_heat_leak / 1e3, 5.0)
                m0 = st.slider("Initial LOX in storage (t)", 0.0, 30.0,
                               float(plant.y0[0] + plant.y0[1]) / 1000, 1.0, disabled=plant.t > 0,
                               help="Initial tank condition. Can only be set before the clock starts.")
                if (q_s * 1e3, q_r * 1e3) != (plant.cfg.storage_heat_leak, plant.cfg.rocket_heat_leak):
                    plant.cfg.storage_heat_leak, plant.cfg.rocket_heat_leak = q_s * 1e3, q_r * 1e3
                    st.rerun()
                if plant.t == 0 and abs(m0 * 1000 - (plant.y0[0] + plant.y0[1])) > 1:
                    plant.set_initial_storage(m0 * 1000)
                    st.rerun()
        with st.expander("Ground support pumps"):
            new["lox_pump_mdot"] = st.slider("LOX pump (kg/s)", 5.0, 40.0, float(c.lox_pump_mdot), 1.0, disabled=finished)
            new["rp1_pump_mdot"] = st.slider("RP-1 pump (kg/s)", 2.0, 20.0, float(c.rp1_pump_mdot), 1.0, disabled=finished)
        changed = {k: v for k, v in new.items() if abs(getattr(c, k) - v) > 1e-9}
        if changed:
            plant.set_controls(**changed)
            T_trip = game.over_temperature(plant)
            if T_trip:   # enforce the operating limit: the compressor trips offline
                plant.set_controls(plant_on=False)
                st.session_state.trip = (f"COMPRESSOR TRIP: discharge would reach {T_trip:.0f} K, above the "
                                         f"{game.STAGE_T_LIMIT:.0f} K limit. Plant shut down. Add stages or "
                                         "intercooling, or lower the pressure ratio, then restart.")
            elif changed.get("plant_on"):
                st.session_state.trip = None
            st.rerun()
        if st.session_state.get("trip"):
            st.error(st.session_state.trip)

    with right:
        tabs = st.tabs(["TANKS", "POWER", "WORK", "P & T", "ENERGY BALANCE", "PURITY"])
        t = np.array(plant.history["t"]) / 3600
        Y = np.array(plant.history["y"])
        from loxlab.plant import IDX
        step = max(1, len(t) // 1500)
        t, Y = t[::step], Y[::step]

        def style(fig):
            fig.update_layout(template="plotly_dark", paper_bgcolor="#070b12", plot_bgcolor="#0d1522",
                              height=330, margin=dict(l=50, r=20, t=20, b=40),
                              font=dict(family="JetBrains Mono, monospace", size=11),
                              legend=dict(orientation="h", y=-0.22), xaxis_title="Mission time (h)")
            fig.update_xaxes(gridcolor=COL["grid"]); fig.update_yaxes(gridcolor=COL["grid"])
            return fig

        with tabs[0]:
            fig = go.Figure()
            fig.add_scatter(x=t, y=(Y[:, IDX["store_O2"]] + Y[:, IDX["store_N2"]]) / 1000,
                            name="Storage LOX", line=dict(color=COL["lox"]))
            fig.add_scatter(x=t, y=(Y[:, IDX["rkt_O2"]] + Y[:, IDX["rkt_N2"]]) / 1000,
                            name="Rocket LOX", line=dict(color=COL["rkt"]))
            fig.add_scatter(x=t, y=Y[:, IDX["rkt_RP1"]] / 1000, name="Rocket RP-1",
                            line=dict(color=COL["rp1"]))
            fig.update_yaxes(title="Mass (t)")
            st.plotly_chart(style(fig), width="stretch")
        with tabs[1]:
            log = plant.flow_log[::max(1, len(plant.flow_log) // 1500)]
            fig = go.Figure()
            fig.add_scatter(x=[r["t"] / 3600 for r in log], y=[r["power_total"] / 1e3 for r in log],
                            name="Total power", line=dict(color=COL["comp"], shape="hv"))
            fig.add_scatter(x=[r["t"] / 3600 for r in log], y=[r["production"] * 3600 / 1000 for r in log],
                            name="LOX production (t/h)", yaxis="y2", line=dict(color=COL["lox"], shape="hv"))
            fig.update_layout(yaxis=dict(title="Power (kW)"),
                              yaxis2=dict(title="Production (t/h)", overlaying="y", side="right", showgrid=False))
            st.plotly_chart(style(fig), width="stretch")
        with tabs[2]:
            fig = go.Figure()
            for key, lab, col in (("E_comp", "Compressor", COL["comp"]), ("E_sep", "Separator", COL["sep"]),
                                  ("E_liq", "Liquefier", COL["liq"])):
                fig.add_scatter(x=t, y=Y[:, IDX[key]] / 3.6e9, name=lab, stackgroup="e",
                                line=dict(color=col, width=0.5))
            fig.add_scatter(x=t, y=(Y[:, IDX["E_pump_lox"]] + Y[:, IDX["E_pump_rp1"]]) / 3.6e9,
                            name="Pumps", stackgroup="e", line=dict(color=COL["pump"], width=0.5))
            fig.update_yaxes(title="Cumulative work (MWh)")
            st.plotly_chart(style(fig), width="stretch")
        with tabs[3]:
            log = plant.flow_log[::max(1, len(plant.flow_log) // 1500)]
            tl = [r["t"] / 3600 for r in log]
            fig = go.Figure()
            fig.add_scatter(x=tl, y=[r["T_discharge"] for r in log], name="Compressor peak discharge T",
                            line=dict(color=COL["comp"], shape="hv"))
            fig.add_scatter(x=tl, y=[90.19] * len(tl), name="LOX tanks T (saturated)",
                            line=dict(color=COL["lox"], dash="dash"))
            fig.add_scatter(x=tl, y=[r["P_feed"] / 1e5 for r in log], name="Separator feed P",
                            yaxis="y2", line=dict(color=COL["sep"], shape="hv"))
            fig.add_scatter(x=tl, y=[1.013] * len(tl), name="LOX tanks P (vented)", yaxis="y2",
                            line=dict(color=COL["rp1"], dash="dash"))
            fig.add_hline(y=game.STAGE_T_LIMIT, line=dict(color=COL["err"], dash="dot"),
                          annotation_text="450 K limit", annotation_font_color=COL["err"])
            fig.update_layout(yaxis=dict(title="Temperature (K)", range=[0, 700]),
                              yaxis2=dict(title="Pressure (bar)", overlaying="y", side="right",
                                          showgrid=False, range=[0, 16], tickvals=[0, 4, 8, 12, 16]))
            st.plotly_chart(style(fig), width="stretch")
            st.caption("Tanks are vented and saturated, so their pressure and temperature stay at "
                       "1 atm and 90 K while their mass changes. The plant side changes with your settings.")
        with tabs[4]:
            from loxlab import devices as dv
            s_ = plant.state()
            y0 = plant.y0
            W = {"Compressor work": s_["E_comp"], "Separator work": s_["E_sep"],
                 "Liquefier work": s_["E_liq"], "Pump work": s_["E_pump_lox"] + s_["E_pump_rp1"],
                 "Heat leaking into tanks": s_["Q_leak_store"] + s_["Q_leak_rkt"],
                 "Enthalpy of intake air (vs 300 K)": s_["H_air_in"]}
            H_vap = sum(s_[f"m_boil_{x}"] * dv.vapor_enthalpy(x) for x in ("O2", "N2"))
            dH_liq = sum((s_[f"store_{x}"] + s_[f"rkt_{x}"] - y0[IDX[f"store_{x}"]] - y0[IDX[f"rkt_{x}"]])
                         * dv.liquid_enthalpy(x) for x in ("O2", "N2")) + s_["E_pump_rp1"]
            E_in = sum(W.values())
            rows_ = [("IN", k, v) for k, v in W.items()]
            rows_ += [("OUT", "Heat rejected to ambient", s_["Q_rej"]),
                      ("OUT", "Enthalpy of boiled-off vapor", H_vap),
                      ("STORED", "Change in tank contents' enthalpy", dH_liq)]
            E_out = s_["Q_rej"] + H_vap + dH_liq
            ledger = pd.DataFrame([(a_, b_, f"{v_/3.6e9:,.3f}") for a_, b_, v_ in rows_]
                                  + [("CHECK", "In − (out + stored)", f"{(E_in-E_out)/3.6e9:.2e}")],
                                  columns=["", "Energy ledger since T+0", "MWh"])
            st.dataframe(ledger, hide_index=True, width="stretch", height=390)
            st.caption("Enthalpies are measured from gas at 300 K. LOX in the tanks has negative "
                       "enthalpy: that 'stored cold' is what the liquefier's work bought. Vapor leaving "
                       "at 90 K also carries negative enthalpy out.")
        with tabs[5]:
            from loxlab.plant import mole_purity
            sp = [mole_purity(a, b) for a, b in zip(Y[:, IDX["store_O2"]], Y[:, IDX["store_N2"]])]
            rp = [mole_purity(a, b) for a, b in zip(Y[:, IDX["rkt_O2"]], Y[:, IDX["rkt_N2"]])]
            fig = go.Figure()
            fig.add_scatter(x=t, y=np.array(sp) * 100, name="Storage", line=dict(color=COL["lox"]))
            fig.add_scatter(x=t, y=np.array(rp) * 100, name="Rocket", line=dict(color=COL["rkt"]))
            fig.add_hline(y=99.5, line=dict(color=COL["warn"], dash="dash"),
                          annotation_text="rocket grade 99.5%", annotation_font_color=COL["warn"])
            fig.update_yaxes(title="O₂ mole fraction (%)")
            st.plotly_chart(style(fig), width="stretch")

        # live conservation check (validation shown to the player)
        perf = game.performance(plant)
        st.markdown(
            f'<span class="mono" style="color:#6b7a90;font-size:.75rem">CONSERVATION CHECK · '
            f'mass err {perf["mass_closure"]:.1e} · energy err {perf["energy_closure"]:.1e} '
            f'{"✓" if max(perf["mass_closure"], perf["energy_closure"]) < 1e-6 else "✗"}</span>',
            unsafe_allow_html=True)




dashboard()

with st.expander("MODELING ASSUMPTIONS"):
    st.markdown("""
- **Air** is an ideal gas with constant specific heats (Sonntag Table A.5), 21% O₂ / 79% N₂ (argon lumped with N₂).
- **Compressor:** adiabatic stages, equal pressure ratio and isentropic efficiency; intercoolers and aftercooler return gas to 300 K. KE and PE neglected everywhere.
- **Separator (SSSF):** warm, isothermal black box. Minimum work from the ideal-gas entropy of mixing ÷ 2nd-law efficiency. *Purity vs. feed pressure is an assumed curve for game balance, not separation physics.*
- **Liquefier (SSSF):** minimum work = exergy change from gas at 300 K, 1 atm to saturated liquid, from c_p, T_sat and h_fg only (matches real-fluid CoolProp data within 0.1% for O₂) ÷ figure of merit.
- **Tanks (transient CVs):** vented at 1 atm, well mixed, saturated. Heat leak boils liquid at Q/h_fg; pump work flashes an equal energy's worth of LOX.
- **Pumps (SSSF):** incompressible, W = ṁ·v·ΔP/η. RP-1 is incompressible at 810 kg/m³.
- Hardware is scaled for play: 30 t storage, 20 t rocket LOX, 8.5 t RP-1.
""")


# Mission bookkeeping for single-step mode is handled inside dashboard().
