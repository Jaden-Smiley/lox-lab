"""Animated plant drawing (SVG) built from the live plant state.

Pure presentation: reads state and device results, never changes them.
The plant is drawn as equipment rather than boxes: one casing per compressor
stage with its cooler, twin adsorption beds, a frosted cold box, an insulated
storage tank, pumps, and Falcon 9 on its pad. Pipes are coloured by gas
temperature, valves show open/closed, and an alarm strip across the top lights
up for the conditions a plant operator would watch.

Gas streams carry molecules (blue O2, gray N2) whose mix matches each stream's
real composition. Text is kept to labels and key numbers; the THERMO VIEW tab
has the full state table.
"""

import math
import random

from . import devices as dv

W_VIEW, H_VIEW = 1000, 600          # viewBox size; the drawing scales to the page width

C = dict(bg="#070b12", panel="#0d1522", line="#1f2b3d", text="#d6deea",
         dim="#7d8aa0", accent="#38bdf8", ok="#34d399", warn="#f59e0b",
         err="#ef4444", o2="#60a5fa", n2="#94a3b8", lox="#38bdf8", rp1="#f59e0b")

T_LIMIT = 450.0                      # compressor stage discharge limit [K]
T_NEAR = 0.95 * T_LIMIT              # amber "approaching the limit" level

# Styles live inside the SVG so the component and the standalone page match.
STYLE = """<style>
.t{font:600 17px 'JetBrains Mono',ui-monospace,monospace;fill:#d6deea;letter-spacing:.03em}
.v{font:400 16px 'JetBrains Mono',ui-monospace,monospace;fill:#38bdf8}
.vp{font:italic 400 16px 'JetBrains Mono',ui-monospace,monospace;fill:#7d8aa0}
.s{font:400 14px 'JetBrains Mono',ui-monospace,monospace;fill:#9aa7ba}
.tag{font:600 13px 'JetBrains Mono',ui-monospace,monospace;letter-spacing:.06em}
.lamp{font:700 13px 'JetBrains Mono',ui-monospace,monospace;letter-spacing:.04em}
.big{font:600 20px 'JetBrains Mono',ui-monospace,monospace;fill:#d6deea}
.pv{opacity:.5}
.flow{animation:dash .9s linear infinite}
.flow-slow{animation:dash 2.2s linear infinite}
@keyframes dash{to{stroke-dashoffset:-18}}
.spin{animation:spin .6s linear infinite;transform-box:fill-box;transform-origin:center}
@keyframes spin{to{transform:rotate(360deg)}}
.blink{animation:blink 1s steps(2) infinite}
@keyframes blink{50%{opacity:.25}}
.bedA{animation:bedA 6s steps(1) infinite}
.bedB{animation:bedA 6s steps(1) infinite;animation-delay:-3s}
@keyframes bedA{0%{opacity:.85}50%{opacity:.12}}
.liftoff{animation:lift 6s cubic-bezier(.55,0,.9,.35) .8s forwards}
@keyframes lift{to{transform:translateY(-900px)}}
.flame{animation:flick .12s steps(2) infinite}
@keyframes flick{50%{opacity:.55}}
.smoke{animation:smoke 3.5s ease-out infinite;transform-box:fill-box;transform-origin:center}
@keyframes smoke{0%{transform:scale(.3);opacity:.9}100%{transform:scale(2.4);opacity:0}}
</style>"""

