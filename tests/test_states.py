"""The Thermo I view must agree with the engine and close its own balances."""

from loxlab import states
from loxlab.plant import Plant, Controls


def _plant(**kw):
    return Plant(controls=Controls(plant_on=True, **kw))


def test_compressor_work_matches_enthalpy_rise():
    p = _plant(n_stages=1, intercool=False)
    t = states.state_table(p)
    b = states.device_balances(p)["compressor"]
    assert abs(b["w"] - (t[1]["h"] - t[0]["h"])) < 1e-9          # w = h2 - h1


def test_separator_balance_closes():
    p = _plant()
    t = {r["n"]: r for r in states.state_table(p)}
    into = t[3]["m"] * t[3]["h"]
    out = t[4]["m"] * t[4]["h"] + t["W"]["m"] * t["W"]["h"]
    assert abs(into - out) < 1e-9 * abs(into)                      # isothermal: no change in H


def test_liquefier_heat_is_enthalpy_drop():
    p = _plant()
    t = {r["n"]: r for r in states.state_table(p)}
    b = states.device_balances(p)["liquefier"]
    assert abs(b["q_removed"] - (t[4]["h"] - t[5]["h"])) < 1e-9   # q = h4 - h5


def test_compression_generates_entropy():
    p = _plant(eta_compressor=0.85)
    assert states.device_balances(p)["compressor"]["stage1"]["s_gen"] > 0
    p = _plant(eta_compressor=1.0)
    # ~1e-4 only because Table A.5 rounds k to 1.400 (c_p/c_v gives 1.4003)
    assert abs(states.device_balances(p)["compressor"]["stage1"]["s_gen"]) < 1e-3


def test_ledger_conserves_mass_and_energy_and_generates_entropy():
    from loxlab.plant import Plant, Controls
    from loxlab import states
    cases = [Controls(), Controls(pressure_ratio=10.6, n_stages=3, recovery=0.95),
             Controls(inlet_T=315.0, inlet_P=0.9 * 101325, n_stages=1, pressure_ratio=4.0,
                      intercool=False)]
    for c in cases:
        for r in states.device_ledger(Plant(controls=c)):
            assert abs(r["m_in"] - r["m_out"]) < 1e-9, r
            assert abs(r["E_in"] - r["E_out"]) < 1e-6 * max(1.0, abs(r["E_in"])), r
            assert r["S_gen"] > 0, r
