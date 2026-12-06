"""Integrated propellant plant: SSSF devices feeding transient tanks.

Flow path
    atmosphere -> compressor -> separator -> liquefier -> LOX storage tank
               -> LOX pump -> rocket LOX tank
    RP-1 farm  -> RP-1 pump -> rocket RP-1 tank

The SSSF devices (compressor, separator, liquefier, pumps) have no storage:
their rates depend only on the current controls. The tanks are transient
control volumes whose mass changes with time:

    dm/dt = sum(mdot_in) - sum(mdot_out) - Q_leak / h_fg

The ODE system is integrated with scipy.integrate.solve_ivp. Besides the tank
masses, the state vector carries running totals of every mass and energy
flow so conservation can be checked at any time (see validation.py).
"""

from dataclasses import dataclass, field, asdict

import numpy as np
from scipy.integrate import solve_ivp

from . import devices as dv
from . import properties as pr


@dataclass
class Controls:
    """Everything the player can change while the plant runs."""
    plant_on: bool = True
    air_mdot: float = 5.0            # kg/s of atmospheric air drawn in
    inlet_T: float = 300.0           # K, intake air temperature (hot/cold day)
    inlet_P: float = 101_325.0       # Pa, intake air pressure (weather/altitude)
    pressure_ratio: float = 6.0
    n_stages: int = 2
    intercool: bool = True
    eta_compressor: float = 0.85
    recovery: float = 0.80           # fraction of feed O2 captured
    eta_separator: float = 0.30      # second-law efficiency
    liquefier_fom: float = 0.35      # figure of merit, W_min / W_actual
    lox_pump_on: bool = False
    lox_pump_mdot: float = 20.0      # kg/s requested
    rp1_pump_on: bool = False
    rp1_pump_mdot: float = 10.0      # kg/s requested


@dataclass
class Config:
    """Fixed pad hardware. Values are scaled for a playable game."""
    storage_capacity: float = 30_000.0    # kg LOX
    rocket_lox_capacity: float = 20_000.0 # kg
    rocket_rp1_capacity: float = 8_500.0  # kg (O/F ~ 2.35 by mass)
    storage_heat_leak: float = 2_000.0    # W, vacuum-jacketed ground tank
    rocket_heat_leak: float = 50_000.0    # W, thin-walled flight tank
    pump_delta_P: float = 3.0e5           # Pa
    eta_pump: float = 0.70
    max_step: float = 30.0                # s, solver max step
    rtol: float = 1e-8
    atol: float = 1e-6


# State vector layout -------------------------------------------------------
NAMES = [
    "store_O2", "store_N2", "rkt_O2", "rkt_N2", "rkt_RP1",
    "E_comp", "E_sep", "E_liq", "E_pump_lox", "E_pump_rp1",
    "Q_rej", "Q_leak_store", "Q_leak_rkt",
    "m_air_in", "m_waste_O2", "m_waste_N2", "m_boil_O2", "m_boil_N2",
    "m_rp1_supplied", "m_made_O2", "m_made_N2",
    "E_min",          # running total of minimum (reversible) work, sep + liq
    "H_air_in",       # enthalpy carried in by intake air, relative to T0
]
IDX = {n: i for i, n in enumerate(NAMES)}
EPS = 1e-6  # kg, "empty" threshold
BAND = 0.005  # fraction of a tank's capacity over which full/empty rules taper in


def _room(m, cap):
    """1 well below capacity, falling linearly to 0 at capacity (and above)."""
    return min(1.0, max(0.0, (cap - m) / (BAND * cap)))


def _stock(m, cap):
    """0 when empty, rising linearly to 1 once the tank holds BAND of its capacity."""
    return min(1.0, max(0.0, m / (BAND * cap)))


def _fractions(mO2, mN2, fallback):
    m = mO2 + mN2
    if m <= EPS:
        return fallback
    return {"O2": mO2 / m, "N2": mN2 / m}


def mole_purity(mO2, mN2):
    """O2 mole fraction of a liquid with these species masses (nan if empty)."""
    if mO2 + mN2 <= EPS:
        return float("nan")
    nO2, nN2 = mO2 / pr.O2["M"], mN2 / pr.N2["M"]
    return nO2 / (nO2 + nN2)


def _hfg_mix(w):
    return sum(w[s] * pr.LIQ[s]["hfg"] for s in w)


