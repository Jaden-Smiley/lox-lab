"""Drive the Streamlit app headlessly through every mode. Run: python -m pytest -q"""

import os

from streamlit.testing.v1 import AppTest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")


def fresh():
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def button(at, label):
    return next(b for b in at.button if b.label == label)


def toggle(at, label):
    return next(t for t in at.toggle if t.label == label)


def slider(at, label):
    return next(s for s in at.slider if s.label == label)


def tick(at, n=1):
    for _ in range(n):
        button(at, "⏭ Step one tick").click().run()
        assert not at.exception, at.exception


def text(at):
    return " ".join(m.value for m in at.markdown) + " ".join(e.value for e in at.error)


def test_mission_01_completes():
    at = fresh()
    toggle(at, "Plant").set_value(True).run()
    for _ in range(30):
        tick(at)
        if "MISSION COMPLETE" in text(at):
            break
    assert "MISSION COMPLETE" in text(at)


def test_launch_scrub():
    at = fresh()
    at.selectbox[0].set_value("04 · LAUNCH WINDOW").run()
    toggle(at, "Plant").set_value(True).run()
    toggle(at, "Kerosene pump").set_value(True).run()
    tick(at, 2)
    button(at, "🚀 LAUNCH").click().run()
    assert any("SCRUB" in e.value for e in at.error)


def test_launch_go_and_scorecard():
    at = fresh()
    at.selectbox[0].set_value("04 · LAUNCH WINDOW").run()
    plant = at.session_state.plant
    plant.set_controls(plant_on=True, pressure_ratio=10.6, n_stages=3, recovery=0.95,
                       air_mdot=8.0, rp1_pump_on=True)
    plant.step(3.3 * 3600)
    plant.set_controls(plant_on=False, lox_pump_on=True)
    while plant.state()["rkt_lox_total"] < 0.995 * plant.cfg.rocket_lox_capacity:
        plant.step(60)
    at.run()
    button(at, "🚀 LAUNCH").click().run()
    assert not at.exception, at.exception
    assert "LIFTOFF" in text(at)
    assert len(at.dataframe) >= 1      # scorecard shown


def test_compressor_trip_enforces_limit():
    at = fresh()
    at.radio[0].set_value("Free Play").run()
    toggle(at, "Plant").set_value(True).run()
    slider(at, "Pressure ratio P₂/P₁").set_value(14.0).run()      # 2 stages at PR 14 -> ~462 K
    assert not at.session_state.plant.controls.plant_on
    assert any("COMPRESSOR TRIP" in e.value for e in at.error)


def test_free_play_inputs_and_tabs():
    at = fresh()
    at.radio[0].set_value("Free Play").run()
    slider(at, "Initial LOX in storage (t)").set_value(10.0).run()
    slider(at, "Intake air temperature (K)").set_value(315.0).run()
    slider(at, "Intake air pressure (atm)").set_value(0.9).run()
    slider(at, "Heat leak into storage tank (kW)").set_value(5.0).run()
    toggle(at, "Plant").set_value(True).run()
    toggle(at, "LOX pump").set_value(True).run()
    tick(at, 3)
    p = at.session_state.plant
    assert abs(p.y0[0] + p.y0[1] - 10_000) < 1
    assert p.controls.inlet_T == 315.0 and p.cfg.storage_heat_leak == 5000.0
    assert "CONSERVATION CHECK" in text(at) and "✓" in text(at)


def test_comparison_mode():
    at = fresh()
    at.radio[0].set_value("Comparison Mode").run()
    button(at, "▶ RUN COMPARISON").click().run(timeout=120)
    assert not at.exception, at.exception
    df = at.dataframe[0].value
    assert "Separator feed pressure (bar)" in set(df["Metric"])
    assert "Rocket LOX volume (m³)" in set(df["Metric"])


def _run_until(plant, cond, limit_h, dt=300):
    while plant.t < limit_h * 3600 and not cond(plant.state()):
        plant.step(dt)
    return cond(plant.state())


