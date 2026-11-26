"""pytest wrappers around loxlab.validation. Run: python -m pytest -q"""

from loxlab import validation as v


def test_mass_conservation():
    p = v.reference_mission()
    for sp, err in v.mass_balance(p).items():
        assert err < 1e-6, sp


def test_global_energy_conservation():
    assert v.energy_balance(v.reference_mission()) < 1e-6


def test_device_residuals():
    for name, r in v.device_residuals().items():
        assert abs(r) < 1e-6, name


def test_isentropic_compressor():
    assert v.check_compressor() < 1e-9


def test_intercooling_saves_work():
    assert v.check_intercooling_saves_work()[0]


def test_full_separation_work():
    assert v.check_full_separation() < 1e-9


def test_liquefier_matches_real_gas():
    for sp, r in v.check_liquefier_vs_real_gas().items():
        assert r["w_min_err"] < 0.01 and r["q_ext_err"] < 0.01, sp


def test_storage_fill_analytic():
    assert v.check_storage_fill_analytic() < 1e-6


def test_solver_convergence():
    assert v.check_solver_convergence() < 1e-4


def test_off_design_conservation():
    assert v.check_off_design_conservation() < 1e-6
