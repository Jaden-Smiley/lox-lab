"""The plant drawing reflects the plant: one casing per stage, alarms, valves."""

from loxlab import diagram
from loxlab.plant import Plant, Controls


def svg(plant, **kw):
    return "".join(diagram.render_parts(plant, **kw))


def test_one_casing_per_stage():
    for n in (1, 2, 3, 4):
        p = Plant(controls=Controls(plant_on=True, n_stages=n, pressure_ratio=6.0))
        p.step(600)
        out = svg(p)
        assert all(f"stage {i}" in out for i in range(1, n + 1))
        assert f"stage {n + 1}" not in out


def test_alarms_and_valves_follow_state():
    p = Plant(controls=Controls(plant_on=False, pressure_ratio=14.0, n_stages=2))
    out = svg(p, tripped=True)
    assert "COMPRESSOR TRIP" in out and 'class="blink"' in out      # trip lamp flashes
    assert "Air inlet valve: closed" in out                        # plant off: inlet shut
    p = Plant(controls=Controls(plant_on=True))
    p.step(600)
    assert "Air inlet valve: open" in svg(p)
    assert "LIFTOFF" in svg(p, launched=True, go=True)
    assert "LOX fill valve: closed" in svg(p, launched=True)