def test_missions_02_and_03_are_winnable():
    from loxlab import game
    from loxlab.plant import Plant, Controls
    # 02 Rocket Grade: 10 t at >= 99.5% within 6 h
    p = Plant(controls=Controls(pressure_ratio=10.6, n_stages=3, recovery=0.95))
    assert _run_until(p, lambda s: s["store_total"] >= 10_000, 6)
    assert all(ok for _, ok in game.objectives("rocket_grade", p))
    # 03 Lean Machine: 10 t at >= 90% on <= 9.0 MWh within 8 h
    p = Plant(controls=Controls(pressure_ratio=5.0, n_stages=3, recovery=0.95))
    assert _run_until(p, lambda s: s["store_total"] >= 10_000, 8)
    assert all(ok for _, ok in game.objectives("lean_machine", p)), game.objectives("lean_machine", p)
    # ...and the default settings should NOT pass it (otherwise it isn't a challenge)
    p = Plant(controls=Controls())
    _run_until(p, lambda s: s["store_total"] >= 10_000, 8)
    assert not all(ok for _, ok in game.objectives("lean_machine", p))


def test_new_player_guidance():
    at = fresh()
    # The welcome pop-up stays until it is closed, and can be reopened
    assert any("Pick a mission" in m.value for m in at.markdown)
    button(at, "Got it, let's go").click().run()
    assert at.session_state.welcomed
    assert not any("Pick a mission" in m.value for m in at.markdown)
    button(at, "❓ How to play").click().run()
    assert any("Pick a mission" in m.value for m in at.markdown)
    button(at, "Got it, let's go").click().run()
    assert any("HOW THE PLANT WORKS" in e.label for e in at.expander)

    # Mission 01 walk-through: plant on, air flow, pressure ratio, clock, time warp
    assert any("Turn the plant on" in i.value for i in at.info)
    button(at, "⚡ Turn the plant on").click().run()
    assert at.session_state.plant.controls.plant_on
    assert any("Air mass flow" in i.value for i in at.info)
    at.slider(key="ctl_air_mdot").set_value(8.0).run()
    assert any("Pressure ratio" in i.value for i in at.info)
    at.slider(key="ctl_pressure_ratio").set_value(8.0).run()
    assert any("Start the clock" in i.value for i in at.info)
    assert any("press **▶ RUN**" in i.value for i in at.info)       # also shown by the controls
    tick(at)
    assert any("Time warp" in i.value for i in at.info)
    at.select_slider[0].set_value("15 min").run()
    assert not at.exception, at.exception
    assert any("collecting in storage" in i.value for i in at.info)


def test_tutorial_can_be_skipped():
    at = fresh()
    button(at, "⚡ Turn the plant on").click().run()
    assert any("Air mass flow" in i.value for i in at.info)
    button(at, "Skip tips").click().run()
    tick(at)
    assert any("collecting in storage" in i.value for i in at.info)



def test_switch_levels_mid_play_and_thermo_tabs():
    at = fresh()
    for lvl in ("02 · ROCKET GRADE", "03 · LEAN MACHINE", "04 · LAUNCH WINDOW", "01 · FIRST LIGHT"):
        toggle(at, "Plant").set_value(True).run()
        tick(at)
        at.selectbox[0].set_value(lvl).run()
        assert not at.exception, at.exception
    assert any(tb.label == "THERMO VIEW" for tb in at.tabs)
    assert any("Steady-flow energy equation" in m.value for m in at.markdown)


def test_time_warp_sets_tick_size():
    at = fresh()
    at.radio[0].set_value("Free Play").run()
    toggle(at, "Plant").set_value(True).run()
    at.select_slider[0].set_value("1 h").run()
    assert not at.exception, at.exception
    tick(at)
    assert abs(at.session_state.plant.t - 3600) < 1
    at.select_slider[0].set_value("1 min").run()
    tick(at)
    assert abs(at.session_state.plant.t - 3660) < 1


def test_progress_survives_a_page_reload():
    at = fresh()
    sid = at.session_state.game_id
    toggle(at, "Plant").set_value(True).run()
    tick(at, 3)
    t_before = at.session_state.plant.t
    assert t_before > 0
    # a brand-new browser session with the same ?game= id picks the game back up
    at2 = AppTest.from_file(APP, default_timeout=60)
    at2.query_params["game"] = sid
    at2.run()
    assert not at2.exception, at2.exception
    assert at2.session_state.plant.t == t_before
    assert at2.session_state.plant.controls.plant_on
    assert at2.session_state.running is False