class Plant:
    def __init__(self, config=None, controls=None):
        self.cfg = config or Config()
        self.controls = controls or Controls()
        self.t = 0.0
        self.y = np.zeros(len(NAMES))
        self.y0 = self.y.copy()          # for conservation checks
        self.history = {"t": [0.0], "y": [self.y.copy()]}
        self.device_results = {}
        self._update_steady_rates()
        self.flow_log = [dict(t=0.0, **self.rates(0.0, self.y)[1])]

    # -- SSSF part: algebraic, depends only on controls ----------------------
    def _update_steady_rates(self):
        c = self.controls
        if not c.plant_on or c.air_mdot <= 0:
            self.device_results = {}
            self.prod = {"O2": 0.0, "N2": 0.0}
            self.plant_rates = dict(W_comp=0, W_sep=0, W_liq=0, Q_rej=0, W_min=0,
                                    m_air=0, waste_O2=0, waste_N2=0, H_in=0)
            return
        comp = dv.compressor(c.air_mdot, c.pressure_ratio, c.eta_compressor,
                             c.n_stages, c.intercool, aftercool=True,
                             T_in=c.inlet_T, P_in=c.inlet_P)
        sep = dv.separator(c.air_mdot, comp["P_exit"], c.recovery, c.eta_separator)
        liq = dv.liquefier(sep["product"], c.liquefier_fom)
        self.device_results = dict(compressor=comp, separator=sep, liquefier=liq)
        self.prod = dict(sep["product"])
        self.plant_rates = dict(
            W_comp=comp["W_in"], W_sep=sep["W_in"], W_liq=liq["W_in"],
            Q_rej=comp["Q_rej"] + sep["Q_rej"] + liq["Q_rej"],
            W_min=sep["W_min"] + liq["W_min"],
            m_air=c.air_mdot, waste_O2=sep["waste"]["O2"], waste_N2=sep["waste"]["N2"],
            H_in=c.air_mdot * pr.AIR["cp"] * (c.inlet_T - pr.T0))

    def set_initial_storage(self, mass_kg, purity_mol=0.995):
        """Start with LOX already in storage (only before the clock starts)."""
        if self.t > 0:
            raise RuntimeError("initial conditions can only be set at t = 0")
        x = purity_mol
        w_o2 = x * pr.O2["M"] / (x * pr.O2["M"] + (1 - x) * pr.N2["M"])
        self.y[IDX["store_O2"]] = mass_kg * w_o2
        self.y[IDX["store_N2"]] = mass_kg * (1 - w_o2)
        self.y0 = self.y.copy()
        self.history = {"t": [0.0], "y": [self.y.copy()]}
        self.flow_log = [dict(t=0.0, **self.rates(0.0, self.y)[1])]

    def set_controls(self, **changes):
        for k, v in changes.items():
            if not hasattr(self.controls, k):
                raise KeyError(f"unknown control: {k}")
            setattr(self.controls, k, v)
        self._update_steady_rates()

    # -- transient part: tank ODEs ------------------------------------------
    def rates(self, t, y):
        """Return dy/dt plus a dict of instantaneous flows (for display).

        Tank limits taper in over the last BAND of a tank's capacity instead of
        switching at one exact mass. A hard switch lets the level hover a
        rounding error either side of the limit, which stalls the ODE solver.
        Near empty, liquid leaving a tank is a blend of what is in it and what
        is passing straight through, so a few grams of inventory can't carry a
        composition that changes in milliseconds (which would also stall it).
        """
        c, cfg = self.controls, self.cfg
        d = np.zeros_like(y)
        prod_tot = self.prod["O2"] + self.prod["N2"]
        prod_w = (_fractions(self.prod["O2"], self.prod["N2"], {"O2": 1.0, "N2": 0.0}))

        # ---- LOX storage tank: what leaves it ----
        sO2, sN2 = y[IDX["store_O2"]], y[IDX["store_N2"]]
        m_s = sO2 + sN2
        g_s = _stock(m_s, cfg.storage_capacity)
        w_tank = _fractions(sO2, sN2, prod_w)
        w_s = {k: g_s * w_tank[k] + (1.0 - g_s) * prod_w[k] for k in ("O2", "N2")}
        hfg_s = _hfg_mix(w_s)
        boil_s_nom = cfg.storage_heat_leak / hfg_s
        p_req = c.lox_pump_mdot if c.lox_pump_on else 0.0

        # ---- rocket LOX tank ----
        rO2, rN2 = y[IDX["rkt_O2"]], y[IDX["rkt_N2"]]
        m_r = rO2 + rN2
        g_r = _stock(m_r, cfg.rocket_lox_capacity)
        w_rtank = _fractions(rO2, rN2, w_s)
        w_r = {k: g_r * w_rtank[k] + (1.0 - g_r) * w_s[k] for k in ("O2", "N2")}
        hfg_r = _hfg_mix(w_r)
        rho_lox = dv.liquid_mixture_density(w_s)
        # pump work flashes liquid in the vented tank: flash = W / hfg
        k_flash = cfg.pump_delta_P / (rho_lox * cfg.eta_pump * hfg_r)
        boil_r_nom = cfg.rocket_heat_leak / hfg_r
        top_off = boil_r_nom / (1.0 - k_flash)           # pump rate that just replaces losses
        if p_req > top_off:                               # rocket nearly full: ease down to top-off
            p_req = top_off + (p_req - top_off) * _room(m_r, cfg.rocket_lox_capacity)

        # storage nearly empty: outflow eases down to what is arriving
        want = boil_s_nom + p_req
        lo = min(want, prod_tot)
        out_s = lo + (want - lo) * g_s
        f_s = out_s / want if want > 0 else 0.0
        boil_s, p = boil_s_nom * f_s, p_req * f_s
        Q_s = boil_s * hfg_s

        W_pump_lox = dv.pump(p, rho_lox, cfg.pump_delta_P, cfg.eta_pump)["W_in"]
        flash = W_pump_lox / hfg_r
        lo = min(boil_r_nom, max(p - flash, 0.0))         # rocket nearly empty: can't boil more than arrives
        boil_r = lo + (boil_r_nom - lo) * g_r
        Q_r = boil_r * hfg_r

        # ---- storage nearly full: plant throttles down to match outflow ----
        scale = 1.0
        if prod_tot > 0:
            balanced = min(prod_tot, boil_s + p)
            scale = (balanced + (prod_tot - balanced) * _room(m_s, cfg.storage_capacity)) / prod_tot

        # ---- RP-1 ----
        q = (c.rp1_pump_mdot if c.rp1_pump_on else 0.0) * _room(y[IDX["rkt_RP1"]], cfg.rocket_rp1_capacity)
        W_pump_rp1 = dv.pump(q, pr.RP1_RHO, cfg.pump_delta_P, cfg.eta_pump)["W_in"]

        # ---- assemble derivatives ----
        for s in ("O2", "N2"):
            made = self.prod[s] * scale
            out_store = (boil_s + p) * w_s[s]
            out_rkt = (boil_r + flash) * w_r[s]
            d[IDX[f"store_{s}"]] = made - out_store
            d[IDX[f"rkt_{s}"]] = p * w_s[s] - out_rkt
            d[IDX[f"m_boil_{s}"]] = boil_s * w_s[s] + out_rkt
            d[IDX[f"m_made_{s}"]] = made
        d[IDX["rkt_RP1"]] = q
        d[IDX["m_rp1_supplied"]] = q
        pr_ = self.plant_rates
        d[IDX["E_comp"]] = pr_["W_comp"] * scale
        d[IDX["E_sep"]] = pr_["W_sep"] * scale
        d[IDX["E_liq"]] = pr_["W_liq"] * scale
        d[IDX["E_pump_lox"]] = W_pump_lox
        d[IDX["E_pump_rp1"]] = W_pump_rp1
        d[IDX["Q_rej"]] = pr_["Q_rej"] * scale
        d[IDX["E_min"]] = pr_["W_min"] * scale
        d[IDX["Q_leak_store"]] = Q_s
        d[IDX["Q_leak_rkt"]] = Q_r
        d[IDX["m_air_in"]] = pr_["m_air"] * scale
        d[IDX["m_waste_O2"]] = pr_["waste_O2"] * scale
        d[IDX["m_waste_N2"]] = pr_["waste_N2"] * scale
        d[IDX["H_air_in"]] = pr_["H_in"] * scale

        comp = self.device_results.get("compressor")
        flows = dict(production=prod_tot * scale, plant_scale=scale,
                     boil_store=boil_s, boil_rocket=boil_r + flash,
                     lox_pump=p, rp1_pump=q,
                     Q_rej=pr_["Q_rej"] * scale, Q_leak=Q_s + Q_r,
                     T_discharge=max(comp["stage_T_out"]) if comp else float("nan"),
                     P_feed=comp["P_exit"] if comp else float("nan"),
                     power_total=(pr_["W_comp"] + pr_["W_sep"] + pr_["W_liq"]) * scale
                     + W_pump_lox + W_pump_rp1)
        return d, flows

    def _rhs(self, t, y):
        return self.rates(t, y)[0]

    def step(self, dt):
        """Advance the simulation by dt seconds with the current controls."""
        sol = solve_ivp(self._rhs, (self.t, self.t + dt), self.y,
                        method="RK45", rtol=self.cfg.rtol, atol=self.cfg.atol,
                        max_step=self.cfg.max_step)
        if not sol.success:
            raise RuntimeError(sol.message)
        self.t = sol.t[-1]
        self.y = sol.y[:, -1]
        for ti, yi in zip(sol.t[1:], sol.y.T[1:]):
            self.history["t"].append(ti)
            self.history["y"].append(yi.copy())
            self.flow_log.append(dict(t=ti, **self.rates(ti, yi)[1]))
        return self.state()

    # -- reporting ------------------------------------------------------------
    def state(self):
        y = self.y
        s = {n: y[IDX[n]] for n in NAMES}
        s["t"] = self.t
        s["store_total"] = s["store_O2"] + s["store_N2"]
        s["rkt_lox_total"] = s["rkt_O2"] + s["rkt_N2"]
        s["rkt_purity"] = mole_purity(s["rkt_O2"], s["rkt_N2"])
        s["store_purity"] = mole_purity(s["store_O2"], s["store_N2"])
        s["product_purity"] = (self.device_results["separator"]["purity"]
                               if self.device_results else float("nan"))
        s["E_total"] = s["E_comp"] + s["E_sep"] + s["E_liq"] + s["E_pump_lox"] + s["E_pump_rp1"]
        s["flows"] = self.rates(self.t, y)[1]
        return s

    def series(self, name):
        i = IDX[name]
        return np.array(self.history["t"]), np.array([y[i] for y in self.history["y"]])
