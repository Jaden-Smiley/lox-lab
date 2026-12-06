"""Stress-test the plant model with random play.

Each episode starts from a random initial storage level and applies random
control changes and random time jumps (1 s to 1 h), the way a player poking at
sliders and the time warp would. After every step it checks:

  * the step finished within a time budget (no solver stall)
  * no NaN/inf in the state
  * tank masses stay within [0, capacity] (small tolerance)
  * species mass and total energy still close (validation.mass/energy_balance)

Run:  python tools/fuzz_model.py [episodes] [seed]
"""

import math
import random
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from loxlab import validation                       # noqa: E402
from loxlab.plant import Controls, Plant            # noqa: E402

STEP_BUDGET_S = 3.0


class Stall(Exception):
    pass


def _alarm(*_):
    raise Stall()


def random_controls(rng):
    """A random change to one or more controls, including extremes."""
    pick = lambda lo, hi: rng.choice([lo, hi, rng.uniform(lo, hi)])
    options = {
        "plant_on": lambda: rng.random() < 0.7,
        "air_mdot": lambda: pick(1.0, 10.0),
        "inlet_T": lambda: pick(270.0, 320.0),
        "inlet_P": lambda: pick(0.8, 1.05) * 101_325,
        "pressure_ratio": lambda: pick(2.0, 14.0),
        "n_stages": lambda: rng.randint(1, 4),
        "intercool": lambda: rng.random() < 0.7,
        "eta_compressor": lambda: pick(0.6, 0.95),
        "recovery": lambda: pick(0.4, 0.95),
        "eta_separator": lambda: pick(0.1, 0.6),
        "liquefier_fom": lambda: pick(0.15, 0.6),
        "lox_pump_on": lambda: rng.random() < 0.5,
        "lox_pump_mdot": lambda: pick(5.0, 40.0),
        "rp1_pump_on": lambda: rng.random() < 0.5,
        "rp1_pump_mdot": lambda: pick(2.0, 20.0),
    }
    keys = rng.sample(list(options), rng.randint(1, 4))
    return {k: options[k]() for k in keys}


def check(p, tag):
    s = p.state()
    cfg = p.cfg
    bad = []
    for k in ("store_O2", "store_N2", "rkt_O2", "rkt_N2", "rkt_RP1", "E_comp", "E_liq", "t"):
        if not math.isfinite(s[k]):
            bad.append(f"{k} not finite")
    tol = 1.0   # kg
    if s["store_total"] < -tol or s["store_total"] > cfg.storage_capacity + tol:
        bad.append(f"storage {s['store_total']:.3f} kg out of range")
    if s["rkt_lox_total"] < -tol or s["rkt_lox_total"] > cfg.rocket_lox_capacity + tol:
        bad.append(f"rocket LOX {s['rkt_lox_total']:.3f} kg out of range")
    if s["rkt_RP1"] < -tol or s["rkt_RP1"] > cfg.rocket_rp1_capacity + tol:
        bad.append(f"rocket RP-1 {s['rkt_RP1']:.3f} kg out of range")
    mb = validation.mass_balance(p)
    eb = validation.energy_balance(p)
    if max(mb.values()) > 1e-6:
        bad.append(f"mass balance {mb}")
    if eb > 1e-6:
        bad.append(f"energy balance {eb:.2e}")
    return [f"{tag}: {b}" for b in bad]


def episode(rng, n_steps=25):
    p = Plant(controls=Controls(**random_controls(rng)))
    start = rng.choice([0.0, 0.0, rng.uniform(0, 30_000), 30_000.0, 29_990.0, 5.0])
    p.set_initial_storage(start)
    log = [f"start storage {start:.0f} kg, controls {p.controls}"]
    for i in range(n_steps):
        ch = random_controls(rng)
        p.set_controls(**ch)
        dt = rng.choice([1.0, 30.0, 60.0, 300.0, 900.0, 1800.0, 3600.0])
        log.append(f"step {i}: {ch} dt={dt}")
        signal.alarm(int(STEP_BUDGET_S) + 1)
        t0 = time.time()
        try:
            p.step(dt)
        except Stall:
            return [f"STALL at step {i} (>{STEP_BUDGET_S}s)"], log
        except Exception as e:                       # noqa: BLE001
            return [f"EXCEPTION at step {i}: {type(e).__name__}: {e}"], log
        finally:
            signal.alarm(0)
        if time.time() - t0 > STEP_BUDGET_S:
            return [f"SLOW step {i}: {time.time() - t0:.1f}s"], log
        bad = check(p, f"step {i}")
        if bad:
            return bad, log
    return [], log


def main(n=200, seed=1):
    signal.signal(signal.SIGALRM, _alarm)
    rng = random.Random(seed)
    failures = 0
    t0 = time.time()
    for e in range(n):
        bad, log = episode(rng)
        if bad:
            failures += 1
            print(f"\n== episode {e} FAILED: {bad}")
            for line in log[-6:]:
                print("   ", line)
    print(f"\n{n} episodes, {failures} failed, {time.time() - t0:.0f}s")
    return failures


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    sys.exit(1 if main(n, seed) else 0)
