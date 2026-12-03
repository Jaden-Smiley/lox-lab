"""Game mechanics: missions, launch checks, scoring and warnings.

Kept separate from the thermodynamic model (devices.py, plant.py) and from the
user interface (app.py). Every score is an engineering quantity: second-law
efficiency of the pad, specific energy, boil-off loss and elapsed time. There
are no arbitrary game points.
"""

from dataclasses import dataclass, asdict
import math

from .plant import Plant, Config, Controls
from . import validation as val

ROCKET_GRADE = 0.995        # minimum O2 mole fraction for flight LOX
STAGE_T_LIMIT = 450.0       # K, assumed compressor discharge limit per stage

# Why the limit exists, in one place so every screen says the same thing.
TRIP_REASON = ("Real air compressors cap discharge temperature at roughly 150 to 200 °C. Hotter "
               "than that, the lubricating oil breaks down into carbon deposits and the seals and "
               "valves wear out, so a temperature switch shuts the machine off. LOX Lab uses "
               "450 K (177 °C).")
SEPARATOR_PHYSICS = (
    "The separator is a bed of zeolite pellets (pressure swing adsorption). Nitrogen molecules "
    "stick to the pellets more than oxygen does, and the higher the pressure, the more nitrogen "
    "sticks. Air pushed through at high pressure leaves the nitrogen behind on the pellets, so "
    "the gas that comes out is mostly oxygen: **higher separator inlet pressure (P₃) gives purer "
    "oxygen**. The bed is then dropped to 1 atm to release the nitrogen as the vent stream (W). "
    "That pressure drop throws away pressure the compressor paid for.")
SEPARATOR_WORK = (
    "Un-mixing takes work. Mixing air is irreversible, so sorting it back into oxygen and "
    "nitrogen lowers the gas's entropy, and by the second law that can't happen for free: "
    "the least work possible is W_min = T₀ × (entropy decrease). A real separator's valves, "
    "blowers and controls use several times that minimum (here, minimum ÷ separator efficiency), "
    "and all of it ends up as heat to the surroundings.")
J_PER_KWH = 3.6e6


@dataclass
class Mission:
    key: str
    title: str
    briefing: str
    time_limit_h: float
    goal_text: list
    launch: bool = False          # mission ends with a launch decision
    concept: str = ""             # the AME 310 idea this mission teaches


MISSIONS = [
    Mission("first_light", "01 · FIRST LIGHT",
            "Turn on the plant and put 5,000 kg of liquid oxygen (LOX) in the storage tank. "
            "Any purity is fine. While it runs, open the THERMO VIEW tab: every device obeys the "
            "steady-flow energy equation, and you can watch h rise in the compressor and fall "
            "by about 400 kJ/kg in the liquefier.",
            3.0, ["Storage ≥ 5,000 kg"],
            concept="Steady-flow energy equation: Q̇ − Ẇ = ṁ (h_out − h_in)"),
    Mission("rocket_grade", "02 · ROCKET GRADE",
            "Rockets need oxygen that is at least 99.5% pure. The separator sorts molecules by "
            "pressing air against pellets that grab nitrogen, and they grab more at higher "
            "pressure, so purity depends on the pressure the compressor delivers. Compressing "
            "harder also heats the air, T₂s = T₁ (P₂/P₁)^((k−1)/k), and a compressor stage "
            "can't run above 450 K (hot oil breaks down and seals fail), so it trips offline. "
            "Make 10,000 kg of 99.5% LOX.",
            6.0, ["Storage ≥ 10,000 kg", "Storage purity ≥ 99.5%"],
            concept="Isentropic compression and isentropic efficiency"),
    Mission("lean_machine", "03 · LEAN MACHINE",
            "Electricity is expensive tonight. Make 10,000 kg of LOX at 90% purity or better "
            "using no more than 9.0 MWh of work. Splitting compression into stages with "
            "intercooling (cooling back to 300 K at constant pressure) brings it closer to "
            "isothermal and cuts the work. Compare the stages on the T–s DIAGRAM tab.",
            8.0, ["Storage ≥ 10,000 kg", "Storage purity ≥ 90%", "Energy ≤ 9.0 MWh"],
            concept="Multistage compression with intercooling"),
    Mission("launch_window", "04 · LAUNCH WINDOW",
            "Falcon 9 is on the pad. Fill its LOX tank with 99.5% oxygen and its kerosene "
            "(RP-1) tank, then launch before T+10 h. Heat leaking into the thin rocket tank "
            "boils LOX away at ṁ = Q̇/h_fg ≈ 0.24 kg/s, so load late, but not too late.",
            10.0, ["Rocket LOX ≥ 99% full", "Rocket kerosene full",
                   "Rocket LOX purity ≥ 99.5%", "Launch before T+10 h"],
            launch=True, concept="Transient mass balance: dm/dt = ṁ_in − ṁ_out"),
]
MISSION_BY_KEY = {m.key: m for m in MISSIONS}


