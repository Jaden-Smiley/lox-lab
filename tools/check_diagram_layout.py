"""Find overlapping text in the plant drawing across many plant states.

For every label it samples points inside the glyph area and tests them against
every other label and against every piece of equipment using the browser's own
geometry (isPointInFill / isPointInStroke), so pipes, casings and tanks are
tested by their real outline, not a bounding box.

  * text over text                       -> overlap
  * text crossing a pipe or outline      -> overlap
  * text partly over a filled shape      -> overlap
  * text fully on a panel (lamp, key)    -> fine (it's a label on a background)
  * text marked data-over="1"            -> deliberately drawn on equipment (e.g. tank mass)

Run:  python tools/check_diagram_layout.py        (prints problems, exit 1 if any)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from loxlab import diagram, game                    # noqa: E402
from loxlab.plant import Controls, Plant            # noqa: E402

PROBE = r"""() => {
  const svg = document.querySelector('svg');
  if (svg.pauseAnimations) { svg.pauseAnimations(); svg.setCurrentTime(0); }
  document.getAnimations().forEach(a => { a.pause(); a.currentTime = 0; });
  const vis = e => { for (let n = e; n && n !== svg; n = n.parentNode) {
      const cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) return false; }
    return true; };
  const skip = e => e.closest('defs,pattern,clipPath,title') || e.querySelector('animateMotion')
                    || e.closest('.liftoff') || e.closest('.smoke') || e.closest('.flame');
  const texts = [...svg.querySelectorAll('text')].filter(t => vis(t) && t.textContent.trim());
  const shapes = [...svg.querySelectorAll('rect,circle,ellipse,path,line,polygon,polyline')]
      .filter(e => !skip(e) && vis(e))
      .map(e => ({e, r: e.getBoundingClientRect(), m: e.getScreenCTM().inverse(), cs: getComputedStyle(e)}));
  const svgBox = svg.getBoundingClientRect();
  const ink = t => { const r = t.getBoundingClientRect();     // glyph area inside the font box
      return {x0: r.left + 1, x1: r.right - 1, y0: r.top + r.height * 0.22, y1: r.bottom - r.height * 0.16}; };
  const pts = b => { const out = [];
      for (let i = 0; i <= 8; i++) for (let j = 0; j <= 3; j++)
        out.push([b.x0 + (b.x1 - b.x0) * i / 8, b.y0 + (b.y1 - b.y0) * j / 3]);
      return out; };
  const issues = [];
  const boxes = texts.map(t => ({t, b: ink(t)}));
  // labels that leave the drawing
  for (const {t, b} of boxes)
    if (b.x0 < svgBox.left - 1 || b.x1 > svgBox.right + 1 || b.y0 < svgBox.top - 1 || b.y1 > svgBox.bottom + 1)
      issues.push(`OUTSIDE  "${t.textContent}"`);
  // text vs text
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i].b, c = boxes[j].b;
    if (a.x0 < c.x1 && c.x0 < a.x1 && a.y0 < c.y1 && c.y0 < a.y1)
      issues.push(`TEXT/TEXT  "${boxes[i].t.textContent}"  x  "${boxes[j].t.textContent}"`);
  }
  // text vs equipment
  for (const {t, b} of boxes) {
    if (t.dataset.over) continue;
    const P = pts(b);
    for (const {e: s, r, m, cs} of shapes) {
      if (r.right < b.x0 - 2 || r.left > b.x1 + 2 || r.bottom < b.y0 - 2 || r.top > b.y1 + 2) continue;
      const hasFill = cs.fill !== 'none' && parseFloat(cs.fillOpacity) > 0.05;
      const hasStroke = cs.stroke !== 'none' && parseFloat(cs.strokeWidth) > 0;
      let inFill = 0, onStroke = 0;
      for (const [x, y] of P) {
        const q = new DOMPoint(x, y).matrixTransform(m);
        if (hasFill && s.isPointInFill(q)) inFill++;
        if (hasStroke && s.isPointInStroke(q)) onStroke++;
      }
      const label = s.tagName + (s.getAttribute('class') ? '.' + s.getAttribute('class') : '');
      if (onStroke > 0 && inFill < P.length)
        issues.push(`TEXT/LINE  "${t.textContent}"  x  ${label} (${onStroke} pts)`);
      else if (inFill > 0 && inFill < P.length)
        issues.push(`TEXT/SHAPE "${t.textContent}"  x  ${label} (${inFill}/${P.length} pts)`);
    }
  }
  return [...new Set(issues)];
}"""


def states():
    """Plant states that exercise every label position and the widest numbers."""
    out = []

    def run(name, h=0.5, **kw):
        p = Plant(controls=Controls(**kw))
        if h:
            p.step(h * 3600)
        out.append((name, p, {}))
        return p

    run("off preview", h=0)
    for n in (1, 2, 3, 4):
        for ic in (True, False):
            for pr in (3.0, 6.0, 10.6):
                run(f"on n={n} ic={ic} pr={pr}", plant_on=True, n_stages=n, intercool=ic, pressure_ratio=pr)
    run("max air, max recovery", plant_on=True, air_mdot=10.0, recovery=0.95, n_stages=4, pressure_ratio=14.0)
    run("min air, min recovery", plant_on=True, air_mdot=1.0, recovery=0.4, pressure_ratio=2.0)
    run("hot intake, low pressure", plant_on=True, inlet_T=320.0, inlet_P=0.8 * 101325)
    for n in (1, 2, 3, 4):
        p = Plant(controls=Controls(plant_on=False, pressure_ratio=14.0, n_stages=n, intercool=False))
        out.append((f"tripped n={n}", p, {"tripped": True}))
    # storage full, LOX pump at max, rocket loading / boil-off / go / liftoff
    p = Plant(controls=Controls(plant_on=True, air_mdot=10.0, recovery=0.95, n_stages=3, pressure_ratio=10.6))
    p.set_initial_storage(30_000)
    p.step(600)
    out.append(("storage full", p, {}))
    p = Plant(controls=Controls(lox_pump_on=True, lox_pump_mdot=40.0))
    p.step(600)
    out.append(("pump starved", p, {}))
    p = Plant(controls=Controls(plant_on=True, pressure_ratio=10.6, n_stages=3, recovery=0.95,
                                air_mdot=8.0, rp1_pump_on=True))
    p.step(3.3 * 3600)
    p.set_controls(plant_on=False, lox_pump_on=True, lox_pump_mdot=40.0)
    p.step(300)
    out.append(("loading", p, {}))
    p.set_controls(lox_pump_on=False)
    p.step(1800)
    out.append(("boil-off", p, {}))
    p.set_controls(lox_pump_on=True)
    for _ in range(600):                      # bounded: stop if storage runs dry first
        if p.state()["rkt_lox_total"] >= 0.995 * p.cfg.rocket_lox_capacity:
            break
        p.step(60)
    out.append(("go", p, {"go": True}))
    out.append(("liftoff", p, {"go": True, "launched": True}))
    return out


def check(width=1000):
    from playwright.sync_api import sync_playwright
    problems = {}
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(viewport={"width": width, "height": 700})
        for name, plant, kw in states():
            html = diagram.render(plant, game.warnings(plant), **kw)
            pg.set_content(html)
            pg.wait_for_timeout(150)
            found = pg.evaluate(PROBE)
            if found:
                problems[name] = found
        b.close()
    return problems


if __name__ == "__main__":
    probs = check()
    for name, items in probs.items():
        print(f"== {name}")
        for it in items:
            print("   ", it)
    print("no overlaps" if not probs else f"{sum(map(len, probs.values()))} overlaps in {len(probs)} states")
    sys.exit(1 if probs else 0)