DEFS = """<defs>
<linearGradient id="gMetal" x1="0" y1="0" x2="0" y2="1">
 <stop offset="0" stop-color="#9aa6b8"/><stop offset=".45" stop-color="#5b6678"/><stop offset="1" stop-color="#2b3340"/></linearGradient>
<linearGradient id="gMetalH" x1="0" y1="0" x2="1" y2="0">
 <stop offset="0" stop-color="#2b3340"/><stop offset=".35" stop-color="#8b97a9"/><stop offset=".6" stop-color="#5b6678"/><stop offset="1" stop-color="#262d38"/></linearGradient>
<radialGradient id="gCasing" cx=".35" cy=".3" r=".8">
 <stop offset="0" stop-color="#b8c2d0"/><stop offset=".55" stop-color="#5b6678"/><stop offset="1" stop-color="#252c37"/></radialGradient>
<linearGradient id="gFrost" x1="0" y1="0" x2="0" y2="1">
 <stop offset="0" stop-color="#1c3a55"/><stop offset=".6" stop-color="#244a6b"/><stop offset="1" stop-color="#cfe8f7"/></linearGradient>
<linearGradient id="gLox" x1="0" y1="0" x2="1" y2="0">
 <stop offset="0" stop-color="#0ea5e9"/><stop offset=".5" stop-color="#7dd3fc"/><stop offset="1" stop-color="#0284c7"/></linearGradient>
<linearGradient id="gRp1" x1="0" y1="0" x2="0" y2="1">
 <stop offset="0" stop-color="#fbbf24"/><stop offset="1" stop-color="#b45309"/></linearGradient>
<linearGradient id="gBody" x1="0" y1="0" x2="1" y2="0">
 <stop offset="0" stop-color="#cbd2dc"/><stop offset=".4" stop-color="#ffffff"/><stop offset="1" stop-color="#aeb6c2"/></linearGradient>
<linearGradient id="gTemp" x1="0" y1="0" x2="1" y2="0">
 <stop offset="0" stop-color="#60a5fa"/><stop offset=".47" stop-color="#fbbf24"/><stop offset="1" stop-color="#ef4444"/></linearGradient>
<pattern id="pPellets" width="8" height="8" patternUnits="userSpaceOnUse">
 <rect width="8" height="8" fill="#2a3442"/><circle cx="2" cy="2" r="1.6" fill="#6b7686"/><circle cx="6" cy="6" r="1.6" fill="#7b8696"/></pattern>
<pattern id="pInsul" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
 <rect width="6" height="6" fill="#1a2230"/><line x1="0" y1="0" x2="0" y2="6" stroke="#2f3a4a" stroke-width="2"/></pattern>
<clipPath id="cDewar"><rect x="672" y="366" width="76" height="168" rx="30"/></clipPath>
<filter id="fGlow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3"/></filter>
</defs>"""


# ---------------------------------------------------------------------------
# small helpers
def _mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return "#" + "".join(f"{round(a + (b - a) * t):02x}" for a, b in zip(c1, c2))


def tcol(T):
    """Gas temperature colour: blue at 300 K, amber ~370 K, red at the 450 K limit."""
    blue, amber, red = (96, 165, 250), (251, 191, 36), (239, 68, 68)
    if T <= 370:
        return _mix(blue, amber, (T - 300) / 70)
    return _mix(amber, red, (T - 370) / (T_LIMIT - 370))


def _txt(x, y, s, cls="v", anchor="start", fill=None, extra=""):
    f = f' fill="{fill}"' if fill else ""
    return f'<text x="{x:.1f}" y="{y:.1f}" class="{cls}" text-anchor="{anchor}"{f}{extra}>{s}</text>'


def _pipe(d, col, w=7, flow=False, slow=False, dash=None):
    cls = (' class="flow-slow"' if slow else ' class="flow"') if flow else ""
    da = f' stroke-dasharray="{dash}"' if (flow or dash) else ""
    if flow and not dash:
        da = ' stroke-dasharray="10 8"'
    # dark casing under the coloured line gives the pipe some depth
    return (f'<path d="{d}" fill="none" stroke="#0b111b" stroke-width="{w + 4}" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{w}" stroke-linecap="round" '
            f'stroke-linejoin="round"{da}{cls}/>')


def _valve(x, y, is_open, vertical=False, name=""):
    """Gate valve symbol (bow-tie): green when open, red when closed."""
    col = C["ok"] if is_open else C["err"]
    s = 9
    if vertical:
        tri = f"M{x-s},{y-s} L{x+s},{y-s} L{x},{y} Z M{x-s},{y+s} L{x+s},{y+s} L{x},{y} Z"
        stem = f'<line x1="{x}" y1="{y}" x2="{x+16}" y2="{y}" stroke="#9aa6b8" stroke-width="2"/>' \
               f'<line x1="{x+16}" y1="{y-6}" x2="{x+16}" y2="{y+6}" stroke="#9aa6b8" stroke-width="3"/>'
    else:
        tri = f"M{x-s},{y-s} L{x-s},{y+s} L{x},{y} Z M{x+s},{y-s} L{x+s},{y+s} L{x},{y} Z"
        stem = f'<line x1="{x}" y1="{y}" x2="{x}" y2="{y-16}" stroke="#9aa6b8" stroke-width="2"/>' \
               f'<line x1="{x-6}" y1="{y-16}" x2="{x+6}" y2="{y-16}" stroke="#9aa6b8" stroke-width="3"/>'
    state = "open" if is_open else "closed"
    return (f'<g><title>{name} valve: {state}</title>{stem}'
            f'<path d="{tri}" fill="{col}" stroke="#0b111b" stroke-width="1.5"/></g>')


def _state_pt(n, x, y):
    return (f'<circle cx="{x}" cy="{y}" r="11" fill="{C["bg"]}" stroke="{C["accent"]}" stroke-width="2"/>'
            + _txt(x, y + 5, n, "v", "middle"))