# ---------------------------------------------------------------------------
def objectives(mission_key, plant):
    """List of (description, met?) for the mission's success conditions."""
    s, cfg = plant.state(), plant.cfg
    E_mwh = s["E_total"] / 3.6e9
    if mission_key == "first_light":
        return [("Storage ≥ 5,000 kg", s["store_total"] >= 5000)]
    if mission_key == "rocket_grade":
        return [("Storage ≥ 10,000 kg", s["store_total"] >= 10000),
                ("Storage purity ≥ 99.5%", _ge(s["store_purity"], ROCKET_GRADE))]
    if mission_key == "lean_machine":
        return [("Storage ≥ 10,000 kg", s["store_total"] >= 10000),
                ("Storage purity ≥ 90%", _ge(s["store_purity"], 0.90)),
                (f"Energy ≤ 9.0 MWh (used {E_mwh:.2f})", E_mwh <= 9.0)]
    if mission_key == "launch_window":
        return launch_checks(plant)
    return []


def launch_checks(plant):
    s, cfg = plant.state(), plant.cfg
    return [
        ("Rocket LOX ≥ 99% full",
         s["rkt_lox_total"] >= 0.99 * cfg.rocket_lox_capacity),
        ("Rocket kerosene full", s["rkt_RP1"] >= 0.999 * cfg.rocket_rp1_capacity),
        ("Rocket LOX purity ≥ 99.5%", _ge(s["rkt_purity"], ROCKET_GRADE)),
    ]


def _ge(x, lim):
    return (not math.isnan(x)) and x >= lim


def mission_status(mission_key, plant):
    """'active', 'success' or 'failed' (time ran out)."""
    m = MISSION_BY_KEY[mission_key]
    met = all(ok for _, ok in objectives(mission_key, plant))
    if not m.launch and met:
        return "success"
    if plant.t > m.time_limit_h * 3600:
        return "failed"
    return "active"


# ---------------------------------------------------------------------------
def performance(plant, delivered_kg=None):
    """Engineering performance metrics for the run so far.

    pad efficiency = (useful LOX x average minimum work per kg made) / total work
    Useful LOX is what was delivered (rocket tank for launches, otherwise the
    storage tank). This penalizes device losses, boil-off and overproduction.
    """
    s = plant.state()
    made = s["m_made_O2"] + s["m_made_N2"]
    boiled = s["m_boil_O2"] + s["m_boil_N2"]
    useful = delivered_kg if delivered_kg is not None else s["store_total"]
    e_min_per_kg = s["E_min"] / made if made > 0 else 0.0
    E = s["E_total"]
    mb = val.mass_balance(plant)
    return dict(
        pad_efficiency=(useful * e_min_per_kg / E) if E > 0 else 0.0,
        specific_energy_kwh=(E / J_PER_KWH / useful) if useful > 0 else float("nan"),
        boiloff_fraction=boiled / made if made > 0 else 0.0,
        energy_mwh=E / 3.6e9, made_kg=made, boiled_kg=boiled, useful_kg=useful,
        elapsed_h=plant.t / 3600,
        mass_closure=max(mb.values()) if made > 0 else 0.0,
        energy_closure=val.energy_balance(plant) if E > 0 else 0.0,
    )


def grade(value, thresholds, higher_is_better=True):
    """Map a metric onto A-D using engineering thresholds."""
    letters = "ABC"
    for L, th in zip(letters, thresholds):
        if (value >= th) if higher_is_better else (value <= th):
            return L
    return "D"


