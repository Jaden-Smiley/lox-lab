"""Animated plant schematic (SVG) built from the live plant state.

Pure presentation: reads state and device results, never changes them.
Gas streams are drawn as molecules (blue O2, gray N2) whose mix matches the
real composition of each stream; liquid lines animate when a pump runs.
"""

import math
import random

from . import devices as dv

C = dict(bg="#070b12", panel="#0d1522", line="#1f2b3d", text="#c8d3e3",
         dim="#6b7a90", accent="#38bdf8", ok="#34d399", warn="#f59e0b",
         err="#ef4444", o2="#60a5fa", n2="#94a3b8", lox="#38bdf8", rp1="#f59e0b")


def _tag(x, y, text, transient=False):
    col = C["warn"] if transient else C["dim"]
    return f'<text x="{x}" y="{y}" class="tag" fill="{col}" text-anchor="middle">{text}</text>'


def _box(x, y, w, h, title, lines, state, preview=False):
    """A device box. preview=True: plant is off, values show what *would* happen."""
    border = {"on": C["ok"], "off": C["line"], "warn": C["warn"], "err": C["err"]}[state]
    dash = ' stroke-dasharray="4 3"' if preview else ""
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{C["panel"]}" '
           f'stroke="{border}" stroke-width="1.5"{dash}/>',
           f'<circle cx="{x+w-10}" cy="{y+10}" r="3.5" fill="{border}"'
           + (' class="blink"' if state in ("warn", "err") else "") + "/>",
           f'<text x="{x+10}" y="{y+17}" class="t">{title}</text>']
    for i, ln in enumerate(lines):
        out.append(f'<text x="{x+10}" y="{y+36+i*15}" class="{"vp" if preview else "v"}">{ln}</text>')
    return "\n".join(out)


def _molecules(path_id, n, frac_o2, dur, active, seed, r=3.2):
    """Dots travelling along a path; colour mix follows the O2 fraction."""
    if not active:
        return ""
    rng = random.Random(seed)
    out = []
    for i in range(n):
        col = C["o2"] if rng.random() < frac_o2 else C["n2"]
        begin = -dur * i / n
        out.append(
            f'<circle r="{r}" fill="{col}"><animateMotion dur="{dur}s" '
            f'repeatCount="indefinite" begin="{begin:.2f}s">'
            f'<mpath href="#{path_id}"/></animateMotion></circle>')
    return "\n".join(out)


def _tank(x, y, w, h, frac, colour, label, value):
    frac = max(0.0, min(1.0, frac))
    fh = (h - 4) * frac
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{C["panel"]}" '
            f'stroke="{C["line"]}" stroke-width="1.5"/>'
            f'<rect x="{x+2}" y="{y+h-2-fh:.1f}" width="{w-4}" height="{fh:.1f}" rx="6" '
            f'fill="{colour}" opacity="0.75"/>'
            f'<text x="{x+w/2}" y="{y-16}" class="t" text-anchor="middle">{label}</text>'
            f'<text x="{x+w/2}" y="{y-3}" class="v" text-anchor="middle">{value}</text>')


def _pipe(d, active, liquid=False, colour=None):
    cls = "flow-liq" if (active and liquid) else ""
    col = colour or (C["lox"] if liquid else C["line"])
    if not active:
        col = C["line"]
    return (f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{4 if liquid else 6}" '
            f'stroke-linecap="round" class="{cls}" '
            + ('stroke-dasharray="10 8"' if (active and liquid) else "") + "/>")


def render(plant, warnings=(), launched=False):
    """Full standalone HTML page (used for screenshots and as a fallback)."""
    return _page("\n".join(render_parts(plant, warnings, launched)))


_component = None


