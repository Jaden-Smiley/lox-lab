"""Players doing things wrong: the game should never break, stall or mislead.

Each test drives the real app (Streamlit AppTest) through one mistake. Long
stretches of game time are simulated directly on the plant object, as the
other app tests do, then the app is re-run to check what the player sees.
"""

import math
import os

from streamlit.testing.v1 import AppTest

from loxlab import game

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")


def fresh(mode=None, mission=None):
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    if mode:
        at.radio[0].set_value(mode).run()
    if mission:
        at.selectbox[0].set_value(mission).run()
    assert not at.exception, at.exception
    return at


def button(at, label):
    return next(b for b in at.button if b.label == label)


def toggle(at, label):
    return next(t for t in at.toggle if t.label == label)


def slider(at, label):
    return next(s for s in at.slider if s.label == label)


def shown(at):
    parts = [m.value for m in at.markdown] + [e.value for e in at.error] + [w.value for w in at.warning]
    parts += [i.value for i in at.info] + [df.value.to_string() for df in at.dataframe]
    return "\n".join(parts)


def ok(at):
    assert not at.exception, at.exception
    assert " nan" not in f" {shown(at)}", "nan shown to the player"


def load_rocket_to_go(plant):
    plant.set_controls(plant_on=True, pressure_ratio=10.6, n_stages=3, recovery=0.95,
                       air_mdot=8.0, rp1_pump_on=True)
    plant.step(3.3 * 3600)
    plant.set_controls(plant_on=False, lox_pump_on=True)
    while plant.state()["rkt_lox_total"] < 0.995 * plant.cfg.rocket_lox_capacity:
        plant.step(60)


def test_launch_at_t0_scrubs_then_scrub_clears_once_go():
    at = fresh(mission="04 · LAUNCH WINDOW")
    button(at, "🚀 LAUNCH").click().run()                  # nothing loaded
    ok(at)
    assert any(e.value.startswith("SCRUB") for e in at.error)
    load_rocket_to_go(at.session_state.plant)
    at.run()
    ok(at)
    assert not any(e.value.startswith("SCRUB") for e in at.error), "stale scrub shown while GO"
    button(at, "🚀 LAUNCH").click().run()
    ok(at)
    assert at.session_state.result["kind"] == "launch"


def test_overfilling_the_rocket_and_launching_late():
    at = fresh(mission="04 · LAUNCH WINDOW")
    p = at.session_state.plant
    load_rocket_to_go(p)
    p.set_controls(plant_on=True)                           # keep making LOX...
    p.step(3600)                                            # ...with the pump left on for an hour
    s = p.state()
    assert s["rkt_lox_total"] <= p.cfg.rocket_lox_capacity + 1
    assert s["store_total"] > 1000                          # the plant refilled storage meanwhile
    p.set_controls(lox_pump_on=False)
    p.step(1800)                                            # boil below 99% with no top-off
    at.run()
    ok(at)
    button(at, "🚀 LAUNCH").click().run()
    ok(at)
    assert at.session_state.result is None and at.session_state.scrub    # scrubbed, game continues
    p.set_controls(lox_pump_on=True)
    p.step(600)
    at.run()
    button(at, "🚀 LAUNCH").click().run()
    ok(at)
    assert at.session_state.result["kind"] == "launch"


def test_running_out_of_time_with_nothing_made():
    at = fresh()                                            # Mission 01, plant never turned on
    at.session_state.plant.step(at.session_state.plant.t + 3 * 3600 + 5)
    at.run()
    ok(at)
    res = at.session_state.result
    assert res and not res["ok"] and "Time limit" in res["reason"]
    assert "no LOX made" in shown(at)


def test_blowing_the_energy_budget_ends_mission_03_at_once():
    at = fresh(mission="03 · LEAN MACHINE")
    p = at.session_state.plant
    p.set_controls(plant_on=True, pressure_ratio=14.0, n_stages=4, recovery=0.4, air_mdot=10.0)
    while p.state()["E_total"] / 3.6e9 <= game.LEAN_BUDGET_MWH:
        p.step(600)
    assert p.state()["store_total"] < 10_000
    at.run()
    ok(at)
    res = at.session_state.result
    assert res and not res["ok"] and "Energy budget" in res["reason"]


