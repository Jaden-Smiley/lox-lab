"""LOX Lab mission control (Streamlit user interface).

Run:  streamlit run app.py

This file only handles the interface. Physics lives in loxlab/devices.py and
loxlab/plant.py, and game rules live in loxlab/game.py.
"""

import copy
import math
import os
import sys
import uuid
import time

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components


def _forget_old_loxlab():
    """Streamlit reruns the newest app.py but keeps the modules it imported
    before, so after a redeploy loxlab could still be the old code. If any
    loxlab file changed since it was imported, drop the old copy so this run
    imports the new one."""
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loxlab")
    newest = max(os.path.getmtime(os.path.join(folder, f))
                 for f in os.listdir(folder) if f.endswith(".py"))
    pkg = sys.modules.get("loxlab")
    if pkg is None or getattr(pkg, "SOURCE_MTIME", None) != newest:
        for name in [n for n in sys.modules if n == "loxlab" or n.startswith("loxlab.")]:
            del sys.modules[name]


_forget_old_loxlab()

from loxlab import diagram, game  # noqa: E402  (after the check above)
from loxlab.plant import Plant, Config, Controls  # noqa: E402

st.set_page_config(page_title="LOX Lab", page_icon="🚀", layout="wide")

COL = dict(lox="#38bdf8", rkt="#2563eb", rp1="#f59e0b", comp="#a78bfa",
           sep="#34d399", liq="#38bdf8", pump="#f59e0b", ok="#34d399",
           warn="#f59e0b", err="#ef4444", grid="#1f2b3d", text="#c8d3e3")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&display=swap');
