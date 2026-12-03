"""Thermo I view of the plant: numbered state points and first-law balances.

This module only reads the model (it never changes it). It expresses the plant
the way AME 310 does: states with T, P, h, s and mass flow, and for each device
the steady-flow energy equation  Q̇ − Ẇ = ṁ (h_out − h_in).

Conventions (stated in the app):
  * Ideal gas with constant c_p. Every gas at 300 K has h = 301.2 kJ/kg
    (c_p,air × 300 K, close to Table A.7's 300.5 kJ/kg for air), and
    h = 301.2 + c_p (T − 300). Anchoring all gases at the same 300 K value makes
    the separator's balance exact: un-mixing ideal gases at constant T leaves h
    unchanged.
  * s is measured from the gas at 300 K and 1 atm:
        s = c_p ln(T/300 K) − R ln(P/1 atm)
  * Liquid oxygen at 1 atm: h = 301.2 − c_p (300 − T_sat) − h_fg,
    s = c_p ln(T_sat/300) − h_fg/T_sat. Gas s excludes the entropy of mixing.
"""

import math

import numpy as np

from . import devices as dv
from . import properties as pr

ATM = pr.P0
H_REF = pr.AIR["cp"] * pr.T0          # J/kg, h of any gas stream at 300 K


def _gas_props(fracs):
    """Mass-weighted c_p and R of an O2/N2 gas mixture [J/kg K]."""
    cp = sum(w * pr.GAS[s]["cp"] for s, w in fracs.items())
    R = sum(w * pr.GAS[s]["R"] for s, w in fracs.items())
    return cp, R


def gas_h(T, cp):
    return (H_REF + cp * (T - pr.T0)) / 1e3                 # kJ/kg


def gas_s(T, P, cp, R):
    return (cp * math.log(T / pr.T0) - R * math.log(P / ATM)) / 1e3   # kJ/kg K


def liquid_state(fracs):
    """h, s, T of saturated liquid at 1 atm for an O2/N2 liquid (mass fractions)."""
    h = s = T = 0.0
    for sp, w in fracs.items():
        g, l = pr.GAS[sp], pr.LIQ[sp]
        h += w * (H_REF - g["cp"] * (pr.T0 - l["Tsat"]) - l["hfg"]) / 1e3
        s += w * (g["cp"] * math.log(l["Tsat"] / pr.T0) - l["hfg"] / l["Tsat"]) / 1e3
        T += w * l["Tsat"]
    return h, s, T


def _fracs(d):
    m = sum(d.values())
    return {k: v / m for k, v in d.items()} if m > 0 else {"O2": 1.0, "N2": 0.0}


def state_table(plant):
    """Numbered states along the flow path, as a list of dicts.

    Uses the current settings even when the plant is switched off, so a player
    can see what a setting will do before turning anything on.
    """
    c, cfg = plant.controls, plant.cfg
    comp = dv.compressor(c.air_mdot, c.pressure_ratio, c.eta_compressor, c.n_stages,
                         c.intercool, aftercool=True, T_in=c.inlet_T, P_in=c.inlet_P)
    sep = dv.separator(c.air_mdot, comp["P_exit"], c.recovery, c.eta_separator)
    air = pr.AIR
    P2 = comp["P_exit"]
    prod = sep["product"]
    m_prod = sum(prod.values())
    fp = _fracs(prod)
    cp_p, R_p = _gas_props(fp)
    hL, sL, TL = liquid_state(fp)
    rho = dv.liquid_mixture_density(fp)
    # pumped liquid: pump work raises h by v·ΔP/η (vented tank throttles it back)
    dh_pump = cfg.pump_delta_P / (rho * cfg.eta_pump) / 1e3
    # T ds = dh − v dP: only the pump's friction (dh − v dP) raises the entropy
    ds_pump = (dh_pump - cfg.pump_delta_P / rho / 1e3) / TL
    flow = lambda m: m      # preview flows even with the plant off
    rows = [
        dict(n=1, name="Intake air", phase="gas", T=c.inlet_T, P=c.inlet_P,
             h=gas_h(c.inlet_T, air["cp"]), s=gas_s(c.inlet_T, c.inlet_P, air["cp"], air["R"]),
             m=flow(c.air_mdot)),
        dict(n=2, name=f"Compressor exit (stage {c.n_stages})", phase="gas",
             T=comp["T_discharge"], P=P2, h=gas_h(comp["T_discharge"], air["cp"]),
             s=gas_s(comp["T_discharge"], P2, air["cp"], air["R"]), m=flow(c.air_mdot)),
        dict(n=3, name="Cooled, into separator", phase="gas", T=pr.T0, P=P2,
             h=gas_h(pr.T0, air["cp"]), s=gas_s(pr.T0, P2, air["cp"], air["R"]), m=flow(c.air_mdot)),
        dict(n=4, name=f"O₂-rich gas ({sep['purity']:.1%})", phase="gas", T=pr.T0, P=ATM,
             h=gas_h(pr.T0, cp_p), s=gas_s(pr.T0, ATM, cp_p, R_p), m=flow(m_prod)),
        dict(n=5, name="LOX out of liquefier", phase="sat. liquid", T=TL, P=ATM,
             h=hL, s=sL, m=flow(m_prod)),
        dict(n=6, name="LOX after pump", phase="liquid", T=TL,
             P=ATM + cfg.pump_delta_P, h=hL + dh_pump, s=sL + ds_pump,
             m=c.lox_pump_mdot),   # pump setting
    ]
    waste = sep["waste"]
    fw = _fracs(waste)
    cp_w, R_w = _gas_props(fw)
    rows.append(dict(n="W", name="N₂-rich vent", phase="gas", T=pr.T0, P=ATM,
                     h=gas_h(pr.T0, cp_w), s=gas_s(pr.T0, ATM, cp_w, R_w),
                     m=flow(sum(waste.values()))))
    return rows