def _molecules(path_id, n, frac_o2, dur, seed, r=3.6):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        col = C["o2"] if rng.random() < frac_o2 else C["n2"]
        out.append(f'<circle r="{r}" fill="{col}"><animateMotion dur="{dur:.2f}s" repeatCount="indefinite" '
                   f'begin="{-dur * i / n:.2f}s"><mpath href="#{path_id}"/></animateMotion></circle>')
    return "".join(out)


def _lamp(x, y, w, label, level):
    """Annunciator window. level: off | ok | warn | alarm."""
    fill = {"off": "#111a27", "ok": "#065f46", "warn": "#92400e", "alarm": "#991b1b"}[level]
    edge = {"off": C["line"], "ok": C["ok"], "warn": C["warn"], "alarm": C["err"]}[level]
    tcl = {"off": "#4b5869", "ok": "#d1fae5", "warn": "#fef3c7", "alarm": "#fee2e2"}[level]
    blink = ' class="blink"' if level == "alarm" else ""
    glow = (f'<rect x="{x}" y="{y}" width="{w}" height="34" rx="4" fill="{edge}" opacity=".35" '
            f'filter="url(#fGlow)"/>') if level != "off" else ""
    return (f'<g{blink}>{glow}<rect x="{x}" y="{y}" width="{w}" height="34" rx="4" fill="{fill}" '
            f'stroke="{edge}" stroke-width="1.5"/>'
            + _txt(x + w / 2, y + 22, label, "lamp", "middle", tcl) + "</g>")


def _bar(x, y, w_max, frac, kw, pv):
    frac = max(0.0, min(1.0, frac))
    return (f'<rect x="{x}" y="{y}" width="{w_max}" height="7" rx="3.5" fill="#152030"/>'
            f'<rect x="{x}" y="{y}" width="{max(2, w_max * frac):.1f}" height="7" rx="3.5" '
            f'fill="{C["dim"] if pv else C["warn"]}"/>'
            + _txt(x + w_max + 8, y + 8, f"{kw:,.0f} kW", "vp" if pv else "v"))


# ---------------------------------------------------------------------------
# equipment
def _intake(on):
    out = [f'<rect x="22" y="146" width="62" height="88" rx="4" fill="url(#gMetal)" stroke="#1b2330"/>',
           f'<path d="M16,146 L90,146 L84,134 L22,134 Z" fill="#6b7686" stroke="#1b2330"/>']
    for i in range(7):
        y = 156 + i * 10
        out.append(f'<line x1="30" y1="{y}" x2="76" y2="{y + 4}" stroke="#1b2330" stroke-width="3"/>')
    return "".join(out)


