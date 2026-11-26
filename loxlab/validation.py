"""Quantitative validation of the simulator (project section 6).

Three kinds of checks:
  1. Conservation: species mass and total energy close over a full run,
     computed independently from integrated flows and from the final state.
  2. Closed-form / reference comparisons for each device.
  3. Numerical: results don't change when solver tolerances are tightened.

Run `python -m loxlab.validation` to print a validation report.
"""

import math

from . import devices as dv
from . import properties as pr
from .plant import Plant, Config, Controls, IDX


# ---------------------------------------------------------------------------
# 1. Conservation over a run
# ---------------------------------------------------------------------------
def mass_balance(plant):
    """Return {species: relative error} for air in = everything out + stored."""
    s = plant.state()
    y0 = {n: plant.y0[IDX[n]] for n in IDX}
    w_o2 = pr.mass_fraction_o2_air()
    air = s["m_air_in"]
    err = {}
    for sp, frac in (("O2", w_o2), ("N2", 1 - w_o2)):
        into = air * frac + y0[f"store_{sp}"] + y0[f"rkt_{sp}"]   # initial inventory counts
        out = s[f"m_waste_{sp}"] + s[f"m_boil_{sp}"] + s[f"store_{sp}"] + s[f"rkt_{sp}"]
        err[sp] = abs(into - out) / max(into, 1e-12)
    return err


def energy_balance(plant):
    """Global first law for the whole pad over the run.

    Energy in:  all shaft work + heat leaking into the tanks
    Energy out: heat rejected by the plant + enthalpy of vapor boiled off
    Stored:     enthalpy of the liquids now in the tanks (relative to gas at T0)
    Air enters and waste gas leaves at T0, where h = 0.
    Returns the relative imbalance.
    """
    s = plant.state()
    y0 = {n: plant.y0[IDX[n]] for n in IDX}
    E_in = s["E_total"] + s["Q_leak_store"] + s["Q_leak_rkt"] + s["H_air_in"]
    H_vap = sum(s[f"m_boil_{sp}"] * dv.vapor_enthalpy(sp) for sp in ("O2", "N2"))
    H_liq = sum((s[f"store_{sp}"] + s[f"rkt_{sp}"] - y0[f"store_{sp}"] - y0[f"rkt_{sp}"])
                * dv.liquid_enthalpy(sp) for sp in ("O2", "N2"))   # change in stored enthalpy
    H_rp1 = s["E_pump_rp1"]          # pump work stays in the RP-1 as internal energy
    E_out_and_stored = s["Q_rej"] + H_vap + H_liq + H_rp1
    return abs(E_in - E_out_and_stored) / max(abs(E_in), 1e-12)


# ---------------------------------------------------------------------------
# 2. Device checks against closed-form or reference values
# ---------------------------------------------------------------------------
def check_compressor():
    """Single stage, eta = 1: T2/T1 must equal PR^((k-1)/k)."""
    k = pr.AIR["k"]
    r = dv.compressor(1.0, 6.0, 1.0, n_stages=1, aftercool=False)
    expected = pr.T0 * 6.0 ** ((k - 1) / k)
    return abs(r["T_discharge"] - expected) / expected


def check_intercooling_saves_work():
    """Two intercooled stages must need less work than one stage."""
    one = dv.compressor(1.0, 9.0, 0.85, n_stages=1)["W_in"]
    two = dv.compressor(1.0, 9.0, 0.85, n_stages=2, intercool=True)["W_in"]
    return two < one, one, two


def check_full_separation():
    """Perfect split of air: W_min = -R T sum(x ln x) per mole of air."""
    x = [pr.X_O2_AIR, pr.X_N2_AIR]
    expected = -pr.R_U * pr.T0 * sum(xi * math.log(xi) for xi in x)
    got = dv.min_separation_work(1.0, x, 0.21, [1.0], 0.79, [1.0])
    return abs(got - expected) / expected


def check_liquefier_vs_real_gas():
    """Ideal-gas formula vs CoolProp real-fluid exergy, per species."""
    out = {}
    for sp in ("O2", "N2"):
        w = dv.specific_min_liquefaction_work(sp)
        q = -dv.liquid_enthalpy(sp)
        out[sp] = dict(w_min_err=abs(w - pr.REF_WMIN_LIQ[sp]) / pr.REF_WMIN_LIQ[sp],
                       q_ext_err=abs(q - pr.REF_QEXT_LIQ[sp]) / pr.REF_QEXT_LIQ[sp])
    return out


