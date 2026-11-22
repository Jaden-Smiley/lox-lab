"""Fluid properties used by the simulator.

Gas side: ideal gas with constant specific heats (Sonntag, Fundamentals of
Thermodynamics, Table A.5 values at 300 K). Approved modeling assumption for
the AME 310 project.

Cryogenic side: only three numbers are needed for liquid oxygen (saturation
temperature, latent heat, liquid density at 1 atm). They are hardcoded from
NIST / CoolProp reference data, so no property library is loaded at runtime.
"""

# Universal gas constant [J/(mol K)]
R_U = 8.314462

# Dead state (ambient) used for minimum-work (exergy) calculations
T0 = 300.0        # K
P0 = 101_325.0    # Pa

# --- Ideal gases (Sonntag Table A.5) --------------------------------------
# Each entry: molar mass [kg/mol], gas constant R [J/kg K], cp [J/kg K], k [-]
AIR = dict(M=0.028_97, R=287.0, cp=1004.0, k=1.400)
O2 = dict(M=0.031_999, R=259.8, cp=922.0, k=1.393)
N2 = dict(M=0.028_013, R=296.8, cp=1042.0, k=1.400)

# Composition of dry air, simplified to two species (argon lumped into N2)
X_O2_AIR = 0.21
X_N2_AIR = 0.79

# --- Cryogenic liquids at 1 atm (NIST reference data via CoolProp) ---------
# Tsat [K], hfg [J/kg], saturated-liquid density [kg/m^3]
LIQ = {
    "O2": dict(Tsat=90.19, hfg=213.1e3, rho=1141.0),
    "N2": dict(Tsat=77.35, hfg=199.2e3, rho=806.0),
}
# Real-property reference values used ONLY for validation (CoolProp, 1 atm,
# dead state 300 K): minimum liquefaction work and heat removed, J/kg
REF_WMIN_LIQ = {"O2": 635.2e3, "N2": 769.1e3}
REF_QEXT_LIQ = {"O2": 406.1e3, "N2": 433.2e3}

GAS = {"O2": O2, "N2": N2}

# --- RP-1 (kerosene), modeled as incompressible ----------------------------
RP1_RHO = 810.0       # kg/m^3, approximate value at room temperature


def mass_fraction_o2_air():
    """Mass fraction of O2 in dry air (~0.233)."""
    m_o2 = X_O2_AIR * O2["M"]
    m_n2 = X_N2_AIR * N2["M"]
    return m_o2 / (m_o2 + m_n2)


def molar_mass_air():
    """Molar mass of the two-species air model [kg/mol]."""
    return X_O2_AIR * O2["M"] + X_N2_AIR * N2["M"]