def device_balances(plant):
    """First-law balance of each steady-flow device, per kg and as a rate."""
    c, cfg = plant.controls, plant.cfg
    air = pr.AIR
    k, cp = air["k"], air["cp"]
    comp = dv.compressor(c.air_mdot, c.pressure_ratio, c.eta_compressor, c.n_stages,
                         c.intercool, aftercool=True, T_in=c.inlet_T, P_in=c.inlet_P)
    sep = dv.separator(c.air_mdot, comp["P_exit"], c.recovery, c.eta_separator)
    liq = dv.liquefier(sep["product"], c.liquefier_fom)
    m_air = c.air_mdot
    m_prod = sum(sep["product"].values())
    r_stage = c.pressure_ratio ** (1 / c.n_stages)

    # first stage, worked like a textbook example
    T1 = c.inlet_T
    T2s = T1 * r_stage ** ((k - 1) / k)
    T2 = T1 + (T2s - T1) / c.eta_compressor
    s_gen = (cp * math.log(T2 / T1) - air["R"] * math.log(r_stage)) / 1e3
    stage1 = dict(T1=T1, r=r_stage, T2s=T2s, T2=T2, h1=gas_h(T1, cp), h2=gas_h(T2, cp),
                  h2s=gas_h(T2s, cp), w=cp * (T2 - T1) / 1e3, s_gen=s_gen)

    q_removed = liq["Q_extracted"] / m_prod / 1e3 if m_prod else 0.0
    w_liq = liq["W_in"] / m_prod / 1e3 if m_prod else 0.0
    rows = dict(
        compressor=dict(W=comp["W_in"], w=comp["W_in"] / m_air / 1e3, Q_out=comp["Q_rej"],
                        q_out=comp["Q_rej"] / m_air / 1e3, stage1=stage1, n=c.n_stages,
                        intercool=c.intercool, T_max=max(comp["stage_T_out"])),
        separator=dict(W=sep["W_in"], w=sep["W_in"] / m_prod / 1e3 if m_prod else 0.0,
                       purity=sep["purity"], m_prod=m_prod),
        liquefier=dict(W=liq["W_in"], w=w_liq, q_removed=q_removed,
                       cop=q_removed / w_liq if w_liq else 0.0, m=m_prod),
    )
    return rows


