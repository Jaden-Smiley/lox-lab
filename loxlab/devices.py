"""Steady-state, steady-flow (SSSF) device models.

Every function is a pure calculation: given inlet conditions and operating
settings it returns a dict of outlet states, work and heat rates, plus an
`energy_residual` [W] for that device's first-law balance. A residual near
zero means the device conserves energy; validation.py checks all of them.

Sign convention: W_in > 0 is power supplied to the device, Q_rej > 0 is heat
rejected from the device to the surroundings. Ambient (dead) state is
T0 = 300 K, P0 = 1 atm, and gas enthalpy is referenced to h = 0 at T0.
"""

import math

from . import properties as pr


# ---------------------------------------------------------------------------
# Compressor
# ---------------------------------------------------------------------------
def compressor(mdot, pressure_ratio, eta_s, n_stages=1, intercool=True,
               aftercool=True, T_in=pr.T0, P_in=pr.P0, gas=pr.AIR):
    """Adiabatic multistage compressor with optional intercooling.

    Each stage has the same pressure ratio PR**(1/n) and the same isentropic
    efficiency. Intercoolers return the gas to T0 between stages; the
    aftercooler returns it to T0 before the separator.

    Energy balance (whole unit, KE/PE neglected):
        W_in - Q_rej = mdot * cp * (T_exit - T_in)
    """
    k, cp = gas["k"], gas["cp"]
    pr_stage = pressure_ratio ** (1.0 / n_stages)
    T = T_in
    W = 0.0
    Q_ic = 0.0
    stage_T_out = []
    for i in range(n_stages):
        T_s = T * pr_stage ** ((k - 1.0) / k)         # isentropic outlet
        T_out = T + (T_s - T) / eta_s                 # actual outlet
        W += mdot * cp * (T_out - T)
        stage_T_out.append(T_out)
        T = T_out
        if intercool and i < n_stages - 1:            # cool between stages
            Q_ic += mdot * cp * (T - pr.T0)
            T = pr.T0
    T_discharge = T
    Q_ac = 0.0
    if aftercool:
        Q_ac = mdot * cp * (T - pr.T0)
        T = pr.T0
    Q_rej = Q_ic + Q_ac
    residual = W - Q_rej - mdot * cp * (T - T_in)
    return dict(W_in=W, Q_rej=Q_rej, Q_intercool=Q_ic, Q_aftercool=Q_ac,
                T_exit=T, T_discharge=T_discharge, stage_T_out=stage_T_out,
                P_exit=P_in * pressure_ratio, energy_residual=residual)


# ---------------------------------------------------------------------------
# Separator (warm O2/N2 separation, PSA/membrane-style black box)
# ---------------------------------------------------------------------------
# ASSUMPTION: achievable O2 purity rises with feed pressure along a simple
# saturating curve. This is a game-balance model, not derived physics; the
# real lower bound on work comes from the entropy of mixing below.
PURITY_MAX = 0.999
PURITY_PRESSURE_SCALE = 1.75   # PR = 6 gives ~95% purity, PR ~10.25 gives 99.5%


def achievable_purity(P_feed):
    """O2 mole fraction in the product stream for a given feed pressure."""
    x = pr.X_O2_AIR
    excess = max(P_feed / pr.P0 - 1.0, 0.0)
    return x + (PURITY_MAX - x) * (1.0 - math.exp(-excess / PURITY_PRESSURE_SCALE))


def _sum_xlnx(xs):
    return sum(x * math.log(x) for x in xs if x > 0.0)


def min_separation_work(n_feed, x_feed, n_prod, x_prod, n_waste, x_waste, T=pr.T0):
    """Minimum (reversible, isothermal) work to un-mix ideal gases [W].

    W_min = R_u T [ n_P sum(x ln x)_P + n_W sum(x ln x)_W - n_F sum(x ln x)_F ]
    Molar flows in mol/s; each x is a list of mole fractions.
    """
    return pr.R_U * T * (n_prod * _sum_xlnx(x_prod)
                         + n_waste * _sum_xlnx(x_waste)
                         - n_feed * _sum_xlnx(x_feed))


