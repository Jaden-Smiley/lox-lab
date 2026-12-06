"""Play the Streamlit app headlessly with a random (often careless) player.

Every episode starts a fresh app and performs random actions drawn from
whatever is on screen: switching modes and missions mid-run, flipping the
plant and pump switches, dragging sliders to random values and extremes,
changing stages, time warp, run/pause, reset, step, launching at random
moments, running comparisons and reloading the page. After each action it
checks invariants and reports the first violation with the action history.

Run:  python tools/fuzz_app.py [episodes] [actions] [seed]
"""

import math
import random
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest          # noqa: E402

from loxlab import game, validation               # noqa: E402

APP = str(ROOT / "app.py")
ACTION_BUDGET_S = 20.0


class Stall(Exception):
    pass


def _alarm(*_):
    raise Stall()


def visible_text(at):
    out = []
    for coll in (at.markdown, at.error, at.warning, at.info, at.success, at.caption):
        out += [str(e.value) for e in coll]
    for df in at.dataframe:
        out.append(df.value.to_string())
    for mt in at.metric:
        out.append(f"{mt.label} {mt.value} {mt.delta}")
    return "\n".join(out)


def invariants(at, before):
    """Return a list of problems found in the app state after an action."""
    bad = []
    if at.exception:
        return [f"exception: {at.exception[0].value}"]
    ss = at.session_state
    if "plant" not in ss:
        return []
    p = ss.plant
    s = p.state()
    cfg = p.cfg
    tol = 1.0
    for k in ("store_total", "rkt_lox_total", "rkt_RP1", "t"):
        if not math.isfinite(s[k]):
            bad.append(f"{k} not finite")
    if not -tol <= s["store_total"] <= cfg.storage_capacity + tol:
        bad.append(f"storage {s['store_total']:.1f} out of range")
    if not -tol <= s["rkt_lox_total"] <= cfg.rocket_lox_capacity + tol:
        bad.append(f"rocket LOX {s['rkt_lox_total']:.1f} out of range")
    if not -tol <= s["rkt_RP1"] <= cfg.rocket_rp1_capacity + tol:
        bad.append(f"rocket RP-1 {s['rkt_RP1']:.1f} out of range")
    if p.t > 0:
        mb, eb = validation.mass_balance(p), validation.energy_balance(p)
        if max(mb.values()) > 1e-6 or eb > 1e-6:
            bad.append(f"conservation broken: mass {mb}, energy {eb:.2e}")
    comp = p.device_results.get("compressor")
    if p.controls.plant_on and comp and max(comp["stage_T_out"]) > game.STAGE_T_LIMIT + 1e-6:
        bad.append(f"plant running above the limit: {max(comp['stage_T_out']):.0f} K")
    mode = ss.mode if "mode" in ss else None
    if mode == "Mission Mode":
        m = game.MISSION_BY_KEY[ss.mission]
        if p.t > m.time_limit_h * 3600 + 3600 + 1:
            bad.append(f"clock {p.t / 3600:.2f} h ran past the {m.time_limit_h} h limit")
    res = ss.result if "result" in ss else None
    if res and res.get("kind") == "launch" and not before.get("go"):
        bad.append("launch succeeded without GO")
    txt = visible_text(at)
    for word in ("nan", "NaN", "inf "):
        if f" {word}" in f" {txt}" and "Infinity" not in txt:
            lines = [ln for ln in txt.splitlines() if word in ln]
            bad.append(f"'{word}' shown on screen: {lines[:2]}")
            break
    if any(str(e.value).startswith("SCRUB") for e in at.error) and all(ok for _, ok in game.launch_checks(p)):
        bad.append("stale SCRUB message shown while GO")
    return bad


def choices(at):
    """All actions available on the current screen, as (description, callable)."""
    acts = []
    for b in at.button:
        if not getattr(b, "disabled", False):
            acts.append((f"click {b.label}", lambda b=b: b.click()))
    for t in at.toggle:
        if not getattr(t, "disabled", False):
            acts.append((f"toggle {t.label}", lambda t=t: t.set_value(not t.value)))
    for cb in at.checkbox:
        if not getattr(cb, "disabled", False):
            acts.append((f"checkbox {cb.label}", lambda cb=cb: cb.set_value(not cb.value)))
    for sl in at.slider:
        if getattr(sl, "disabled", False):
            continue
        lo, hi = sl.min, sl.max
        step = sl.step or 1

        def pick(sl=sl, lo=lo, hi=hi, step=step):
            v = random.choice([lo, hi, lo + round(random.uniform(0, 1) * (hi - lo) / step) * step])
            if isinstance(lo, int) and isinstance(hi, int):
                v = int(round(v))
            return sl.set_value(min(hi, max(lo, v)))
        acts.append((f"slider {sl.label}", pick))
    for ni in at.number_input:
        if not getattr(ni, "disabled", False):
            acts.append((f"number {ni.label}", lambda ni=ni: ni.set_value(random.randint(1, 4))))
    for ss in at.select_slider:
        acts.append((f"warp {ss.label}", lambda ss=ss: ss.set_value(random.choice(list(ss.options)))))
    for r in at.radio:
        acts.append((f"mode {r.label}", lambda r=r: r.set_value(random.choice(list(r.options)))))
    for sb in at.selectbox:
        acts.append((f"mission {sb.label}", lambda sb=sb: sb.set_value(random.choice(list(sb.options)))))
    acts.append(("rerun (time passes if running)", lambda: None))
    acts.append(("reload page", "reload"))
    return acts