.stApp { background:#070b12; }
@keyframes tutpulse { 50% { outline-color: rgba(56,189,248,.25); } }
a.tutjump { color:#38bdf8; text-decoration:none; font-weight:600; }
#plant-controls { scroll-margin-top: 4.5rem; }
h1,h2,h3,h4, .mono, [data-testid="stMetricLabel"], [data-testid="stMetricValue"] {
  font-family:'JetBrains Mono', ui-monospace, monospace !important; letter-spacing:.03em; }
[data-testid="stMetricValue"] { font-size:1.5rem; color:#e2e8f0; }
[data-testid="stMetricLabel"] { color:#7d8aa0; font-size:.85rem; }
[data-testid="stMetric"] { background:#0d1522; border:1px solid #1f2b3d; border-radius:8px; padding:10px 14px; }
/* The row of six readouts wraps onto two lines on narrower screens instead of
   clipping its text (each readout keeps room for its label and number). */
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]) { flex-wrap: wrap; row-gap: .6rem; }
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]) > [data-testid="stColumn"] { min-width: 10.5rem; }
.clock { font-family:'JetBrains Mono',monospace; font-size:2rem; color:#38bdf8; text-align:right; }
.chip { display:inline-block; font-family:'JetBrains Mono',monospace; font-size:.85rem;
        padding:3px 10px; border-radius:999px; border:1px solid; margin-right:6px; }
.panel-title { font-family:'JetBrains Mono',monospace; color:#6b7a90; font-size:.85rem;
               letter-spacing:.12em; margin:2px 0 6px 0; }
.obj { font-family:'JetBrains Mono',monospace; font-size:.95rem; margin:2px 0; }
/* Live updates: don't fade elements while a tick is computing (that fade is the flicker) */
[data-stale="true"], .stale-element { opacity: 1 !important; transition: none !important; }
[data-testid="stStatusWidget"] { visibility: hidden; }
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
    for k in [k for k in st.session_state if str(k).startswith(("ctl_", "cfg_"))]:
        del st.session_state[k]          # controls re-initialise from the new plant


def apply_control(name, scale=1.0):
    """on_change callback: push one widget's value into the plant, enforce limits."""
    plant = st.session_state.plant
    key = f"ctl_{name}"
    if key not in st.session_state:   # a level switch in the same update already reset the controls
        return
    v = st.session_state[key]
    plant.set_controls(**{name: v * scale if scale != 1.0 else v})
    T_trip = game.over_temperature(plant)
    if T_trip:   # enforce the operating limit: the compressor trips offline
        plant.set_controls(plant_on=False)
        st.session_state["ctl_plant_on"] = False
        st.session_state.trip = (f"COMPRESSOR TRIP: discharge would reach {T_trip:.0f} K, above the "
                                 f"{game.STAGE_T_LIMIT:.0f} K limit, so the plant shut down. " + game.TRIP_REASON +
                                 " Fix: add stages with intercooling (each stage then compresses "
                                 "cold air over a smaller ratio) or lower the pressure ratio, then restart.")
    elif name == "plant_on" and v:
        st.session_state.trip = None


def turn_plant_on():
    st.session_state["ctl_plant_on"] = True
    apply_control("plant_on")


def apply_tanks():
    if not all(k in st.session_state for k in ("cfg_q_s", "cfg_q_r", "cfg_m0")):
        return
    plant = st.session_state.plant
    plant.cfg.storage_heat_leak = st.session_state.cfg_q_s * 1e3
    plant.cfg.rocket_heat_leak = st.session_state.cfg_q_r * 1e3
    if plant.t == 0:
        plant.set_initial_storage(st.session_state.cfg_m0 * 1000)


# Saved games: if the browser drops its connection or the page reloads, the
# game is restored from the server (keyed by ?game=... in the URL), paused.
@st.cache_resource
def _saved_games():
    return {}


SAVE_KEYS = ("plant", "result", "scrub", "trip", "mode", "mission",
             "mode_radio", "mission_pick", "warp_speed", "welcomed", "tut")


def save_game():
    sid = st.session_state.get("game_id")
    if not sid:
        return
    snap = {k: st.session_state[k] for k in SAVE_KEYS if k in st.session_state}
    snap.update({k: v for k, v in st.session_state.items() if str(k).startswith(("ctl_", "cfg_"))})
    store = _saved_games()
    store[sid] = snap
    while len(store) > 50:                     # keep the store small
        store.pop(next(iter(store)))


if "plant" not in st.session_state:
    sid = st.query_params.get("game")
    saved = _saved_games().get(sid) if sid else None
    if saved:
        # A copy, under a new id: a link shared from the address bar gives the
        # other person their own game instead of driving the same plant.
        for k, v in copy.deepcopy(saved).items():
            st.session_state[k] = v
        st.session_state.running = False     # resume paused
        sid = uuid.uuid4().hex[:12]
        st.query_params["game"] = sid
    else:
        new_plant()
        st.session_state.mode = "Mission Mode"
        st.session_state.mission = game.MISSIONS[0].key
        sid = uuid.uuid4().hex[:12]
        st.query_params["game"] = sid
    st.session_state.game_id = sid

plant: Plant = st.session_state.plant


def fmt_clock(t):
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    return f"T+ {h:02d}:{m:02d}:{s:02d}"


WARP_S = {"1 min": 60, "5 min": 300, "15 min": 900, "30 min": 1800, "1 h": 3600}
st.session_state.setdefault("warp_speed", "5 min")


def warp_seconds():
    return WARP_S[st.session_state.warp_speed]


# The sim clock lives in its own fragment, so moving the time warp slider reruns
# only this panel. A full-page rerun would pause the clock and redraw everything.
@st.fragment
def sim_clock():
    plant = st.session_state.plant
    st.markdown('<div class="panel-title">SIM CLOCK</div>', unsafe_allow_html=True)
    st.select_slider("Time warp (sim time per tick)", options=list(WARP_S), key="warp_speed")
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
        dt = warp_seconds()
        m = game.MISSION_BY_KEY.get(st.session_state.mission) if st.session_state.mode == "Mission Mode" else None
        if m:   # don't jump past the time limit
            dt = min(dt, max(m.time_limit_h * 3600 - plant.t + 1, 1))
        plant.step(dt)
        st.rerun()


# ---------------------------------------------------------------------------
# Sidebar: main menu
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### 🚀 LOX LAB")
    st.caption("Falcon 9 propellant plant · AME 310 virtual thermo lab")
    # Keyed widgets + callbacks: the widgets keep a stable identity across reruns,
    # so the dropdown never closes or resets under the player's cursor.
    TITLES = {m.title: m.key for m in game.MISSIONS}
    st.session_state.setdefault("mode_radio", st.session_state.mode)
    st.session_state.setdefault("mission_pick", game.MISSION_BY_KEY[st.session_state.mission].title)

    def _on_mode():
        st.session_state.mode = st.session_state.mode_radio
        new_plant()

    def _on_mission():
        st.session_state.mission = TITLES[st.session_state.mission_pick]
        new_plant()

    mode = st.radio("MAIN MENU", ["Mission Mode", "Free Play", "Comparison Mode"],
                    key="mode_radio", on_change=_on_mode)
    if mode == "Mission Mode":
        st.selectbox("MISSION", list(TITLES), key="mission_pick", on_change=_on_mission)

    if mode != "Comparison Mode":
        st.markdown("---")
        sim_clock()
    st.markdown("---")
    if st.button("❓ How to play", width="stretch"):
        st.session_state.welcomed = False
        st.rerun()


# ---------------------------------------------------------------------------
# Welcome pop-up: the bare basics, shown until the player closes it
# ---------------------------------------------------------------------------
@st.dialog("🚀 Welcome to LOX Lab", width="medium", dismissible=False)
def welcome():
    st.markdown("""
You run the plant that makes **liquid oxygen (LOX)** for a Falcon 9. Air goes in on the left of the
drawing, and LOX comes out on the right and goes into the rocket.

1. **Pick a mission** in the sidebar on the left. Start with *01 · First Light*.
2. **Turn the plant on**, then press **▶ RUN** to start the clock.
3. **Move the sliders** under **PLANT CONTROLS** (scroll down, below the drawing) and watch the drawing and readouts change.
4. Stuck? The **NEXT STEP** box always says what to do next.
""")
    st.caption("Open this again any time with ❓ How to play in the sidebar.")
    if st.button("Got it, let's go", type="primary", width="stretch"):
        st.session_state.welcomed = True
        st.rerun()


if not st.session_state.get("welcomed"):
    welcome()

# ---------------------------------------------------------------------------
# Comparison mode
# ---------------------------------------------------------------------------
def case_controls(label, defaults, key):
    st.markdown(f'<div class="panel-title">{label}</div>', unsafe_allow_html=True)
    d = {}
    d["air_mdot"] = st.slider("Air mass flow ṁ (kg/s)", 1.0, 10.0, defaults["air_mdot"], 0.5, key=key + "m")
    d["inlet_T"] = st.slider("Intake air temperature (K)", 270.0, 320.0, defaults["inlet_T"], 1.0, key=key + "T")
    d["inlet_P"] = st.slider("Intake air pressure (atm)", 0.80, 1.05, defaults["inlet_P"] / 101325, 0.01,
                             key=key + "P") * 101325
    d["pressure_ratio"] = st.slider("Pressure ratio P₂/P₁", 2.0, 14.0, defaults["pressure_ratio"], 0.1, key=key + "p")
    d["n_stages"] = st.slider("Compressor stages", 1, 4, defaults["n_stages"], key=key + "n")
    d["intercool"] = st.checkbox("Intercooling", defaults["intercool"], key=key + "i")
    d["recovery"] = st.slider("Oxygen captured", 0.4, 0.95, defaults["recovery"], 0.05, key=key + "r")
    d["eta_compressor"] = st.slider("Compressor isentropic efficiency", 0.6, 0.95, defaults["eta_compressor"], 0.01, key=key + "e")
    d["eta_separator"] = st.slider("Separator efficiency (ideal ÷ actual)", 0.1, 0.6, defaults["eta_separator"], 0.01, key=key + "s")
    d["liquefier_fom"] = st.slider("Liquefier efficiency (ideal ÷ actual)", 0.15, 0.6, defaults["liquefier_fom"], 0.01, key=key + "f")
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
            ("Tank P / T (saturated LOX)", None, "1.01 bar / 90.2 K"),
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
            ("Efficiency (ideal ÷ actual work)", "pad_efficiency", "{:.1%}"),
            ("Boil-off loss", "boiloff_fraction", "{:.2%}"),
            ("Mass conservation error", "mass_closure", "{:.1e}"),
            ("Energy conservation error", "energy_closure", "{:.1e}"),
        ]
        def cell(key_, v, fmt):
            if isinstance(v, float) and math.isnan(v):
                return "not reached in 14 h" if key_ == "time_to_fill_h" else "—"
            return fmt.format(v)

        table = []
        for label, key_, fmt in rows:
            if key_ is None:
                table.append((label, fmt, fmt, "—")); continue
            va, vb = ma[key_], mb[key_]
            if "conservation" in label or any(isinstance(v, float) and math.isnan(v) for v in (va, vb)):
                diff = "—"
            else:
                diff = fmt.format(vb - va) if fmt != "{:,.0f}" else f"{vb - va:+,.0f}"
                if not diff.startswith(("-", "+")):
                    diff = "+" + diff
            table.append((label, cell(key_, va, fmt), cell(key_, vb, fmt), diff))
        df = pd.DataFrame(table, columns=["Metric", "Case A", "Case B", "B − A"])
        st.dataframe(df, hide_index=True, width="stretch")
        for name_, mm in (("A", ma), ("B", mb)):
            if mm["trips"]:
                st.error(f"Case {name_}: a compressor stage reaches {mm['discharge_T']:.0f} K, above the "
                         f"{game.STAGE_T_LIMIT:.0f} K limit. In the game this compressor would trip; it is "
                         "simulated here anyway so you can compare. Add stages or lower the pressure ratio.")
            if not mm["reached"]:
                st.warning(f"Case {name_} couldn't make a full rocket load within 14 h, so its rocket "
                           "was never loaded.")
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
            f.update_layout(paper_bgcolor="#070b12", plot_bgcolor="#0d1522",
                            height=h, margin=dict(l=50, r=20, t=40, b=40),
                            font=dict(family="JetBrains Mono, monospace", size=13, color="#c8d3e3"),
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
    save_game()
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
    status, reason = game.mission_outcome(mission.key, plant)
    if status == "success":
        st.session_state.result = dict(kind="goal", ok=True)
    elif status == "failed":
        st.session_state.result = dict(kind="timeout", ok=False, reason=reason)
    else:
        return False
    st.session_state.running = False
    return True


RUNNING = bool(st.session_state.running and st.session_state.result is None)


# Mission 01 walk-through. With the plant on and the clock still stopped, point the player
# at the air flow and pressure ratio sliders (the drawing and readouts update as they
# drag), then the clock, then the time warp.
TUTORIAL = [
    ("flow", "ctl_air_mdot", True,
     lambda p: p.controls.air_mdot > 5.0,
     "**Make more LOX.** Scroll down to **PLANT CONTROLS** (below the drawing) and raise "
     "**Air mass flow** to about 8 kg/s. The drawing and the Power readout change as you drag."),
    ("pressure", "ctl_pressure_ratio", True,
     lambda p: abs(p.controls.pressure_ratio - 6.0) > 0.05,
     "**Now try Pressure ratio**, just below it. Higher pressure makes purer oxygen, but the "
     "compressor works harder and its stages run hotter. Watch their temperatures on the drawing: "
     "above 450 K the compressor trips."),
    ("warp", "warp_speed", False,
     lambda p: st.session_state.warp_speed != "5 min",
     "**Speed up time.** In the sidebar on the left, drag **Time warp** to *15 min*. "
     "Each tick of the clock then covers 15 minutes of plant time."),
]


def tutorial_step(plant):
    """(tip, widget key to outline, tip is about a plant control) for Mission 01, or None."""
    if (mission is None or mission.key != "first_light" or not plant.controls.plant_on
            or st.session_state.result is not None):
        return None
    done = st.session_state.setdefault("tut", [])
    if "skip" in done:
        return None
    for name, key, jump, is_done, text in TUTORIAL:
        if name in done:
            continue
        if is_done(plant):
            done.append(name)
            continue
        if name == "warp" and plant.t == 0:
            return None            # start the clock first (the usual NEXT STEP hint)
        return text, key, jump
    return None
    done = st.session_state.setdefault("tut", [])
    if "skip" in done:
        return None
    for name, key, jump, is_done, text in TUTORIAL:
        if name in done:
            continue
        if is_done(plant):
            done.append(name)
            continue
        return text, key, jump
    return None


@st.fragment(run_every=1.0 if RUNNING else None)
def dashboard():
    plant = st.session_state.plant
    if st.session_state.running and st.session_state.result is None:
        dt = warp_seconds()
        if mission:   # don't overshoot the time limit by a whole tick
            dt = min(dt, max(mission.time_limit_h * 3600 - plant.t + 1, 1))
        plant.step(dt)
    save_game()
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
    with st.expander("📖 HOW THE PLANT WORKS", expanded=False):
        st.markdown("""
**You run the liquid-oxygen plant at a Falcon 9 launch pad.** The rocket burns LOX (liquid oxygen) with RP-1 (kerosene). Kerosene arrives by truck, but LOX has to be made from air. Make it, store it and load it using as little work as you can.

Follow the diagram left to right. The circled numbers are state points, listed in the THERMO VIEW tab with T, P, h and s.
1. **Compressor** (① → ②): raises the air's pressure, with work in = ṁ(h₂ − h₁). Compressing heats the air, and no stage may exceed 450 K (above that the oil breaks down and the seals fail, so it trips). Coolers bring the air back to 300 K (③). With several stages, the pressure rises in steps and the air is cooled between steps, which takes less total work than one big step.
2. **Separator** (③ → ④ + W): splits the air into oxygen (blue dots) and nitrogen (gray, vented as W). The pellets inside hold nitrogen more strongly at high pressure, so a higher inlet pressure gives purer oxygen. Un-mixing lowers entropy, so by the second law it takes work. More in the THERMO VIEW tab.
3. **Liquefier** (④ → ⑤): a refrigeration cycle that removes h₄ − h₅ ≈ 400 kJ/kg, cooling the oxygen to 90 K and condensing it. It uses the most work.
4. **Tanks** (⑤ → ⑥): storage and the rocket are transient control volumes. Their mass changes, dm/dt = ṁ_in − ṁ_out, and heat leaking in boils LOX away at Q̇/h_fg.

**How to play:** pick a mission in the sidebar, turn the plant on, start the clock, and adjust the controls. Each mission uses one idea from the course. You're graded on efficiency (minimum possible work ÷ work used), boil-off and time.
""")

    with st.container(border=True):
        mc1, mc2 = st.columns([1.35, 1])
        with mc1:
            if mission:
                left_s = max(mission.time_limit_h * 3600 - plant.t, 0)
                st.markdown(f'<div class="panel-title">YOUR MISSION · {fmt_clock(left_s).replace("T+ ", "")} LEFT</div>',
                            unsafe_allow_html=True)
                st.markdown(f"#### {mission.title.split('· ')[-1].title()}")
                if mission.concept:
                    st.markdown(f'<span class="chip" style="color:#38bdf8;border-color:#38bdf8">'
                                f'CONCEPT · {mission.concept}</span>', unsafe_allow_html=True)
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
                tip = tutorial_step(plant)
                st.markdown('<div class="panel-title" style="color:#38bdf8">▶ NEXT STEP</div>', unsafe_allow_html=True)
                if tip:
                    text, key, jump = tip
                    st.info(text)
                    # Outline the control the tip is about, so it's easy to find
                    st.markdown(f"<style>.st-key-{key} {{ outline: 2px solid #38bdf8; outline-offset: 6px; "
                                "border-radius: 6px; animation: tutpulse 1.6s ease-in-out infinite; }</style>",
                                unsafe_allow_html=True)
                    tc1, tc2 = st.columns([1.4, 1], vertical_alignment="center")
                    if jump:
                        tc1.markdown('<a class="tutjump" href="#plant-controls" target="_self">⬇ Jump to the controls</a>',
                                     unsafe_allow_html=True)
                    if (tc2 if jump else tc1).button("Skip tips", key="tut_skip"):
                        st.session_state.tut = ["skip"]
                        st.rerun()
                else:
                    st.info(hint)
                slot = st.empty()   # fixed slot so a stale button never lingers during auto-run
                if tip:
                    slot.empty()        # one thing at a time while a tip is showing
                elif not plant.controls.plant_on and state["store_total"] < 1 and state["rkt_lox_total"] < 1:
                    slot.button("⚡ Turn the plant on", width="stretch", on_click=turn_plant_on)
                elif not st.session_state.running and plant.t == 0:
                    if slot.button("▶ Start the clock", width="stretch"):
                        st.session_state.running = True
                        st.rerun()
                else:
                    slot.empty()
            if mission and mission.launch and not finished:
                checks = game.launch_checks(plant)
                go_ = all(ok for _, ok in checks)
                if go_:
                    st.session_state.scrub = None      # an old scrub no longer applies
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
                st.caption("Efficiency = minimum possible work for the LOX you delivered ÷ "
                           "actual work spent. It penalizes device losses, boil-off and overproduction. "
                           "Press ⟲ RESET to try again.")

    for kind, msg in warns:
        {"error": st.error, "warn": st.warning, "info": st.info}[kind](msg)

    diagram.show(plant, warns, launched=(st.session_state.result or {}).get("kind") == "launch",
                 tripped=bool(st.session_state.trip),
                 go=all(ok for _, ok in game.launch_checks(plant)))

    f = state["flows"]
    m = st.columns(6)
    m[0].metric("Storage LOX (t)", f"{max(state['store_total'], 0)/1000:,.2f}")
    m[1].metric("Rocket LOX (t)", f"{state['rkt_lox_total']/1000:,.2f}",
                f"-{f['boil_rocket']:.2f} kg/s boil-off" if f["boil_rocket"] > 0 else None,
                delta_color="normal", delta_arrow="off")
    m[2].metric("Rocket RP-1 (t)", f"{state['rkt_RP1']/1000:,.2f}")
    if plant.controls.plant_on:
        m[3].metric("Power (kW)", f"{f['power_total']/1e3:,.0f}")
    else:
        from loxlab import states as _sts
        _b = _sts.device_balances(plant)
        _pw = (_b["compressor"]["W"] + _b["separator"]["W"] + _b["liquefier"]["W"]) / 1e3
        m[3].metric("Power (kW)", "0", f"{_pw:,.0f} kW when on", delta_color="off", delta_arrow="off")
    m[4].metric("Energy (MWh)", f"{state['E_total']/3.6e9:.2f}")
    pur = state["store_purity"] if state["store_total"] > 1 else state["product_purity"]
    if np.isnan(pur):   # plant off, empty tank: preview what the settings would give
        pur = game.achievable_purity(plant.controls)
    m[5].metric("O₂ purity", "—" if np.isnan(pur) else f"{pur:.2%}",
                None if np.isnan(pur) else ("rocket grade" if pur >= game.ROCKET_GRADE else "below spec"),
                delta_color="normal" if (not np.isnan(pur) and pur >= game.ROCKET_GRADE) else "inverse",
                delta_arrow="off")

    left, right = st.columns([1, 1.6])

    with left:
        c = plant.controls
        st.markdown('<div class="panel-title" id="plant-controls">PLANT CONTROLS</div>', unsafe_allow_html=True)
        tip = tutorial_step(plant)
        if tip and tip[2]:
            st.info(tip[0])
        elif (mission and mission.key == "first_light" and c.plant_on and plant.t == 0
              and not st.session_state.running and "skip" not in st.session_state.get("tut", [])):
            st.info("**Next:** press **▶ RUN** in the sidebar to start the clock.")
        # Every control is a keyed widget with an on_change callback, so a change is
        # applied before the next redraw. No full-page reload, so a slider keeps
        # focus and never snaps back while you drag it.
        def ctl(widget, label, name, scale=1.0, **kw):
            key = f"ctl_{name}"
            if key not in st.session_state:
                v = getattr(c, name)
                st.session_state[key] = v / scale if scale != 1.0 else v
            return widget(label, key=key, on_change=apply_control, args=(name, scale), **kw)

        t1 = t2 = t3 = st
        ctl(t1.toggle, "Plant", "plant_on", disabled=finished,
            help="Runs the compressor, separator and liquefier.")
        ctl(t2.toggle, "LOX pump", "lox_pump_on", disabled=finished,
            help="Pumps liquid oxygen from the storage tank into the rocket.")
        ctl(t3.toggle, "Kerosene pump", "rp1_pump_on", disabled=finished,
            help="Loads RP-1 kerosene fuel into the rocket. Kerosene doesn't boil off.")
        with st.expander("Compressor", expanded=True):
            ctl(st.slider, "Air mass flow ṁ (kg/s)", "air_mdot", min_value=1.0, max_value=10.0, step=0.5,
                disabled=finished, help="More air means more LOX per hour, and proportionally more work.")
            ctl(st.slider, "Pressure ratio P₂/P₁", "pressure_ratio", min_value=2.0, max_value=14.0, step=0.1,
                disabled=finished, help="Sets the separator inlet pressure P₃ = P₂. The separator's pellets grab more "
                "nitrogen at higher pressure, so the oxygen comes out purer. The cost: more work and "
                "a hotter discharge, T₂s = T₁ (P₂/P₁)^((k−1)/k). Any stage above 450 K trips.")
            cc1, cc2 = st.columns(2)
            ctl(cc1.number_input, "Compressor stages", "n_stages", min_value=1, max_value=4, step=1,
                disabled=finished, help="Number of compression steps. The pressure ratio is split evenly between them.")
            ctl(cc2.checkbox, "Intercooling", "intercool", disabled=finished,
                help="Cools the air back to 300 K at constant pressure between stages, so each "
                "stage starts cold. Less work, lower temperatures.")
            st.caption("**Stages:** the air is compressed in several steps instead of one, and with "
                       "intercooling it is cooled back to 300 K between steps. Same total pressure ratio, "
                       "less work, lower peak temperature.")
            st.caption(f"The compressor is adiabatic but irreversible, with isentropic efficiency "
                       f"η = (h₂s − h₁)/(h₂ − h₁) = {c.eta_compressor:.2f}. It uses {1/c.eta_compressor:.2f}× the "
                       "work of an ideal one, and the extra work shows up as hotter air. "
                       + ("Fixed in missions." if locked else "Adjustable under Advanced."))
        with st.expander("Separator", expanded=True):
            ctl(st.slider, "Oxygen captured (fraction of O₂ in the air)", "recovery", min_value=0.4,
                max_value=0.95, step=0.05, disabled=finished,
                help="Capturing more of the oxygen means less air to compress per kg of LOX. The "
                "separator uses power either way; see THERMO VIEW for why.")
        if locked:
            st.caption(f"Fixed equipment in missions: compressor η = {c.eta_compressor:.2f}; "
                       f"separator and liquefier use {c.eta_separator:.0%} and {c.liquefier_fom:.0%} efficiency, "
                       "meaning actual work = ideal work ÷ efficiency. "
                       "Intake air 300 K, 1 atm.")
        else:
            with st.expander("Advanced (equipment, intake air, tanks)"):
                ctl(st.slider, "Compressor isentropic efficiency η", "eta_compressor", min_value=0.6,
                    max_value=0.95, step=0.01, help="η = (h₂s − h₁)/(h₂ − h₁)")
                ctl(st.slider, "Separator efficiency (ideal ÷ actual work)", "eta_separator",
                    min_value=0.1, max_value=0.6, step=0.01)
                ctl(st.slider, "Liquefier efficiency (ideal ÷ actual work)", "liquefier_fom",
                    min_value=0.15, max_value=0.6, step=0.01)
                ctl(st.slider, "Intake air temperature (K)", "inlet_T", min_value=270.0, max_value=320.0, step=1.0)
                ctl(st.slider, "Intake air pressure (atm)", "inlet_P", scale=101325.0,
                    min_value=0.80, max_value=1.05, step=0.01)
                st.session_state.setdefault("cfg_q_s", plant.cfg.storage_heat_leak / 1e3)
                st.session_state.setdefault("cfg_q_r", plant.cfg.rocket_heat_leak / 1e3)
                st.session_state.setdefault("cfg_m0", float(plant.y0[0] + plant.y0[1]) / 1000)
                st.slider("Heat leak into storage tank (kW)", 0.5, 10.0, step=0.5, key="cfg_q_s", on_change=apply_tanks)
                st.slider("Heat leak into rocket tank (kW)", 10.0, 100.0, step=5.0, key="cfg_q_r", on_change=apply_tanks)
                st.slider("Initial LOX in storage (t)", 0.0, 30.0, step=1.0, key="cfg_m0", on_change=apply_tanks,
                          disabled=plant.t > 0,
                          help="Initial tank condition. Can only be set before the clock starts.")
        with st.expander("Pump flow rates"):
            ctl(st.slider, "LOX pump (kg/s)", "lox_pump_mdot", min_value=5.0, max_value=40.0, step=1.0, disabled=finished)
            ctl(st.slider, "Kerosene pump (kg/s)", "rp1_pump_mdot", min_value=2.0, max_value=20.0, step=1.0, disabled=finished)
        if st.session_state.get("trip"):
            st.error(st.session_state.trip)

    with right:
        tabs = st.tabs(["THERMO VIEW", "T–s DIAGRAM", "TANKS", "P & T vs TIME", "ENERGY BALANCE", "PURITY"])
        t = np.array(plant.history["t"]) / 3600
        Y = np.array(plant.history["y"])
        from loxlab.plant import IDX
        step = max(1, len(t) // 1500)
        t, Y = t[::step], Y[::step]

        def style(fig):
            fig.update_layout(paper_bgcolor="#070b12", plot_bgcolor="#0d1522",
                              height=330, margin=dict(l=50, r=20, t=20, b=40),
                              font=dict(family="JetBrains Mono, monospace", size=13, color="#c8d3e3"),
                              legend=dict(orientation="h", y=-0.22), xaxis_title="Mission time (h)")
            fig.update_xaxes(gridcolor=COL["grid"]); fig.update_yaxes(gridcolor=COL["grid"])
            return fig

        with tabs[0]:
            from loxlab import states as sts
            rows_ = sts.state_table(plant)
            led = sts.device_ledger(plant)
            GREEN, ORANGE = COL["ok"], "#fb923c"
            STREAM = {1: ("air", "#94a3b8"), 2: ("air", "#94a3b8"), 3: ("air", "#94a3b8"),
                      4: ("oxygen", COL["lox"]), 5: ("oxygen", COL["lox"]), 6: ("oxygen", COL["lox"]),
                      "W": ("nitrogen", "#e2e8f0")}
            cell = 'style="padding:3px 8px;border-bottom:1px solid #1f2b3d;text-align:{a}{x}"'
            td = lambda v, a="right", x="": f"<td {cell.format(a=a, x=x)}>{v}</td>"
            th = lambda v, a="right", x="": (f'<th style="padding:3px 8px;text-align:{a};color:#7d8aa0;'
                                             f'font-weight:600;border-bottom:1px solid #334155{x}">{v}</th>')
            chip = lambda txt, col: (f'<span class="chip" style="color:{col};border-color:{col};'
                                     f'margin-right:6px">{txt}</span>')
            st.markdown(chip("■ CONSERVED: in = out", GREEN) + chip("■ GENERATED: S_gen > 0", ORANGE),
                        unsafe_allow_html=True)
            st.markdown('<span style="font-size:15px;color:#7d8aa0">Mass flow ṁ is colored by stream: '
                        '<b style="color:#94a3b8">air</b> · <b style="color:' + COL["lox"] + '">oxygen</b> · '
                        '<b style="color:#e2e8f0">nitrogen</b></span>', unsafe_allow_html=True)

            st.markdown("**State points** (numbers match the circles on the diagram)")
            hdr = "".join(th(h, "left" if h in ("#", "State") else "right")
                          for h in ("#", "State", "T (K)", "P (bar)", "h (kJ/kg)", "s (kJ/kg·K)", "ṁ (kg/s)"))
            body = ""
            for r in rows_:
                _, colr = STREAM[r["n"]]
                body += ("<tr>" + td(r["n"], "left") + td(r["name"], "left") + td(f"{r['T']:.0f}") +
                         td(f"{r['P']/1e5:.2f}") + td(f"{r['h']:.1f}") + td(f"{r['s']:.3f}") +
                         td(f"<b>{r['m']:.2f}</b>", x=f";color:{colr}") + "</tr>")
            st.markdown(f'<table style="width:100%;border-collapse:collapse;font-size:15px">'
                        f'<tr>{hdr}</tr>{body}</table>', unsafe_allow_html=True)
            m1, m4, mW = rows_[0]["m"], rows_[3]["m"], rows_[6]["m"]
            st.markdown(f'<div style="color:{GREEN};font-size:15px;margin-top:6px">Mass is conserved at the '
                        f'separator: ṁ₃ = ṁ₄ + ṁ_W → {m1:.2f} = {m4:.2f} + {mW:.2f} kg/s. Only the oxygen-rich '
                        f'stream (blue) goes on to be liquefied; state 6 is the pump setting.</div>',
                        unsafe_allow_html=True)
            st.caption("Ideal gas, constant c_p (Table A.5). h is set to 301.2 kJ/kg for any gas at 300 K "
                       "(c_p,air × 300 K, close to Table A.7), so h = 301.2 + c_p(T − 300). s is measured "
                       "from 300 K and 1 atm. Only differences in h and s matter, so negative values for the "
                       "liquid are fine. Shown for your current settings, even with the plant off.")

            st.markdown("**Conservation ledger** (every device, as rates)")
            hdr = "".join(th(h, "left" if i < 2 else "right",
                             f";color:{GREEN}" if 2 <= i <= 5 else (f";color:{ORANGE}" if i == 6 else ""))
                          for i, h in enumerate(("Device", "States", "ṁ in (kg/s)", "ṁ out (kg/s)",
                                                 "Energy in (kW)", "Energy out (kW)", "Ṡ_gen (kW/K)")))
            body = ""
            for r in led:
                body += ("<tr>" + td(r["device"], "left") + td(r["path"], "left") +
                         td(f"{r['m_in']:.2f}", x=f";color:{GREEN}") + td(f"{r['m_out']:.2f}", x=f";color:{GREEN}") +
                         td(f"{r['E_in']:,.0f}", x=f";color:{GREEN}") + td(f"{r['E_out']:,.0f}", x=f";color:{GREEN}") +
                         td(f"<b>+{r['S_gen']:.3f}</b>", x=f";color:{ORANGE}") + "</tr>")
            st.markdown(f'<table style="width:100%;border-collapse:collapse;font-size:15px">'
                        f'<tr>{hdr}</tr>{body}</table>', unsafe_allow_html=True)
            st.caption("Energy in = Σṁh (inlets) + Ẇ_in.  Energy out = Σṁh (outlets) + Q̇_out.  "
                       "Ṡ_gen = Σṁs (out) − Σṁs (in) + Q̇_out/T₀, with heat rejected to the surroundings at "
                       "T₀ = 300 K. Mass and energy always balance (green). Entropy does not: every real "
                       "device creates some (orange), and that is the work you pay above the ideal minimum.")
            with st.expander("Where does each device's entropy come from?"):
                for r in led:
                    st.markdown(f"- **{r['device']}** (+{r['S_gen']:.3f} kW/K): {r['note']}. "
                                f"Lost work T₀Ṡ_gen = **{300*r['S_gen']:,.0f} kW**.")

            b = sts.device_balances(plant)
            cb, sb, lb = b["compressor"], b["separator"], b["liquefier"]
            s1 = cb["stage1"]
            T_L = rows_[4]["T"]
            ld = {r["device"]: r for r in led}
            _top = max(led, key=lambda r: r["S_gen"])["device"]
            rank_sep = (", the most of any device" if _top == "Separator"
                        else f", second only to the {_top.lower()}" if
                        sorted(led, key=lambda r: -r["S_gen"])[1]["device"] == "Separator" else "")
            st.markdown(f"""
**Steady-flow energy equation for each device: Q̇ − Ẇ = ṁ (h_out − h_in)**

**Compressor, stage 1 of {cb['n']}** (r = {s1['r']:.2f} per stage). Adiabatic, isentropic efficiency η = {c.eta_compressor:.2f}.
- Ideal exit: T₂s = T₁ r^((k−1)/k) = {s1['T1']:.0f} × {s1['r']:.2f}^0.286 = {s1['T2s']:.0f} K, which takes w_s = h₂s − h₁ = {s1['h2s'] - s1['h1']:.1f} kJ/kg.
- Real exit: T₂ = T₁ + (T₂s − T₁)/η = {s1['T1']:.0f} + {s1['T2s'] - s1['T1']:.1f}/{c.eta_compressor:.2f} = {s1['T2']:.0f} K (limit {game.STAGE_T_LIMIT:.0f} K).
- Real work: w = h₂ − h₁ = {s1['h2']:.1f} − {s1['h1']:.1f} = {s1['w']:.1f} kJ/kg, which is w_s/η. The extra {s1['w'] - (s1['h2s'] - s1['h1']):.1f} kJ/kg is friction and leaves the air {s1['T2'] - s1['T2s']:.0f} K hotter.
- Entropy rises by s₂ − s₁ = {s1['s_gen']:.3f} kJ/kg·K, all of it generated.
- All stages: Ẇ_in = {cb['W']/1e3:,.0f} kW. The coolers reject Q̇ = {cb['Q_out']/1e3:,.0f} kW to bring the air back to 300 K.
- The 450 K limit: {game.TRIP_REASON}

**Separator** (③ → ④ + W) takes Ẇ = {sb['W']/1e3:,.0f} kW and splits the air into an O₂-rich stream and an N₂-rich vent.
- {game.SEPARATOR_PHYSICS} Here it gets air at P₃ = {rows_[2]['P']/1e5:.2f} bar and makes {sb['purity']:.1%} oxygen.
- {game.SEPARATOR_WORK}
- First law: air enters and leaves at 300 K, so Σṁh in = Σṁh out and all {sb['W']/1e3:,.0f} kW leaves as heat, Q̇ = Ẇ.
- Second law: it generates {ld['Separator']['S_gen']:.3f} kW/K{rank_sep}, mostly from venting high-pressure gas to 1 atm.

**Liquefier** (a refrigeration cycle): q_L = h₄ − h₅ = {lb['q_removed']:.0f} kJ/kg removed for w = {lb['w']:,.0f} kJ/kg of work, so COP = q_L/w = {lb['cop']:.2f}.
The Carnot COP between {T_L:.0f} K and 300 K is T_L/(T_H − T_L) = {T_L/(300-T_L):.2f}, an upper bound (the oxygen is cooled from 300 K, not only at {T_L:.0f} K).

**LOX pump** (incompressible liquid): w = vΔP/η, so h rises by {rows_[5]['h'] - rows_[4]['h']:.2f} kJ/kg. That is small because liquid has a tiny specific volume.

**Tanks** (transient): boil-off ṁ = Q̇_leak/h_fg = {plant.cfg.rocket_heat_leak/1e3:.0f} kW ÷ 213 kJ/kg = {plant.cfg.rocket_heat_leak/213.1e3:.2f} kg/s from the rocket tank.
""")
        with tabs[1]:
            from plotly.subplots import make_subplots
            from loxlab import states as sts
            ts = sts.ts_paths(plant)
            fig = make_subplots(rows=1, cols=2, subplot_titles=("Compressor (air)", "Liquefier (oxygen at 1 atm)"))
            for name, pts in ts["isobars"].items():
                fig.add_scatter(x=[p[0] for p in pts], y=[p[1] for p in pts], mode="lines",
                                line=dict(color="#475569", dash="dot", width=1), name=f"isobar {name}",
                                showlegend=False, row=1, col=1)
            for i, ((sa, ta), (sb_, tb)) in enumerate(ts["ideal"]):
                fig.add_scatter(x=[sa, sb_], y=[ta, tb], mode="lines", line=dict(color="#94a3b8", dash="dash"),
                                name="isentropic (ideal)", showlegend=(i == 0), row=1, col=1)
            for i, ((sa, ta), (sb_, tb)) in enumerate(ts["actual"]):
                fig.add_scatter(x=[sa, sb_], y=[ta, tb], mode="lines+markers", line=dict(color=COL["comp"], width=3),
                                name=f"real compressor (η = {plant.controls.eta_compressor:.2f})", showlegend=(i == 0), row=1, col=1)
            for i, pts in enumerate(ts["coolers"]):
                fig.add_scatter(x=[p[0] for p in pts], y=[p[1] for p in pts], mode="lines",
                                line=dict(color=COL["lox"], width=2), name="cooling at constant P",
                                showlegend=(i == 0), row=1, col=1)
            fig.add_hline(y=game.STAGE_T_LIMIT, line=dict(color=COL["err"], dash="dot"), row=1, col=1,
                          annotation_text="450 K trip", annotation_font_color=COL["err"],
                          annotation_position="top left")
            first, last = ts["actual"][0][0], ts["coolers"][-1][-1]
            fig.add_annotation(x=first[0], y=first[1], text="①", showarrow=False, yshift=-14, row=1, col=1)
            fig.add_annotation(x=ts["actual"][-1][1][0], y=ts["actual"][-1][1][1], text="②",
                               showarrow=False, yshift=12, row=1, col=1)
            fig.add_annotation(x=last[0], y=last[1], text="③", showarrow=False, yshift=-14, row=1, col=1)
            fig.add_scatter(x=[p[0] for p in ts["o2_cool"]], y=[p[1] for p in ts["o2_cool"]], mode="lines",
                            line=dict(color=COL["lox"], width=3), name="cool gas to 90 K", legend="legend2", row=1, col=2)
            fig.add_scatter(x=[p[0] for p in ts["o2_condense"]], y=[p[1] for p in ts["o2_condense"]],
                            mode="lines", line=dict(color=COL["rkt"], width=3), name="condense at 90 K", legend="legend2", row=1, col=2)
            fig.add_annotation(x=ts["o2_cool"][0][0], y=ts["o2_cool"][0][1], text="④", showarrow=False,
                               yshift=12, row=1, col=2)
            fig.add_annotation(x=ts["o2_condense"][1][0], y=ts["o2_condense"][1][1], text="⑤",
                               showarrow=False, yshift=-14, row=1, col=2)
            style(fig)
            fig.update_xaxes(title_text="s (kJ/kg·K)")
            fig.update_yaxes(title_text="T (K)", col=1)
            # one legend under each panel, so each key sits under its own plot
            leg = dict(orientation="v", yanchor="top", y=-0.2, xanchor="left", bgcolor="rgba(0,0,0,0)")
            fig.update_layout(height=430, margin=dict(b=120),
                              legend=dict(leg, x=fig.layout.xaxis.domain[0]),
                              legend2=dict(leg, x=fig.layout.xaxis2.domain[0]))
            st.plotly_chart(fig, width="stretch", key="chart_ts")
            st.caption("Left: each stage moves the air to a higher-pressure line (isobar). The dashed line is the "
                       "ideal (isentropic) stage; the real one ends hotter and further right because entropy is "
                       "generated. Intercooling cools the air back to 300 K at constant pressure. Right: the area "
                       "under the curve is the heat removed, and condensing at 90 K covers the most entropy.")
        with tabs[2]:
            fig = go.Figure()
            fig.add_scatter(x=t, y=(Y[:, IDX["store_O2"]] + Y[:, IDX["store_N2"]]) / 1000,
                            name="Storage LOX", line=dict(color=COL["lox"]))
            fig.add_scatter(x=t, y=(Y[:, IDX["rkt_O2"]] + Y[:, IDX["rkt_N2"]]) / 1000,
                            name="Rocket LOX", line=dict(color=COL["rkt"]))
            fig.add_scatter(x=t, y=Y[:, IDX["rkt_RP1"]] / 1000, name="Rocket RP-1",
                            line=dict(color=COL["rp1"]))
            fig.update_yaxes(title="Mass (t)")
            st.plotly_chart(style(fig), width="stretch", key="chart_tanks")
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
            st.plotly_chart(style(fig), width="stretch", key="chart_pt")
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
            st.plotly_chart(style(fig), width="stretch", key="chart_purity")

        # live conservation check (validation shown to the player)
        perf = game.performance(plant)
        st.markdown(
            f'<span class="mono" style="color:#6b7a90;font-size:.85rem">CONSERVATION CHECK · '
            f'mass err {perf["mass_closure"]:.1e} · energy err {perf["energy_closure"]:.1e} '
            f'{"✓" if max(perf["mass_closure"], perf["energy_closure"]) < 1e-6 else "✗"}</span>',
            unsafe_allow_html=True)




dashboard()
save_game()

with st.expander("MODELING ASSUMPTIONS"):
    st.markdown("""
- **Air** is an ideal gas with constant specific heats (Sonntag Table A.5), 21% O₂ / 79% N₂ (argon lumped with N₂).
- **Compressor:** adiabatic stages, equal pressure ratio and isentropic efficiency; intercoolers and aftercooler return gas to 300 K. KE and PE neglected everywhere.
- **Separator (SSSF):** isothermal black box at 300 K. Work = minimum work (from the entropy of mixing of ideal gases) ÷ second-law efficiency. *Purity vs. inlet pressure is an assumed curve for game balance, not a model of the pellets.*
- **Liquefier (SSSF):** work = minimum work ÷ efficiency. The minimum is the reversible work to cool gas from 300 K to saturated liquid at 1 atm, found from c_p, T_sat and h_fg (within 0.1% of real-fluid data for O₂).
- **Tanks (transient CVs):** vented at 1 atm, well mixed, saturated. Heat leak boils liquid at Q/h_fg; the energy a pump adds to the LOX boils off some of it.
- **Pumps (SSSF):** incompressible, W = ṁ·v·ΔP/η. RP-1 is incompressible at 810 kg/m³.
- Hardware is scaled for play: 30 t storage, 20 t rocket LOX, 8.5 t RP-1.
""")


# Mission bookkeeping for single-step mode is handled inside dashboard().
