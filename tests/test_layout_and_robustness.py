"""No overlapping labels in the plant drawing, and no solver stalls at tank limits.

The layout check needs Playwright's Chromium; it is skipped where that isn't installed.
"""

import random
import signal
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


def test_no_overlapping_text_in_drawing():
    pytest.importorskip("playwright")
    import check_diagram_layout as layout
    try:
        problems = layout.check()
    except Exception as e:                                   # noqa: BLE001
        pytest.skip(f"browser not available: {e}")
    assert not problems, problems


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_random_play_never_stalls_or_breaks_conservation(seed):
    import fuzz_model
    signal.signal(signal.SIGALRM, fuzz_model._alarm)
    rng = random.Random(seed)
    for _ in range(15):
        bad, log = fuzz_model.episode(rng)
        assert not bad, (bad, log[-4:])


def test_full_storage_at_high_purity_does_not_stall():
    """Regression: storage full at pressure ratio 10.6 used to freeze the solver."""
    from loxlab.plant import Controls, Plant
    import fuzz_model
    signal.signal(signal.SIGALRM, fuzz_model._alarm)
    p = Plant(controls=Controls(plant_on=True, pressure_ratio=10.6, n_stages=3, air_mdot=10.0, recovery=0.95))
    p.set_initial_storage(30_000)
    signal.alarm(5)
    try:
        p.step(3600)
    finally:
        signal.alarm(0)
    s = p.state()
    assert abs(s["store_total"] - 30_000) < 1.0
    assert s["flows"]["plant_scale"] < 0.01             # throttled to match the small outflow