def scorecard(plant, delivered_kg=None, time_limit_h=None):
    p = performance(plant, delivered_kg)
    rows = [
        ("Efficiency (ideal work ÷ actual work)", f"{p['pad_efficiency']:.1%}",
         grade(p["pad_efficiency"], (0.22, 0.19, 0.15))),
        ("Specific energy", f"{p['specific_energy_kwh']:.2f} kWh/kg", None),
        ("Boil-off loss", f"{p['boiloff_fraction']:.1%}",
         grade(p["boiloff_fraction"], (0.03, 0.06, 0.10), higher_is_better=False)),
    ]
    if time_limit_h:
        frac = p["elapsed_h"] / time_limit_h
        rows.append(("Time used", f"{p['elapsed_h']:.2f} h of {time_limit_h:.0f} h",
                     grade(frac, (0.6, 0.8, 1.0), higher_is_better=False)))
    return p, rows


# ---------------------------------------------------------------------------
def warnings(plant, purity_matters=True):
    """Operating-limit and physically-invalid-condition warnings."""
    out = []
    s, c, cfg = plant.state(), plant.controls, plant.cfg
    comp = plant.device_results.get("compressor")
    if comp and max(comp["stage_T_out"]) > STAGE_T_LIMIT:
        out.append(("error", f"Compressor discharge {max(comp['stage_T_out']):.0f} K exceeds "
                    f"{STAGE_T_LIMIT:.0f} K limit. Add stages or intercooling."))
    if not math.isnan(s["product_purity"]) and c.inlet_P < 0.95 * 101_325 and c.plant_on:
        out.append(("info", f"Low intake pressure ({c.inlet_P/101_325:.2f} atm) lowers the "
                    "separator feed pressure and therefore purity."))
    f = s["flows"]
    if c.plant_on and f["plant_scale"] < 0.999:
        out.append(("warn", "Storage full: plant throttled to match outflow."))
    if c.lox_pump_on and s["store_total"] < 1.0 and f["lox_pump"] < c.lox_pump_mdot * 0.99:
        out.append(("warn", "LOX pump starved: storage tank empty."))
    if s["rkt_lox_total"] > 1.0 and not c.lox_pump_on:
        out.append(("warn", f"Rocket LOX boiling off at {f['boil_rocket']:.2f} kg/s with no top-off."))
    if purity_matters and c.plant_on and s["product_purity"] < ROCKET_GRADE:
        out.append(("info", f"Product purity {s['product_purity']:.2%} is below rocket grade "
                    f"(needs pressure ratio ≳ 10.25)."))
    return out


# ---------------------------------------------------------------------------
def run_scenario(controls: dict, max_hours=14.0, target_store=None, dt=600.0):
    """Comparison mode: produce until storage holds enough for a full rocket
    load (plus margin), then load LOX and RP-1. Returns plant and metrics."""
    cfg = Config()
    plant = Plant(cfg, Controls(**controls))
    target = target_store or cfg.rocket_lox_capacity * 1.03
    t_store = None
    while plant.t < max_hours * 3600:
        plant.step(dt)
        if plant.state()["store_total"] >= target:
            t_store = plant.t
            break
    comp = plant.device_results.get("compressor")
    sep = plant.device_results.get("separator")
    if t_store is not None:
        plant.set_controls(plant_on=False, lox_pump_on=True, rp1_pump_on=True)
        while plant.state()["rkt_lox_total"] < 0.99 * cfg.rocket_lox_capacity:
            plant.step(60)
            if plant.state()["store_total"] < 1:
                break
    s = plant.state()
    perf = performance(plant, delivered_kg=s["rkt_lox_total"])
    from . import devices as dv
    w = {"O2": s["rkt_O2"], "N2": s["rkt_N2"]}
    m_r = max(s["rkt_lox_total"], 1e-9)
    rho = dv.liquid_mixture_density({k: v / m_r for k, v in w.items()})
    return plant, dict(
        reached=t_store is not None,
        time_to_fill_h=(t_store / 3600) if t_store else float("nan"),
        total_time_h=plant.t / 3600, rocket_lox=s["rkt_lox_total"],
        rocket_lox_volume_m3=s["rkt_lox_total"] / rho,
        purity=s["rkt_purity"],
        feed_pressure_bar=comp["P_exit"] / 1e5 if comp else float("nan"),
        discharge_T=max(comp["stage_T_out"]) if comp else float("nan"),
        product_purity=sep["purity"] if sep else float("nan"),
        W_comp_mwh=s["E_comp"] / 3.6e9, W_sep_mwh=s["E_sep"] / 3.6e9,
        W_liq_mwh=s["E_liq"] / 3.6e9,
        W_pumps_mwh=(s["E_pump_lox"] + s["E_pump_rp1"]) / 3.6e9,
        Q_rej_mwh=s["Q_rej"] / 3.6e9,
        Q_leak_mwh=(s["Q_leak_store"] + s["Q_leak_rkt"]) / 3.6e9, **perf)