def device_ledger(plant):
    """Conservation ledger for each steady-flow device, all as rates.

    Mass and energy are conserved (in = out). Entropy is not: each device
    generates S_gen >= 0. Heat leaves to the surroundings at T0 = 300 K, so
        S_gen = sum(m s)_out − sum(m s)_in + Q_out / T0.
    Energy in  = sum(m h)_in  + W_in
    Energy out = sum(m h)_out + Q_out                       (kW, h in kJ/kg)
    """
    c = plant.controls
    st = {r["n"]: r for r in state_table(plant)}
    air = pr.AIR
    comp = dv.compressor(c.air_mdot, c.pressure_ratio, c.eta_compressor, c.n_stages,
                         c.intercool, aftercool=True, T_in=c.inlet_T, P_in=c.inlet_P)
    sep = dv.separator(c.air_mdot, comp["P_exit"], c.recovery, c.eta_separator)
    liq = dv.liquefier(sep["product"], c.liquefier_fom)
    T0 = pr.T0
    mh = lambda n: st[n]["m"] * st[n]["h"]
    ms = lambda n: st[n]["m"] * st[n]["s"]
    rows = []

    def add(device, ins, outs, W, Q, S_gen, note):
        rows.append(dict(device=device,
                         m_in=sum(st[n]["m"] for n in ins), m_out=sum(st[n]["m"] for n in outs),
                         E_in=sum(mh(n) for n in ins) + W / 1e3,
                         E_out=sum(mh(n) for n in outs) + Q / 1e3,
                         W=W / 1e3, Q=Q / 1e3, S_gen=S_gen, note=note,
                         path=f"{'+'.join(map(str, ins))} → {'+'.join(map(str, outs))}"))

    # compressor + its coolers: 1 → 3
    Q = comp["Q_rej"]
    add("Compressor + coolers", [1], [3], comp["W_in"], Q,
        ms(3) - ms(1) + Q / 1e3 / T0, "friction in the compressor, heat rejected in the coolers")
    # separator: 3 → 4 + W. Table s leaves out the entropy of mixing; un-mixing
    # lowers the streams' entropy by exactly W_min/T0.
    Q = sep["Q_rej"]
    add("Separator", [3], [4, "W"], sep["W_in"], Q,
        ms(4) + ms("W") - ms(3) - sep["W_min"] / 1e3 / T0 + Q / 1e3 / T0,
        "air expands from the bed's high pressure to 1 atm; extra work beyond the minimum")
    # liquefier (a refrigeration cycle): 4 → 5
    Q = liq["Q_rej"]
    add("Liquefier", [4], [5], liq["W_in"], Q,
        ms(5) - ms(4) + Q / 1e3 / T0, "a real refrigeration cycle is not a Carnot cycle")
    # LOX pump: 5 → 6 (adiabatic)
    m6 = st[6]["m"]
    W_p = m6 * (st[6]["h"] - st[5]["h"]) * 1e3
    rows.append(dict(device="LOX pump", m_in=m6, m_out=m6, E_in=m6 * st[5]["h"] + W_p / 1e3,
                     E_out=mh(6), W=W_p / 1e3, Q=0.0, S_gen=m6 * (st[6]["s"] - st[5]["s"]),
                     note="friction in the pump", path="5 → 6"))
    return rows


def ts_paths(plant, n=40):
    """T–s curves for the compressor (air) and the liquefier (oxygen)."""
    c = plant.controls
    air = pr.AIR
    k, cp, R = air["k"], air["cp"], air["R"]
    r = c.pressure_ratio ** (1 / c.n_stages)
    P = c.inlet_P
    T = c.inlet_T
    actual, ideal, coolers = [], [], []
    for i in range(c.n_stages):
        T2s = T * r ** ((k - 1) / k)
        T2 = T + (T2s - T) / c.eta_compressor
        P2 = P * r
        # actual stage drawn as a straight line between end states (irreversible)
        actual.append(((gas_s(T, P, cp, R), T), (gas_s(T2, P2, cp, R), T2)))
        ideal.append(((gas_s(T, P, cp, R), T), (gas_s(T2s, P2, cp, R), T2s)))
        T_after = pr.T0 if (c.intercool or i == c.n_stages - 1) else T2
        Ts = np.linspace(T2, T_after, n)
        coolers.append([(gas_s(t, P2, cp, R), t) for t in Ts])   # constant-pressure cooling
        T, P = T_after, P2
    isobars = {}
    for label, Pi in (("P₁", c.inlet_P), ("P_final", c.inlet_P * c.pressure_ratio)):
        Ts = np.linspace(270, 700, n)
        isobars[label] = [(gas_s(t, Pi, cp, R), t) for t in Ts]

    # oxygen: cool the gas at 1 atm from 300 K to T_sat, then condense
    g, l = pr.GAS["O2"], pr.LIQ["O2"]
    Ts = np.linspace(pr.T0, l["Tsat"], n)
    cool = [((g["cp"] * math.log(t / pr.T0)) / 1e3, t) for t in Ts]
    s_vap = g["cp"] * math.log(l["Tsat"] / pr.T0) / 1e3
    s_liq = s_vap - l["hfg"] / l["Tsat"] / 1e3
    condense = [(s_vap, l["Tsat"]), (s_liq, l["Tsat"])]
    return dict(actual=actual, ideal=ideal, coolers=coolers, isobars=isobars,
                o2_cool=cool, o2_condense=condense, Tsat=l["Tsat"])