def test_trip_mid_run_then_recover():
    at = fresh(mode="Free Play")
    toggle(at, "Plant").set_value(True).run()
    button(at, "▶ RUN").click().run()
    next(n for n in at.number_input if n.label == "Compressor stages").set_value(1).run()
    slider(at, "Pressure ratio P₂/P₁").set_value(14.0).run()
    ok(at)
    assert not at.session_state.plant.controls.plant_on and at.session_state.trip
    slider(at, "Pressure ratio P₂/P₁").set_value(3.0).run()   # one stage at 3 stays below 450 K
    toggle(at, "Plant").set_value(True).run()
    ok(at)
    assert at.session_state.plant.controls.plant_on and not at.session_state.trip


def test_reset_and_switch_mission_while_running():
    at = fresh()
    button(at, "⚡ Turn the plant on").click().run()
    button(at, "▶ Start the clock").click().run()
    at.run()
    assert at.session_state.plant.t > 0
    button(at, "⟲ RESET").click().run()
    ok(at)
    assert at.session_state.plant.t == 0 and not at.session_state.running
    button(at, "⚡ Turn the plant on").click().run()
    button(at, "▶ Start the clock").click().run()
    at.selectbox[0].set_value("04 · LAUNCH WINDOW").run()
    ok(at)
    assert at.session_state.plant.t == 0 and not at.session_state.running


def test_pumping_from_an_empty_tank_and_filling_storage_to_the_brim():
    at = fresh(mode="Free Play")
    toggle(at, "LOX pump").set_value(True).run()             # nothing in storage
    for _ in range(3):
        button(at, "⏭ Step one tick").click().run()
    ok(at)
    assert at.session_state.plant.state()["rkt_lox_total"] < 1
    at = fresh(mode="Free Play")
    slider(at, "Initial LOX in storage (t)").set_value(30.0).run()
    slider(at, "Pressure ratio P₂/P₁").set_value(10.6).run()
    toggle(at, "Plant").set_value(True).run()
    at.select_slider[0].set_value("1 h").run()
    for _ in range(3):                                      # used to freeze the solver
        button(at, "⏭ Step one tick").click().run()
    ok(at)
    s = at.session_state.plant.state()
    assert abs(s["store_total"] - 30_000) < 2


def test_step_one_tick_stops_at_the_time_limit():
    at = fresh()                                            # Mission 01: 3 h limit
    at.select_slider[0].set_value("1 h").run()
    for _ in range(5):
        b = button(at, "⏭ Step one tick")
        if b.disabled:
            break
        b.click().run()
    ok(at)
    assert at.session_state.plant.t <= 3 * 3600 + 1
    assert at.session_state.result and not at.session_state.result["ok"]


def test_shared_link_gives_a_private_copy():
    at = fresh()
    sid = at.session_state.game_id
    button(at, "⚡ Turn the plant on").click().run()
    button(at, "⏭ Step one tick").click().run()
    other = AppTest.from_file(APP, default_timeout=60)
    other.query_params["game"] = sid                        # someone opens the same link
    other.run()
    assert not other.exception, other.exception
    assert other.session_state.plant.t == at.session_state.plant.t   # they see the game...
    assert other.session_state.plant is not at.session_state.plant  # ...as their own copy
    assert other.session_state.game_id != sid


def test_comparison_with_a_tripping_case_and_a_case_that_never_finishes():
    at = fresh(mode="Comparison Mode")
    by = lambda lab, n: [s for s in at.slider if s.label == lab][n]
    by("Pressure ratio P₂/P₁", 0).set_value(14.0)
    by("Compressor stages", 0).set_value(1)
    by("Air mass flow ṁ (kg/s)", 1).set_value(1.0)
    by("Oxygen captured", 1).set_value(0.4)
    by("Pressure ratio P₂/P₁", 1).set_value(2.0)
    button(at, "▶ RUN COMPARISON").click().run(timeout=180)
    ok(at)
    txt = shown(at)
    assert "would trip" in txt and "not reached in 14 h" in txt