COVER = {}


def note_coverage(at):
    ss = at.session_state
    if "plant" not in ss:
        return
    p = ss.plant
    s = p.state()
    def hit(k):
        COVER[k] = COVER.get(k, 0) + 1
    hit(f"mode={ss.mode}")
    if ss.mode == "Mission Mode":
        hit(f"mission={ss.mission}")
    res = ss.result if "result" in ss else None
    if res:
        hit(f"result={res['kind']}/{'ok' if res['ok'] else 'fail'}")
    if "trip" in ss and ss.trip:
        hit("compressor trip")
    if "scrub" in ss and ss.scrub:
        hit("launch scrubbed")
    if s["store_total"] > 0.99 * p.cfg.storage_capacity:
        hit("storage full")
    if p.controls.lox_pump_on and s["store_total"] < 150:
        hit("pump on with storage nearly empty")
    if s["rkt_lox_total"] > 0.99 * p.cfg.rocket_lox_capacity:
        hit("rocket LOX full")
    if s["rkt_RP1"] > 0.99 * p.cfg.rocket_rp1_capacity:
        hit("rocket kerosene full")
    if ss.get("cmp"):
        hit("comparison results shown")
    if p.controls.n_stages == 4 and not p.controls.intercool:
        hit("4 stages without intercooling")


SENSIBLE = [
    ("Pressure ratio P₂/P₁", 10.6), ("Air mass flow ṁ (kg/s)", 8.0),
    ("Oxygen captured (fraction of O₂ in the air)", 0.95),
]


def smart_action(at):
    """A purposeful move: sensible settings, run the clock, load, launch."""
    p = at.session_state.plant
    s = p.state()
    opts = []
    for label, v in SENSIBLE:
        for sl in at.slider:
            if sl.label == label and not getattr(sl, "disabled", False):
                opts.append((f"smart {label}={v}", lambda sl=sl, v=v: sl.set_value(v)))
    for ni in at.number_input:
        if not getattr(ni, "disabled", False):
            opts.append(("smart stages=3", lambda ni=ni: ni.set_value(3)))
    for t in at.toggle:
        want = {"Plant": s["store_total"] < 21_000, "Kerosene pump": True,
                "LOX pump": s["store_total"] > 21_000 or s["rkt_lox_total"] > 1}.get(t.label)
        if want is not None and t.value != want and not getattr(t, "disabled", False):
            opts.append((f"smart toggle {t.label}", lambda t=t, want=want: t.set_value(want)))
    for b in at.button:
        if b.label in ("▶ RUN", "▶ Start the clock", "🚀 LAUNCH", "⚡ Turn the plant on") \
                and not getattr(b, "disabled", False):
            opts.append((f"smart click {b.label}", lambda b=b: b.click()))
    for sb in at.select_slider:
        opts.append(("smart warp 15 min", lambda sb=sb: sb.set_value("15 min")))
    return random.choice(opts) if opts else ("rerun (time passes if running)", lambda: None)


def episode(seed, n_actions=30):
    random.seed(seed)
    smart = random.random() < 0.5
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    history = []
    for i in range(n_actions):
        acts = choices(at)
        # weight: plain reruns (time passing) and clock buttons are common
        weights = [4 if d.startswith("rerun") else 3 if ("RUN" in d or "Step" in d or "clock" in d) else
                   0.3 if d == "reload page" else 1 for d, _ in acts]
        desc, fn = random.choices(acts, weights=weights)[0]
        if smart and random.random() < 0.6 and "plant" in at.session_state:
            desc, fn = smart_action(at)
        p = at.session_state.plant if "plant" in at.session_state else None
        before = {"go": bool(p and all(ok for _, ok in game.launch_checks(p)))}
        history.append(f"{i}: {desc}")
        signal.alarm(int(ACTION_BUDGET_S))
        t0 = time.time()
        try:
            if fn == "reload":
                sid = at.session_state.game_id
                at = AppTest.from_file(APP, default_timeout=60)
                at.query_params["game"] = sid
                at.run()
            else:
                el = fn()
                (el or at).run() if el is not None else at.run()
        except Stall:
            return [f"STALL on action {i}: {desc}"], history
        except Exception as e:                     # noqa: BLE001
            return [f"error on action {i} ({desc}): {type(e).__name__}: {e}"], history
        finally:
            signal.alarm(0)
        if time.time() - t0 > ACTION_BUDGET_S:
            return [f"SLOW action {i}: {desc} took {time.time() - t0:.1f}s"], history
        bad = invariants(at, before)
        if bad:
            return bad, history
        note_coverage(at)
    return [], history


def main(n=20, n_actions=30, seed=0):
    signal.signal(signal.SIGALRM, _alarm)
    fails = 0
    t0 = time.time()
    for e in range(n):
        bad, hist = episode(seed * 1000 + e, n_actions)
        if bad:
            fails += 1
            print(f"\n== episode {e} (seed {seed * 1000 + e}) FAILED: {bad}")
            for h in hist[-8:]:
                print("   ", h)
        else:
            print(f"episode {e} ok ({len(hist)} actions)", flush=True)
    print(f"\n{n} episodes, {fails} failed, {time.time() - t0:.0f}s")
    print("coverage (action-states seen):")
    for k in sorted(COVER):
        print(f"   {COVER[k]:6d}  {k}")
    return fails


if __name__ == "__main__":
    a = [int(x) for x in sys.argv[1:]]
    sys.exit(1 if main(*a) else 0)