def device_residuals():
    """Each device's own energy-balance residual at default settings [W]."""
    p = Plant()
    return {name: r["energy_residual"] for name, r in p.device_results.items()}


# ---------------------------------------------------------------------------
# 3. Analytic transient and solver convergence
# ---------------------------------------------------------------------------
def check_storage_fill_analytic(hours=2.0):
    """Storage tank with constant inflow and heat leak, nothing pumped out:
    m(t) = (mdot_made - Q_leak / hfg_mix) * t exactly."""
    p = Plant()
    t_end = hours * 3600
    p.step(t_end)
    made = p.prod["O2"] + p.prod["N2"]
    w = {sp: p.prod[sp] / made for sp in ("O2", "N2")}
    hfg = sum(w[sp] * pr.LIQ[sp]["hfg"] for sp in w)
    expected = (made - p.cfg.storage_heat_leak / hfg) * t_end
    return abs(p.state()["store_total"] - expected) / expected


def reference_mission(cfg=None):
    """Produce for 6 h, then load LOX and RP-1. Returns the plant."""
    p = Plant(cfg or Config())
    p.step(6 * 3600)
    p.set_controls(lox_pump_on=True, rp1_pump_on=True)
    p.step(1800)
    return p


def check_off_design_conservation():
    """Hot day, low inlet pressure, LOX already in storage, all pumps running:
    conservation must still close."""
    p = Plant(Config(), Controls(inlet_T=315.0, inlet_P=0.9 * pr.P0, pressure_ratio=11.0,
                                 n_stages=3, lox_pump_on=True, rp1_pump_on=True))
    p.set_initial_storage(8000.0)
    p.step(2 * 3600)
    return max(max(mass_balance(p).values()), energy_balance(p))


def check_solver_convergence():
    """Tighten rtol 100x and halve max_step: final rocket LOX must not move."""
    a = reference_mission(Config(rtol=1e-6, max_step=30))
    b = reference_mission(Config(rtol=1e-8, max_step=15))
    ma, mb = a.state()["rkt_lox_total"], b.state()["rkt_lox_total"]
    return abs(ma - mb) / mb


# ---------------------------------------------------------------------------
def report():
    lines = []
    ok = lambda e, tol: "PASS" if e < tol else "FAIL"
    p = reference_mission()
    for sp, e in mass_balance(p).items():
        lines.append(f"{ok(e,1e-6)}  mass balance {sp:<3}            rel err {e:.2e}")
    e = energy_balance(p)
    lines.append(f"{ok(e,1e-6)}  global energy balance        rel err {e:.2e}")
    for name, r in device_residuals().items():
        lines.append(f"{ok(abs(r),1e-6)}  {name:<11} energy residual  {r:.2e} W")
    e = check_compressor()
    lines.append(f"{ok(e,1e-9)}  isentropic compressor T2/T1  rel err {e:.2e}")
    better, one, two = check_intercooling_saves_work()
    lines.append(f"{'PASS' if better else 'FAIL'}  intercooling saves work      "
                 f"{one/1e3:.1f} -> {two/1e3:.1f} kW per kg/s")
    e = check_full_separation()
    lines.append(f"{ok(e,1e-9)}  full-separation W_min        rel err {e:.2e}")
    for sp, r in check_liquefier_vs_real_gas().items():
        lines.append(f"{ok(r['w_min_err'],0.01)}  {sp} liquefaction w_min vs CoolProp  "
                     f"rel err {r['w_min_err']:.2%}")
        lines.append(f"{ok(r['q_ext_err'],0.01)}  {sp} heat removed vs CoolProp       "
                     f"rel err {r['q_ext_err']:.2%}")
    e = check_storage_fill_analytic()
    lines.append(f"{ok(e,1e-6)}  storage fill vs analytic     rel err {e:.2e}")
    e = check_off_design_conservation()
    lines.append(f"{ok(e,1e-6)}  off-design run (hot day, preloaded) rel err {e:.2e}")
    e = check_solver_convergence()
    lines.append(f"{ok(e,1e-4)}  solver tolerance convergence rel diff {e:.2e}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(report())