def show(plant, warnings=(), launched=False, key="plant_diagram"):
    """Draw the schematic in Streamlit as a persistent component.

    The frame is created once; each tick only sends the SVG pieces, and the
    browser swaps the ones that changed. No reload, no flicker.
    """
    global _component
    import os
    import streamlit.components.v1 as components
    if _component is None:
        _component = components.declare_component(
            "lox_diagram", path=os.path.join(os.path.dirname(__file__), "diagram_component"))
    _component(parts=render_parts(plant, warnings, launched), key=key, default=None)


def render_parts(plant, warnings=(), launched=False):
    """The schematic as a list of SVG snippets in drawing order."""
    s = plant.state()
    c, cfg, f = plant.controls, plant.cfg, s["flows"]
    on = c.plant_on and f["production"] > 0
    dev = plant.device_results
    err_comp = any(k == "error" and "Compressor" in m for k, m in warnings)

    if on:
        comp, sep, liq = dev.get("compressor"), dev.get("separator"), dev.get("liquefier")
        scale = f["plant_scale"]
    else:   # plant off: preview what the current settings would do (shown dimmed)
        comp = dv.compressor(c.air_mdot, c.pressure_ratio, c.eta_compressor, c.n_stages,
                             c.intercool, aftercool=True, T_in=c.inlet_T, P_in=c.inlet_P)
        sep = dv.separator(c.air_mdot, comp["P_exit"], c.recovery, c.eta_separator)
        liq = dv.liquefier(sep["product"], c.liquefier_fom)
        scale = 1.0
    pv = not on
    purity = sep["purity"]
    T_max = max(comp["stage_T_out"])
    too_hot = T_max > 450.0
    prod_rate = sum(sep["product"].values()) * scale
    kw = lambda W: f"uses {W*scale/1e3:,.0f} kW"

    store_frac = s["store_total"] / cfg.storage_capacity
    lox_frac = s["rkt_lox_total"] / cfg.rocket_lox_capacity
    rp1_frac = s["rkt_RP1"] / cfg.rocket_rp1_capacity
    lox_pump_on = f["lox_pump"] > 1e-6
    rp1_pump_on = f["rp1_pump"] > 1e-6
    boiling = f["boil_rocket"] > 1e-6

    parts = []
    # --- gas paths (molecules ride along these) ---
    parts.append('<path id="p_air" d="M130,185 H370" fill="none"/>')
    parts.append('<path id="p_prod" d="M490,185 H550" fill="none"/>')
    parts.append('<path id="p_waste" d="M430,140 V48" fill="none"/>')
    parts.append(_pipe("M130,185 H370", on))
    parts.append(_pipe("M490,185 H550", on))
    parts.append(_pipe("M430,140 V48", on))
    speed = max(1.2, 3.5 - c.air_mdot * 0.25)
    parts.append(_molecules("p_air", 14, 0.21, speed, on, 1))
    if on:
        y = purity
        parts.append(_molecules("p_prod", 6, y, speed * 0.4, on, 2))
        w = sep["waste"]
        n_w = w["O2"] / 0.032 + w["N2"] / 0.028
        frac_w = (w["O2"] / 0.032) / n_w if n_w > 0 else 0
        parts.append(_molecules("p_waste", 7, frac_w, speed * 0.9, on, 3))
    parts.append(f'<text x="440" y="40" class="v" fill="{C["dim"]}">NITROGEN VENT (W)</text>')

    # --- liquid lines ---
    parts.append(_pipe("M670,185 H730", on, liquid=True))
    parts.append(_pipe("M820,185 H880", lox_pump_on, liquid=True))
    parts.append(_pipe("M980,185 H1030 V170 H1082", lox_pump_on, liquid=True))
    parts.append(_pipe("M820,300 H880", rp1_pump_on, liquid=True, colour=C["rp1"]))
    parts.append(_pipe("M980,300 H1082", rp1_pump_on, liquid=True, colour=C["rp1"]))

    # --- devices ---
    if pv:
        parts.append(f'<text x="190" y="118" class="tag" fill="{C["dim"]}">PLANT OFF · DASHED BOXES '
                     f'PREVIEW YOUR SETTINGS</text>')
    parts.append(_box(20, 142, 110, 86, "AIR INTAKE",
                      [f"{c.air_mdot:.1f} kg/s", f"{c.inlet_T:.0f} K", f"{c.inlet_P/101325:.2f} atm"],
                      "on" if on else "off", preview=pv))
    parts.append(_box(190, 140, 120, 90, "COMPRESSOR",
                      [f"P₂/P₁ = {c.pressure_ratio:.1f}", f"{c.n_stages} stage" + ("s" if c.n_stages > 1 else ""), kw(comp["W_in"]),
                       f"T max {math.ceil(T_max)} K" + (" TRIP" if (pv and too_hot) else "")],
                      "err" if (too_hot or err_comp) else ("on" if on else "off"), preview=pv))
    parts.append(_box(370, 140, 120, 90, "SEPARATOR",
                      [f"in at {comp['P_exit']/1e5:.1f} bar", f"O₂ out {purity:.1%}", kw(sep["W_in"])],
                      ("on" if purity >= 0.995 else "warn") if on else "off", preview=pv))
    parts.append(_box(550, 140, 120, 90, "LIQUEFIER",
                      [kw(liq["W_in"]), f"{prod_rate*3600:,.0f} kg/h"],
                      "on" if on else "off", preview=pv))
    parts.append(_tank(730, 110, 90, 150, store_frac, C["lox"], "LOX STORAGE TANK",
                       f"{max(s['store_total'], 0):,.0f} kg"))
    parts.append(_box(880, 155, 100, 60, "LOX PUMP",
                      [f"{f['lox_pump']:.1f} kg/s" if lox_pump_on else "off"],
                      "on" if lox_pump_on else "off"))
    parts.append(_tank(730, 280, 90, 60, 1.0, C["rp1"], "", ""))
    for x, y in ((250, 244), (430, 244), (610, 244), (930, 229), (930, 344)):
        parts.append(_tag(x, y, "STEADY FLOW"))
    parts.append(_tag(775, 273, "TANK · TRANSIENT", True))
    parts.append(_tag(1110, 414, "TANK · TRANSIENT", True))
    parts.append(f'<text x="20" y="20" class="tag" fill="{C["dim"]}">STEADY FLOW = steady-state device '
                 f'(dm/dt = 0)</text>'
                 f'<text x="20" y="34" class="tag" fill="{C["warn"]}">TANK · TRANSIENT = control volume '
                 f'whose mass changes (dm/dt ≠ 0)</text>'
                 f'<text x="20" y="48" class="tag" fill="{C["accent"]}">①–⑥ = state points in the THERMO VIEW tab</text>')
    # numbered state points, matching states.state_table()
    for num, x, y in ((1, 160, 185), (2, 300, 132), (3, 340, 185), (4, 520, 185),
                      (5, 700, 185), (6, 1005, 185)):
        parts.append(f'<circle cx="{x}" cy="{y}" r="9" fill="{C["bg"]}" stroke="{C["accent"]}" stroke-width="1.5"/>'
                     f'<text x="{x}" y="{y + 4}" class="v" text-anchor="middle">{num}</text>')
    parts.append(f'<text x="775" y="355" class="t" text-anchor="middle">KEROSENE (RP-1)</text>')
    parts.append(_box(880, 270, 100, 60, "KEROSENE PUMP",
                      [f"{f['rp1_pump']:.1f} kg/s" if rp1_pump_on else "off"],
                      "on" if rp1_pump_on else "off"))

    # --- Falcon 9 (one group, so it can lift off as a unit) ---
    x0, w = 1082, 56
    rk = [f'<path d="M{x0-4},62 Q{x0-4},14 {x0+w/2},4 Q{x0+w+4},14 {x0+w+4},62 Z" '
          f'fill="#e5e7eb" stroke="#9ca3af"/>',
          f'<rect x="{x0}" y="62" width="{w}" height="300" fill="#f3f4f6" stroke="#9ca3af"/>',
          f'<rect x="{x0}" y="96" width="{w}" height="14" fill="#111827"/>']
    for (y_top, h, frac, col) in ((118, 105, lox_frac, C["lox"]), (232, 112, rp1_frac, C["rp1"])):
        fh = h * max(0, min(1, frac))
        rk.append(f'<rect x="{x0+6}" y="{y_top}" width="{w-12}" height="{h}" rx="4" fill="#d1d5db"/>')
        rk.append(f'<rect x="{x0+6}" y="{y_top+h-fh:.1f}" width="{w-12}" height="{fh:.1f}" '
                  f'rx="4" fill="{col}" opacity="0.85"/>')
    rk.append(f'<rect x="{x0}" y="352" width="{w}" height="10" fill="#111827"/>')
    rk.append(f'<path d="M{x0},362 l-12,22 M{x0+w},362 l12,22" stroke="#9ca3af" stroke-width="3"/>')
    if launched:
        rk.append(f'<g class="flame"><path d="M{x0+8},364 L{x0+w/2},450 L{x0+w-8},364 Z" fill="#f59e0b"/>'
                  f'<path d="M{x0+18},364 L{x0+w/2},418 L{x0+w-18},364 Z" fill="#fef3c7"/></g>')
    elif boiling:
        for i in range(5):
            rk.append(
                f'<circle cx="{x0+w+6}" cy="120" r="5" fill="#e2e8f0" opacity="0">'
                f'<animate attributeName="cy" from="122" to="70" dur="2s" begin="{i*0.4}s" repeatCount="indefinite"/>'
                f'<animate attributeName="cx" from="{x0+w+4}" to="{x0+w+24}" dur="2s" begin="{i*0.4}s" repeatCount="indefinite"/>'
                f'<animate attributeName="opacity" values="0;0.7;0" dur="2s" begin="{i*0.4}s" repeatCount="indefinite"/>'
                f'<animate attributeName="r" from="3" to="9" dur="2s" begin="{i*0.4}s" repeatCount="indefinite"/>'
                f'</circle>')
    parts.append(f'<g class="{"liftoff" if launched else ""}">' + "".join(rk) + "</g>")
    parts.append(f'<text x="{x0+w/2}" y="398" class="t" text-anchor="middle">'
                 f'{"LIFTOFF" if launched else "FALCON 9"}</text>')
    parts.append(f'<text x="{x0-8}" y="158" class="v" text-anchor="end">{lox_frac:.0%}</text>')
    parts.append(f'<text x="{x0-8}" y="290" class="v" text-anchor="end">{rp1_frac:.0%}</text>')

    return parts