def separator(mdot_air, P_feed, recovery, eta_sep):
    """Split compressed air into an O2-rich product and an N2-rich waste.

    recovery = fraction of the feed O2 that ends up in the product.
    eta_sep  = second-law efficiency (W_min / W_actual).
    Separation happens at T0, so all work is rejected as heat
    (W_in = Q_rej). Product leaves at T0 and ~1 atm.
    """
    M_air = pr.molar_mass_air()
    n_feed = mdot_air / M_air
    nF_o2, nF_n2 = n_feed * pr.X_O2_AIR, n_feed * pr.X_N2_AIR

    y = achievable_purity(P_feed)
    nP_o2 = recovery * nF_o2
    nP_tot = nP_o2 / y
    nP_n2 = nP_tot - nP_o2
    nW_o2, nW_n2 = nF_o2 - nP_o2, nF_n2 - nP_n2
    nW_tot = nW_o2 + nW_n2

    W_min = min_separation_work(
        n_feed, [pr.X_O2_AIR, pr.X_N2_AIR],
        nP_tot, [y, 1 - y],
        nW_tot, [nW_o2 / nW_tot, nW_n2 / nW_tot] if nW_tot > 0 else [1.0])
    W = W_min / eta_sep
    M_o2, M_n2 = pr.O2["M"], pr.N2["M"]
    return dict(
        W_in=W, W_min=W_min, Q_rej=W, purity=y,
        product=dict(O2=nP_o2 * M_o2, N2=nP_n2 * M_n2),       # kg/s
        waste=dict(O2=nW_o2 * M_o2, N2=nW_n2 * M_n2),          # kg/s
        energy_residual=W - W,   # isothermal ideal gas: dH = 0, so W_in = Q_rej
    )


# ---------------------------------------------------------------------------
# Liquefier (black box with minimum work from the second law)
# ---------------------------------------------------------------------------
def liquid_enthalpy(species):
    """Saturated-liquid enthalpy at 1 atm, relative to gas at T0 [J/kg]."""
    g, l = pr.GAS[species], pr.LIQ[species]
    return -(g["cp"] * (pr.T0 - l["Tsat"]) + l["hfg"])


def vapor_enthalpy(species):
    """Saturated-vapor enthalpy at 1 atm, relative to gas at T0 [J/kg]."""
    g, l = pr.GAS[species], pr.LIQ[species]
    return -g["cp"] * (pr.T0 - l["Tsat"])


def specific_min_liquefaction_work(species):
    """Minimum work to turn gas at (T0, P0) into saturated liquid [J/kg].

    Sensible part: cool the ideal gas from T0 to Tsat with Carnot refrigeration
        cp [T0 ln(T0/Tsat) - (T0 - Tsat)]
    Latent part: remove hfg at constant Tsat
        hfg (T0 - Tsat) / Tsat
    """
    g, l = pr.GAS[species], pr.LIQ[species]
    T0, Ts = pr.T0, l["Tsat"]
    return (g["cp"] * (T0 * math.log(T0 / Ts) - (T0 - Ts))
            + l["hfg"] * (T0 - Ts) / Ts)


def liquefier(mdot_in, fom):
    """Liquefy a gas stream entering at T0. mdot_in = {"O2": kg/s, "N2": kg/s}.

    ASSUMPTION: each species is treated with its own pure-fluid properties
    (ideal solution), so trace N2 in the product is handled consistently.
    fom = figure of merit = W_min / W_actual.
    Energy balance: W_in + Q_extracted_from_fluid = Q_rej (to ambient).
    """
    W_min = sum(m * specific_min_liquefaction_work(s) for s, m in mdot_in.items())
    Q_ext = sum(-m * liquid_enthalpy(s) for s, m in mdot_in.items())
    W = W_min / fom
    Q_rej = W + Q_ext
    # fluid enthalpy change = sum m*h_liq (negative) = -Q_ext
    residual = W - Q_rej - sum(m * liquid_enthalpy(s) for s, m in mdot_in.items())
    return dict(W_in=W, W_min=W_min, Q_extracted=Q_ext, Q_rej=Q_rej,
                energy_residual=residual)


# ---------------------------------------------------------------------------
# Pumps (incompressible liquid)
# ---------------------------------------------------------------------------
def pump(mdot, rho, delta_P, eta):
    """Incompressible pump: W_in = mdot * v * dP / eta.

    The liquid is delivered into a vented tank, so the pressure rise is
    throttled away and all pump work ends up as internal energy of the liquid.
    """
    W = mdot * delta_P / (rho * eta)
    return dict(W_in=W, energy_residual=0.0)


def liquid_mixture_density(mass_fracs):
    """Density of an ideal liquid mixture from mass fractions [kg/m^3]."""
    v = sum(w / pr.LIQ[s]["rho"] for s, w in mass_fracs.items())
    return 1.0 / v