def over_temperature(plant):
    """Peak compressor discharge temperature if it exceeds the limit, else None."""
    comp = plant.device_results.get("compressor")
    if plant.controls.plant_on and comp and max(comp["stage_T_out"]) > STAGE_T_LIMIT:
        return max(comp["stage_T_out"])
    return None


# ---------------------------------------------------------------------------
def achievable_purity(controls):
    """Product purity the current settings would give (plant on or off)."""
    from . import devices as dv
    return dv.achievable_purity(controls.inlet_P * controls.pressure_ratio)


def next_step(mission_key, plant, running):
    """One plain-language hint telling a new player what to do next."""
    s, c, cfg = plant.state(), plant.controls, plant.cfg
    f = s["flows"]
    store, rkt = s["store_total"], s["rkt_lox_total"]
    if not c.plant_on and store < 1 and rkt < 1:
        if mission_key in ("rocket_grade", "launch_window") and achievable_purity(c) < ROCKET_GRADE:
            return ("**Set up first:** under Compressor, raise **Pressure ratio** to about 10.3 and set "
                    "**Stages** to 3. Low-purity LOX made now would dilute your tank. Then turn the plant on.")
        if mission_key == "lean_machine" and (c.pressure_ratio > 5.5 or c.n_stages < 3):
            return ("**Set up first:** purity only needs 90%, so lower **Pressure ratio** to about 5, set "
                    "**Stages** to 3 and **Oxygen captured** to 0.95. Then turn the plant on.")
        return "Turn the plant on to start making LOX from air (button below, or the **Plant** switch under Plant Controls)."
    if not running and plant.t == 0:
        return ("Start the clock (button below, or **▶ RUN** in the sidebar). Use the **Time warp** slider to "
                "speed up, or **⏭ Step one tick** for small jumps.")
    if mission_key is None:
        return ("No objectives here. Change one setting at a time and watch the charts: "
                "pressure ratio vs. purity, stages vs. compressor temperature, loading time vs. boil-off.")
    pur = s["product_purity"]
    if mission_key == "first_light":
        return (f"LOX is collecting in storage ({store:,.0f} of 5,000 kg). Raise **Air flow** to make it faster.")
    if mission_key == "rocket_grade":
        if c.plant_on and pur < ROCKET_GRADE:
            return (f"Your oxygen is {pur:.1%} pure; flight needs 99.5%. Raise the **Pressure ratio** to about "
                    "10.3 and use **3 stages** so the compressor stays under 450 K.")
        if store > 1 and s["store_purity"] < ROCKET_GRADE:
            return ("The tank was diluted by early, lower-purity LOX. Keep making rocket-grade LOX "
                    "until the tank's average climbs back over 99.5%.")
        return f"Rocket-grade LOX is flowing. Keep going until storage holds 10,000 kg ({store:,.0f} now)."
    if mission_key == "lean_machine":
        return (f"Energy used: {s['E_total']/3.6e9:.2f} of 9.0 MWh. Purity only needs 90%, so try a lower "
                "**Pressure ratio** (~5), **3 stages** and higher **Oxygen captured**.")
    if mission_key == "launch_window":
        need = cfg.rocket_lox_capacity * 1.03
        if all(ok for _, ok in launch_checks(plant)):
            return "Everything is GO. Press **🚀 LAUNCH** before the tank boils below 99% full."
        if c.plant_on and pur < ROCKET_GRADE:
            return ("First make rocket-grade LOX: raise the **Pressure ratio** to about 10.3 with **3 stages**. "
                    "Switch on the **Kerosene pump** any time; kerosene doesn't boil off.")
        if store + rkt < need and not c.lox_pump_on:
            return (f"Build up at least {need:,.0f} kg of rocket-grade LOX in storage ({store:,.0f} now). "
                    "Don't start loading yet: the rocket's tank boils off 0.24 kg/s.")
        if not c.lox_pump_on:
            return ("Storage has enough. Turn on the **LOX pump**; a full load takes about 17 minutes. "
                    "Use small time steps now.")
        return (f"Loading: rocket LOX tank {rkt / cfg.rocket_lox_capacity:.0%} full. "
                "Launch as soon as every check turns green.")
    return ""