def _stage(i, cx, cy, r, T_out, on, pv):
    hot = (T_out - 300) / (T_LIMIT - 300)
    over = T_out > T_LIMIT
    near = T_out > T_NEAR
    out = [f'<line x1="{cx}" y1="{cy + r}" x2="{cx}" y2="{cy + r + 10}" stroke="#4b5563" stroke-width="5"/>',
           f'<rect x="{cx - 13}" y="{cy + r + 8}" width="26" height="20" rx="3" fill="url(#gMetalH)" stroke="#1b2330"/>',
           f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#gCasing)" stroke="#1b2330" stroke-width="2"/>',
           f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{tcol(T_out)}" opacity="{0.15 + 0.55 * max(0, min(1, hot)):.2f}"/>']
    blades = "".join(f'<line x1="{cx}" y1="{cy}" x2="{cx + (r - 9) * math.cos(a):.1f}" '
                     f'y2="{cy + (r - 9) * math.sin(a):.1f}" stroke="#d6deea" stroke-width="2"/>'
                     for a in [k * math.pi / 3 for k in range(6)])
    out.append(f'<g class="{"spin" if on else ""}"><circle cx="{cx}" cy="{cy}" r="{r - 7}" fill="#1b2330" '
               f'opacity=".6"/>{blades}</g>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="5" fill="#9aa6b8"/>')
    if over or near:
        col = C["err"] if over else C["warn"]
        out.append(f'<circle cx="{cx}" cy="{cy}" r="{r + 6}" fill="none" stroke="{col}" stroke-width="3"'
                   + (' class="blink"' if over else "") + "/>")
    tcls = "vp" if pv else "v"
    out.append(_txt(cx, cy - r - 12, f"{T_out:.0f} K", tcls, "middle", None if pv else tcol(T_out)))
    out.append(_txt(cx, cy + r + 46, f"stage {i + 1}", "s", "middle"))
    return "".join(out)


def _cooler(x0, x1, cy, on, label=True):
    w = x1 - x0
    out = [f'<rect x="{x0}" y="{cy - 13}" width="{w}" height="26" rx="13" fill="url(#gMetal)" stroke="#1b2330"/>']
    for k in range(3):
        yy = cy - 6 + k * 6
        out.append(f'<line x1="{x0 + 8}" y1="{yy}" x2="{x1 - 8}" y2="{yy}" stroke="#1b2330" stroke-width="1.5"/>')
    # cooling water in (blue) and out (warm), carrying the heat away
    xa, xb = x0 + w * 0.3, x0 + w * 0.7
    out.append(_pipe(f"M{xa},{cy + 13} V{cy + 30}", "#3b82f6", 3, flow=on, slow=True, dash="5 4"))
    out.append(_pipe(f"M{xb},{cy + 13} V{cy + 30}", "#f97316", 3, flow=on, slow=True, dash="5 4"))
    if label:
        out.append(_txt((x0 + x1) / 2, cy + 46, "cooler", "s", "middle"))
    return "".join(out)


def _separator(on):
    out = [f'<rect x="512" y="132" width="88" height="10" rx="3" fill="url(#gMetalH)"/>',
           f'<rect x="512" y="250" width="88" height="10" rx="3" fill="url(#gMetalH)"/>']
    for k, x in enumerate((518, 562)):
        out.append(f'<rect x="{x}" y="138" width="32" height="116" rx="14" fill="url(#gMetalH)" stroke="#1b2330"/>')
        out.append(f'<rect x="{x + 5}" y="150" width="22" height="92" rx="9" fill="url(#pPellets)"/>')
        if on:
            out.append(f'<rect x="{x + 5}" y="150" width="22" height="92" rx="9" fill="{C["o2"]}" '
                       f'class="{"bedA" if k == 0 else "bedB"}"/>')
    return "".join(out)


def _coldbox(on):
    out = [f'<rect x="652" y="122" width="134" height="138" rx="6" fill="url(#gFrost)" stroke="#9fc3de" stroke-width="1.5"/>',
           # refrigeration loop drawn inside: compressor (circle) -> cold coil -> expansion turbine (triangle)
           f'<path d="M672,150 H760 M672,150 V236 H760 V150" fill="none" stroke="#9fc3de" stroke-width="2" stroke-dasharray="4 3"'
           + (' class="flow-slow"' if on else "") + "/>",
           f'<circle cx="672" cy="150" r="9" fill="url(#gCasing)" stroke="#1b2330"/>',
           f'<path d="M752,228 l16,8 l-16,8 Z" fill="#9aa6b8" stroke="#1b2330"/>']
    coil = "M700,170 " + " ".join(f"l14,{8 if k % 2 == 0 else -8}" for k in range(5))
    for dy in (0, 22, 44):
        out.append(f'<path d="{coil}" transform="translate(0,{dy})" fill="none" stroke="#e0f2fe" stroke-width="2.5"/>')
    # heat leaving to the air
    out.append(f'<path d="M772,120 q6,-8 0,-16 q-6,-8 0,-16" fill="none" stroke="#f97316" stroke-width="2.5"'
               + (' class="flow-slow" stroke-dasharray="6 4"' if on else "") + "/>")
    return "".join(out)


def _dewar(frac, mass_kg, pv_full):
    frac = max(0.0, min(1.0, frac))
    top, h = 366, 168
    fh = h * frac
    out = [f'<rect x="660" y="352" width="100" height="196" rx="40" fill="url(#gMetalH)" stroke="#1b2330" stroke-width="2"/>',
           f'<rect x="666" y="360" width="88" height="180" rx="34" fill="url(#pInsul)"/>',
           f'<rect x="672" y="366" width="76" height="168" rx="30" fill="#0b1422"/>',
           f'<rect x="672" y="{top + h - fh:.1f}" width="76" height="{fh:.1f}" fill="url(#gLox)" clip-path="url(#cDewar)" opacity=".9"/>']
    if fh > 4:
        out.append(f'<line x1="676" y1="{top + h - fh:.1f}" x2="744" y2="{top + h - fh:.1f}" stroke="#e0f2fe" '
                   f'stroke-width="2" clip-path="url(#cDewar)" opacity=".8"/>')
    out.append(f'<path d="M664,520 q46,26 92,0 v10 q-46,22 -92,0 Z" fill="#e2eef7" opacity=".55"/>')    # frost
    out.append(_txt(710, 460, f"{mass_kg / 1000:,.1f} t", "big", "middle", extra=' data-over="1"'))
    if pv_full:
        out.append('<g class="blink">' + _txt(710, 486, "FULL", "tag", "middle", C["warn"], ' data-over="1"') + "</g>")
    return "".join(out)


def _pump(cx, cy, on, r=15):
    blades = "".join(f'<line x1="{cx}" y1="{cy}" x2="{cx + (r - 5) * math.cos(a):.1f}" y2="{cy + (r - 5) * math.sin(a):.1f}" '
                     f'stroke="#d6deea" stroke-width="2"/>' for a in [k * math.pi / 2 for k in range(4)])
    return (f'<rect x="{cx - r - 26}" y="{cy - 9}" width="24" height="18" rx="3" fill="url(#gMetalH)" stroke="#1b2330"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#gCasing)" stroke="#1b2330" stroke-width="2"/>'
            f'<g class="{"spin" if on else ""}">{blades}</g>'
            f'<circle cx="{cx}" cy="{cy}" r="4" fill="#9aa6b8"/>')


def _rocket(lox_frac, rp1_frac, launched, boiling):
    x0, w = 872, 56
    xc = x0 + w / 2
    rk = [f'<path d="M{x0 - 4},150 Q{x0 - 4},104 {xc},86 Q{x0 + w + 4},104 {x0 + w + 4},150 Z" fill="url(#gBody)" stroke="#8a94a3"/>',
          f'<rect x="{x0}" y="150" width="{w}" height="78" fill="url(#gBody)" stroke="#8a94a3"/>',
          f'<rect x="{x0}" y="228" width="{w}" height="22" fill="#111827"/>',
          f'<rect x="{x0 - 11}" y="232" width="11" height="13" fill="#374151"/>',
          f'<rect x="{x0 + w}" y="232" width="11" height="13" fill="#374151"/>',
          f'<rect x="{x0}" y="250" width="{w}" height="262" fill="url(#gBody)" stroke="#8a94a3"/>']
    for (y_top, h, frac, fill) in ((260, 128, lox_frac, "url(#gLox)"), (398, 104, rp1_frac, "url(#gRp1)")):
        fh = h * max(0.0, min(1.0, frac))
        rk.append(f'<rect x="{x0 + 8}" y="{y_top}" width="{w - 16}" height="{h}" rx="5" fill="#c6ccd5" stroke="#8a94a3"/>')
        if fh > 0.5:
            rk.append(f'<rect x="{x0 + 8}" y="{y_top + h - fh:.1f}" width="{w - 16}" height="{fh:.1f}" rx="5" fill="{fill}"/>')
    rk.append(f'<rect x="{x0}" y="512" width="{w}" height="16" fill="#111827"/>')
    rk.append(f'<path d="M{x0 + 2},506 l-14,26 M{x0 + w - 2},506 l14,26" stroke="#1f2937" stroke-width="4"/>')
    for k in range(3):
        bx = x0 + 10 + k * 18
        rk.append(f'<path d="M{bx},528 l-4,10 h16 l-4,-10 Z" fill="#4b5563"/>')
    if launched:
        rk.append(f'<g class="flame"><path d="M{x0 + 4},538 L{xc},640 L{x0 + w - 4},538 Z" fill="#f59e0b"/>'
                  f'<path d="M{x0 + 16},538 L{xc},600 L{x0 + w - 16},538 Z" fill="#fef3c7"/></g>')
    elif boiling:
        for k in range(5):
            rk.append(f'<circle cx="{x0 + w + 8}" cy="262" r="5" fill="#e2e8f0" opacity="0">'
                      f'<animate attributeName="cy" from="264" to="200" dur="2s" begin="{k * .4}s" repeatCount="indefinite"/>'
                      f'<animate attributeName="cx" from="{x0 + w + 6}" to="{x0 + w + 30}" dur="2s" begin="{k * .4}s" repeatCount="indefinite"/>'
                      f'<animate attributeName="opacity" values="0;.75;0" dur="2s" begin="{k * .4}s" repeatCount="indefinite"/>'
                      f'<animate attributeName="r" from="3" to="10" dur="2s" begin="{k * .4}s" repeatCount="indefinite"/></circle>')
    return f'<g class="{"liftoff" if launched else ""}">' + "".join(rk) + "</g>"


def _pad_and_tower(launched):
    out = [f'<rect x="858" y="538" width="132" height="14" fill="#4b5563"/>',
           f'<rect x="880" y="552" width="40" height="10" fill="#111827"/>']
    # strongback / umbilical tower with a lattice
    out.append(f'<line x1="848" y1="120" x2="848" y2="538" stroke="#6b7280" stroke-width="3"/>'
               f'<line x1="862" y1="120" x2="862" y2="538" stroke="#6b7280" stroke-width="3"/>')
    out.append("".join(f'<line x1="848" y1="{y}" x2="862" y2="{y + 18}" stroke="#4b5563" stroke-width="1.5"/>'
                       for y in range(120, 520, 18)))
    if launched:
        for k, (x, d) in enumerate(((870, 0), (930, .6), (900, 1.2), (850, 1.8), (960, 2.4))):
            out.append(f'<circle cx="{x}" cy="556" r="22" fill="#cbd5e1" class="smoke" '
                       f'style="animation-delay:{d}s"/>')
    return "".join(out)


def _key():
    x, y = 24, 362
    rows = [
        f'<rect x="{x - 8}" y="{y - 24}" width="402" height="236" rx="8" fill="{C["panel"]}" stroke="{C["line"]}"/>',
        _txt(x, y - 4, "KEY", "tag", "start", C["dim"]),
        # temperature scale
        f'<rect x="{x}" y="{y + 10}" width="150" height="10" rx="5" fill="url(#gTemp)"/>',
        _txt(x + 160, y + 20, "gas 300 K → 450 K limit", "s"),
        # molecules
        f'<circle cx="{x + 8}" cy="{y + 44}" r="5" fill="{C["o2"]}"/><circle cx="{x + 24}" cy="{y + 44}" r="5" fill="{C["n2"]}"/>',
        _txt(x + 40, y + 49, "O₂ and N₂ molecules", "s"),
        # valves
        _valve(x + 8, y + 76, True, name="example"), _valve(x + 34, y + 76, False, name="example"),
        _txt(x + 52, y + 81, "valve open / closed", "s"),
        # liquid flow
        _pipe(f"M{x},{y + 104} H{x + 40}", C["lox"], 5, flow=True),
        _txt(x + 52, y + 109, "liquid being pumped", "s"),
        # SSSF vs transient
        _txt(x, y + 140, "STEADY FLOW", "tag", "start", C["dim"]),
        _txt(x + 112, y + 140, "device: dm/dt = 0", "s"),
        _txt(x, y + 166, "TANK", "tag", "start", C["warn"]),
        _txt(x + 112, y + 166, "transient: dm/dt ≠ 0", "s"),
        # state points
        _state_pt("1", x + 10, y + 192),
        _txt(x + 30, y + 197, "state points, see THERMO VIEW", "s"),
    ]
    return "".join(rows)


# ---------------------------------------------------------------------------
def render(plant, warnings=(), launched=False, tripped=False, go=False):
    """Full standalone HTML page (used for screenshots and as a fallback)."""
    return _page("\n".join(render_parts(plant, warnings, launched, tripped, go)))


_component = None


def show(plant, warnings=(), launched=False, tripped=False, go=False, key="plant_diagram"):
    """Draw the plant in Streamlit as a persistent component.

    The frame is created once; each tick only sends the SVG pieces, and the
    browser swaps the ones that changed. No reload, no flicker.
    """
    global _component
    import os
    import streamlit.components.v1 as components
    if _component is None:
        _component = components.declare_component(
            "lox_diagram", path=os.path.join(os.path.dirname(__file__), "diagram_component"))
    _component(parts=render_parts(plant, warnings, launched, tripped, go), key=key, default=None)


def render_parts(plant, warnings=(), launched=False, tripped=False, go=False):
    """The drawing as a list of SVG snippets in drawing order."""
    s = plant.state()
    c, cfg, f = plant.controls, plant.cfg, s["flows"]
    on = c.plant_on and f["production"] > 0
    dev = plant.device_results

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
    vcls = "vp" if pv else "v"
    purity = sep["purity"]
    T_out = comp["stage_T_out"]
    T_max = max(T_out)
    prod_rate = sum(sep["product"].values()) * scale

    store_frac = s["store_total"] / cfg.storage_capacity
    lox_frac = s["rkt_lox_total"] / cfg.rocket_lox_capacity
    rp1_frac = s["rkt_RP1"] / cfg.rocket_rp1_capacity
    # after liftoff the umbilicals are gone: fill lines stop and valves close
    lox_pump_on = f["lox_pump"] > 1e-6 and not launched
    rp1_pump_on = f["rp1_pump"] > 1e-6 and not launched
    boiling = f["boil_rocket"] > 1e-6 and not launched
    starved = any("starved" in m for _, m in warnings)

    parts = [STYLE + DEFS]

    # --- alarm strip --------------------------------------------------------
    lamps = [
        ("COMPRESSOR HIGH T", "alarm" if T_max > T_LIMIT else ("warn" if T_max > T_NEAR else "off")),
        ("COMPRESSOR TRIP", "alarm" if tripped else "off"),
        ("O₂ BELOW 99.5%", "warn" if (on and purity < 0.995) else "off"),
        ("STORAGE EMPTY" if starved else "STORAGE FULL",
         "warn" if (starved or store_frac >= 0.99) else "off"),
        ("ROCKET BOIL-OFF", "warn" if (boiling and not lox_pump_on) else "off"),   # matches the game warning
        ("LIFTOFF" if launched else ("GO FOR LAUNCH" if go else "LAUNCH: NO-GO"),
         "ok" if (launched or go) else "off"),
    ]
    lw = (W_VIEW - 20 - 5 * 6) / 6
    parts.append("".join(_lamp(10 + k * (lw + 6), 8, lw, lab, lvl) for k, (lab, lvl) in enumerate(lamps)))

    # --- process row: intake -> compressor stages -> separator -> liquefier -----
    Y = 190
    row = []
    if pv:
        row.append(_txt(400, 70, "PLANT OFF · DIMMED DRAWING PREVIEWS YOUR SETTINGS", "tag", "middle", C["dim"]))
    row.append(_txt(53, 100, "AIR IN", "t", "middle"))
    row.append(_intake(on))
    row.append(_txt(53, 270, f"{c.air_mdot:.1f} kg/s", vcls, "middle"))
    row.append(_txt(53, 290, f"{c.inlet_T:.0f} K", vcls, "middle"))

    # compressor train, one casing per stage, a cooler after each
    n = c.n_stages
    zx0, zx1 = 112, 492
    u = (zx1 - zx0) / n
    r = min(30, u * 0.14 + 9)          # casings shrink as stages are added
    T_in = [c.inlet_T] + [(300.0 if c.intercool else T_out[i]) for i in range(n - 1)]
    row.append(_txt((zx0 + zx1) / 2 - 10, 100, f"COMPRESSOR · {n} STAGE{'S' if n > 1 else ''}", "t", "middle"))
    x_prev = 84
    for i in range(n):
        cx = zx0 + u * i + r + 2
        cooled = c.intercool or i == n - 1
        # gas into this stage, coloured by its temperature
        row.append(_pipe(f"M{x_prev},{Y} H{cx - r}", tcol(T_in[i])))
        x_out = cx + r
        if cooled:
            c0, c1 = x_out + 10, zx0 + u * (i + 1) - 8
            row.append(_pipe(f"M{x_out},{Y} H{c0}", tcol(T_out[i])))
            row.append(_cooler(c0, c1, Y, on, label=(c1 - c0 >= 46)))
            x_prev = c1
        else:
            x_prev = x_out
        row.append(_stage(i, cx, Y, r, T_out[i], on, pv))
    row.append(_pipe(f"M{x_prev},{Y} H512", tcol(300.0)))
    # state points 1, 2 (hottest discharge, before the last cooler), 3 (into separator)
    row.append(_state_pt("1", 100, Y + 34))
    cx_last = zx0 + u * (n - 1) + r + 2
    row.append(_state_pt("2", cx_last + r + 14, Y - 26))
    row.append(_state_pt("3", 498, Y - 30))
    row.append(_valve(96, Y, on, name="Air inlet"))

    # separator (twin pellet beds) and its nitrogen vent
    row.append(_txt(552, 100, "SEPARATOR", "t", "middle"))
    row.append(_pipe("M600,137 H628 V58 H652", C["n2"] if on else C["line"], 6))
    row.append('<path id="p_vent" d="M600,137 H628 V58 H652" fill="none"/>')
    row.append(_valve(628, 96, on, vertical=True, name="Nitrogen vent"))
    row.append(_txt(660, 63, "N₂ VENT (W)", "s"))
    row.append(_separator(on))
    pur_col = C["dim"] if pv else (C["ok"] if purity >= 0.995 else C["warn"])
    row.append(_txt(556, 278, f"in {comp['P_exit'] / 1e5:.1f} bar", vcls, "middle"))
    row.append(_txt(556, 297, f"O₂ {purity:.1%}", vcls, "middle", None if pv else pur_col))

    # product gas to the cold box
    row.append(_pipe(f"M600,{Y} H652", C["o2"] if on else C["line"]))
    row.append(f'<path id="p_prod" d="M600,{Y} H652" fill="none"/>')
    row.append(_state_pt("4", 626, Y - 30))
    row.append(_txt(706, 100, "LIQUEFIER", "t", "middle"))
    row.append(_coldbox(on))
    row.append(_txt(706, 280, f"{prod_rate * 3600:,.0f} kg/h", vcls, "middle"))

    # power bars: share of the plant's total power, one per device
    W = [comp["W_in"] * scale, sep["W_in"] * scale, liq["W_in"] * scale]
    Wt = sum(W) or 1.0
    row.append(_bar(112, 307, 260, W[0] / Wt, W[0] / 1e3, pv))
    row.append(_bar(506, 307, 40, W[1] / Wt * 2, W[1] / 1e3, pv))
    row.append(_bar(652, 307, 34, W[2] / Wt * 1.3, W[2] / 1e3, pv))
    for x, lab in ((290, "STEADY FLOW"), (556, "STEADY FLOW"), (706, "STEADY FLOW")):
        row.append(_txt(x, 333, lab, "tag", "middle", C["dim"]))
    parts.append(f'<g class="{"pv" if pv else ""}">' + "".join(row) + "</g>")

    # molecules ride on top of the gas pipes
    mol = []
    if on:
        speed = max(1.2, 3.5 - c.air_mdot * 0.25)
        mol.append('<path id="p_air" d="M84,190 H112" fill="none"/>')
        mol.append(_molecules("p_air", 4, 0.21, speed * 0.4, 1))
        mol.append(_molecules("p_prod", 5, purity, speed * 0.5, 2))
        w = sep["waste"]
        nw = w["O2"] / 0.032 + w["N2"] / 0.028
        mol.append(_molecules("p_vent", 9, (w["O2"] / 0.032) / nw if nw > 0 else 0, speed * 0.9, 3))
    parts.append("".join(mol))

    # --- liquid side: storage, pumps, rocket ---------------------------------
    liq_parts = []
    # liquefier -> storage
    liq_parts.append(_pipe("M780,260 V344 H740 V360", C["lox"] if on else C["line"], 5, flow=on))
    liq_parts.append(_state_pt("5", 808, 284))
    liq_parts.append(_valve(780, 318, on, vertical=True, name="Liquefier outlet"))
    liq_parts.append(_dewar(store_frac, max(s["store_total"], 0.0), store_frac >= 0.99))
    liq_parts.append(_txt(650, 380, "LOX STORAGE", "t", "end"))
    liq_parts.append(_txt(650, 402, "TANK · TRANSIENT", "tag", "end", C["warn"]))
    # storage -> LOX pump -> rocket LOX tank
    liq_parts.append(_pipe("M760,530 H790", C["lox"] if lox_pump_on else C["line"], 5, flow=lox_pump_on))
    liq_parts.append(_pipe("M820,530 H830 V300 H872", C["lox"] if lox_pump_on else C["line"], 5, flow=lox_pump_on))
    liq_parts.append(_pump(805, 530, lox_pump_on))
    liq_parts.append(_valve(830, 372, lox_pump_on, vertical=True, name="LOX fill"))
    liq_parts.append(_state_pt("6", 810, 440))
    liq_parts.append(_txt(820, 570, "LOX PUMP · " + (f"{f['lox_pump']:.1f} kg/s" if lox_pump_on else "off"),
                          "s", "end", C["accent"] if lox_pump_on else None))
    # kerosene tank -> pump -> rocket RP-1 tank
    liq_parts.append(f'<rect x="440" y="514" width="150" height="46" rx="23" fill="url(#gRp1)" stroke="#1b2330" stroke-width="2"/>')
    liq_parts.append(_txt(515, 502, "KEROSENE (RP-1)", "t", "middle"))
    liq_parts.append(_pipe("M590,537 H600", C["rp1"] if rp1_pump_on else C["line"], 5, flow=rp1_pump_on))
    liq_parts.append(_pipe("M630,537 H640 V584 H842 V470 H872", C["rp1"] if rp1_pump_on else C["line"], 5,
                           flow=rp1_pump_on))
    liq_parts.append(_pump(615, 537, rp1_pump_on, r=13))
    liq_parts.append(_valve(842, 500, rp1_pump_on, vertical=True, name="Kerosene fill"))
    liq_parts.append(_txt(612, 574, "pump", "s", "middle"))
    parts.append("".join(liq_parts))

    # --- Falcon 9 on its pad (rocket is its own group so it can lift off) ----
    parts.append(_pad_and_tower(launched))
    parts.append(_rocket(lox_frac, rp1_frac, launched, boiling))
    parts.append(_txt(966, 324, f"{lox_frac:.0%}", "v", "middle")
                 + _txt(966, 344, "LOX", "s", "middle")
                 + _txt(966, 454, f"{rp1_frac:.0%}", "v", "middle", C["rp1"])
                 + _txt(966, 474, "RP-1", "s", "middle")
                 + _txt(918, 76, "FALCON 9", "t", "middle")
                 + _txt(924, 584, "TANK · TRANSIENT", "tag", "middle", C["warn"]))

    parts.append(_key())
    return parts


def _page(svg):
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
<style>html,body{{margin:0;background:{C['bg']};}} svg{{width:100%;height:auto;display:block}}</style></head><body>
<svg viewBox="0 0 {W_VIEW} {H_VIEW}" xmlns="http://www.w3.org/2000/svg">{svg}</svg>
</body></html>"""