def _page(svg):
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>
 html,body{{margin:0;background:{C['bg']};}}
 svg{{width:100%;height:auto;display:block}}
 .t{{font:600 11px 'JetBrains Mono',ui-monospace,monospace;fill:{C['text']};letter-spacing:.06em}}
 .tag{{font:600 9px 'JetBrains Mono',ui-monospace,monospace;letter-spacing:.08em}}
 .vp{{font:italic 400 11px 'JetBrains Mono',ui-monospace,monospace;fill:#64748b}}
 .v{{font:400 11px 'JetBrains Mono',ui-monospace,monospace;fill:{C['accent']}}}
 .flow-liq{{animation:dash 0.9s linear infinite}}
 @keyframes dash{{to{{stroke-dashoffset:-18}}}}
 .blink{{animation:blink 1s steps(2) infinite}}
 .liftoff{{animation:lift 6s cubic-bezier(.55,0,.9,.35) .8s forwards}}
 @keyframes lift{{to{{transform:translateY(-900px)}}}}
 .flame{{animation:flick .12s steps(2) infinite}}
 @keyframes flick{{50%{{opacity:.55}}}}
 @keyframes blink{{50%{{opacity:.2}}}}
</style></head><body>
<svg viewBox="0 0 1180 420" xmlns="http://www.w3.org/2000/svg">{svg}</svg>
</body></html>"""
