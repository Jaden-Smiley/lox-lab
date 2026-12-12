"""Play careless-player scenarios in a real browser against a running app.

Start the app first:   streamlit run app.py --server.headless true --server.port 8501
Then:                  python tools/browser_scenarios.py [url]

Each scenario uses real clicks and keys. Afterwards it checks for Streamlit
exceptions, browser console/page errors, a blank plant drawing, a stuck clock,
and clipped metric text. Screenshots of the end of each scenario go to
/tmp/lox_browser/.
"""

import asyncio
import os
import re
import sys
import time

from playwright.async_api import async_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501"
OUT = "/tmp/lox_browser/"
os.makedirs(OUT, exist_ok=True)
RESULTS = []


# ---------------------------------------------------------------------------
async def wait_app(pg, ms=6000):
    await pg.wait_for_timeout(ms)


async def click(pg, name, wait=1200):
    await pg.get_by_role("button", name=name).first.click()
    await pg.wait_for_timeout(wait)


async def switch(pg, label, wait=1200):
    await pg.get_by_role("switch", name=label).locator("xpath=ancestor::label[1]").click()
    await pg.wait_for_timeout(wait)


async def slider_key(pg, label, key, presses=1, wait=1500):
    s = pg.get_by_role("group", name=label, exact=True).locator("input[type=range]").first
    await s.focus()
    for _ in range(presses):
        await pg.keyboard.press(key)
    await pg.wait_for_timeout(wait)


async def pick(pg, testid_label, option, wait=2000):
    await pg.locator('[data-testid="stSelectbox"]').first.click()
    await pg.wait_for_timeout(300)
    await pg.get_by_role("option", name=option).click()
    await pg.wait_for_timeout(wait)


async def radio(pg, label, wait=2500):
    await pg.get_by_text(label, exact=True).first.click()
    await pg.wait_for_timeout(wait)


async def clock(pg):
    c = pg.locator(".clock")
    return (await c.first.inner_text()) if await c.count() else ""


async def health(pg, name, errors, expect_running=False):
    """Collect problems visible in the page right now."""
    probs = []
    n_exc = await pg.locator('[data-testid="stException"]').count()
    if n_exc:
        txt = await pg.locator('[data-testid="stException"]').first.inner_text()
        probs.append(f"Streamlit exception: {txt[:200]}")
    if errors:
        probs += [f"browser error: {e[:200]}" for e in errors]
        errors.clear()
    # the plant drawing must be present and non-empty (when not in comparison mode)
    if await pg.locator('iframe[title*="lox_diagram"]').count():
        fr = pg.frame_locator('iframe[title*="lox_diagram"]').first
        n = await fr.locator("svg#plant > g").count()
        if n < 5:
            probs.append(f"plant drawing nearly empty ({n} groups)")
    # metric text clipped with an ellipsis?
    clipped = await pg.evaluate("""() => [...document.querySelectorAll(
        '[data-testid=stMetricValue] div, [data-testid=stMetricLabel] p, [data-testid=stMetricLabel] div')]
        .filter(e => e.offsetParent && e.scrollWidth > e.clientWidth + 1).map(e => e.innerText)""")
    if clipped:
        probs.append(f"clipped metric text: {clipped}")
    if expect_running:
        a = await clock(pg)
        await pg.wait_for_timeout(2600)
        b = await clock(pg)
        if a == b:
            probs.append(f"clock stuck at {a} while running")
    body = await pg.evaluate("() => document.body.innerText.length")
    if body < 200:
        probs.append("page looks blank")
    if re.search(r"\bnan\b", await pg.evaluate("() => document.body.innerText")):
        probs.append("'nan' visible on the page")
    await pg.screenshot(path=f"{OUT}{name}.png")
    RESULTS.append((name, probs))
    print(f"{'OK  ' if not probs else 'FAIL'} {name}" + ("" if not probs else "\n      " + "\n      ".join(probs)),
          flush=True)


async def new_page(b, errors, w=1440, h=900):
    pg = await b.new_page(viewport={"width": w, "height": h})
    pg.on("pageerror", lambda e: errors.append(f"pageerror {e}"))

    def on_console(m):
        if m.type == "error" and not re.search(r"favicon|fonts\.g|net::ERR|Failed to load resource|"
                                               r"Download the React DevTools|metrics config|deactivating metrics tracking", m.text):
            errors.append(f"console {m.text}")
    pg.on("console", on_console)
    await pg.goto(URL)
    await wait_app(pg)
    got_it = pg.get_by_role("button", name="Got it, let's go")   # close the welcome pop-up
    if await got_it.count():
        await got_it.click()
        await pg.wait_for_timeout(1200)
    return pg


# ---------------------------------------------------------------------------
async def s1_spam_clock(b):
    errors = []
    pg = await new_page(b, errors)
    await radio(pg, "Free Play")                         # no finish line, so the clock keeps going
    await switch(pg, "Plant")
    await click(pg, "▶ RUN", 1500)
    for _ in range(6):                                  # run/pause hammering
        await pg.get_by_role("button", name=re.compile("PAUSE|RUN")).first.click()
        await pg.wait_for_timeout(250)
    for k in ("ArrowRight", "ArrowRight", "ArrowLeft", "End", "Home"):     # warp changes mid-run
        await slider_key(pg, "Time warp (sim time per tick)", k, 1, 400)
    if "RUN" in (await pg.get_by_role("button", name=re.compile("PAUSE|RUN")).first.inner_text()):
        await click(pg, "▶ RUN", 1000)
    await health(pg, "1 spam run-pause-warp", errors, expect_running=True)
    await click(pg, "⏸ PAUSE")
    for _ in range(6):
        await pg.get_by_role("button", name="⏭ Step one tick").click()
        await pg.wait_for_timeout(200)
    await pg.wait_for_timeout(1500)
    await health(pg, "1b step spam", errors)
    await pg.close()


async def s2_switch_while_running(b):
    errors = []
    pg = await new_page(b, errors)
    await click(pg, "⚡ Turn the plant on")
    await click(pg, "▶ RUN", 2000)
    await pick(pg, "MISSION", "03 · LEAN MACHINE")
    await radio(pg, "Free Play")
    await switch(pg, "Plant")
    await click(pg, "▶ RUN", 2000)
    await radio(pg, "Comparison Mode")
    await radio(pg, "Mission Mode")
    await pick(pg, "MISSION", "02 · ROCKET GRADE")
    await health(pg, "2 switch modes/missions mid-run", errors)
    await pg.close()


async def s3_mission4_wrong_then_right(b):
    errors = []
    pg = await new_page(b, errors)
    await pick(pg, "MISSION", "04 · LAUNCH WINDOW")
    await click(pg, "🚀 LAUNCH", 1500)                 # launch with nothing loaded
    scrub = await pg.get_by_text(re.compile("^SCRUB")).count()
    # set up properly
    await slider_key(pg, "Pressure ratio P₂/P₁", "ArrowRight", 46)
    await pg.locator('[data-testid="stNumberInput"] button').last.click(); await pg.wait_for_timeout(1500)
    await slider_key(pg, "Oxygen captured (fraction of O₂ in the air)", "End")
    await slider_key(pg, "Air mass flow ṁ (kg/s)", "ArrowRight", 6)
    await click(pg, "⚡ Turn the plant on")
    await switch(pg, "Kerosene pump")
    await slider_key(pg, "Time warp (sim time per tick)", "ArrowRight", 2, 600)     # 30 min ticks
    await click(pg, "▶ RUN", 1000)
    t0 = time.time()
    while time.time() - t0 < 90:
        st_t = await pg.locator('[data-testid="stMetricValue"]').first.inner_text()
        if float(st_t.replace(",", "")) > 23:
            break
        await pg.wait_for_timeout(1000)
    await click(pg, "⏸ PAUSE")
    await switch(pg, "Plant")                            # off
    await switch(pg, "LOX pump")                         # on
    await slider_key(pg, "Time warp (sim time per tick)", "End", 1, 600)            # 1 h ticks: overfill hard
    await click(pg, "▶ RUN", 1000)
    await health(pg, "3a overfill at 1 h ticks", errors, expect_running=True)
    await click(pg, "⏸ PAUSE")
    go = await pg.get_by_text("GO FOR LAUNCH").count()
    if go:
        await click(pg, "🚀 LAUNCH", 2500)
    lift = await pg.get_by_text("LIFTOFF ✔").count()
    await health(pg, "3b launch after overfill", errors)
    if not scrub:
        RESULTS.append(("3 early launch scrubbed", ["no SCRUB message after launching empty"]))
    if not lift:
        RESULTS.append(("3 liftoff", [f"no liftoff (GO shown: {bool(go)})"]))
    await pg.close()


async def s4_storage_brim(b):
    errors = []
    pg = await new_page(b, errors)
    await radio(pg, "Free Play")
    await pg.get_by_text("Advanced (equipment, intake air, tanks)").click(); await pg.wait_for_timeout(800)
    await slider_key(pg, "Initial LOX in storage (t)", "End")
    await slider_key(pg, "Pressure ratio P₂/P₁", "ArrowRight", 46)
    await switch(pg, "Plant")
    await slider_key(pg, "Time warp (sim time per tick)", "End", 1, 600)
    await click(pg, "▶ RUN", 1000)
    await health(pg, "4 storage full at 1 h ticks", errors, expect_running=True)
    await click(pg, "⏸ PAUSE")
    await pg.close()


async def s5_trip_mid_run(b):
    errors = []
    pg = await new_page(b, errors)
    await radio(pg, "Free Play")
    await switch(pg, "Plant")
    await click(pg, "▶ RUN", 1500)
    await pg.locator('[data-testid="stNumberInput"] button').first.click(); await pg.wait_for_timeout(1500)  # 1 stage
    await slider_key(pg, "Pressure ratio P₂/P₁", "End")
    tripped = await pg.get_by_text(re.compile("COMPRESSOR TRIP")).count()
    await health(pg, "5a trip while running", errors)
    await slider_key(pg, "Pressure ratio P₂/P₁", "Home")
    await switch(pg, "Plant")
    await health(pg, "5b recover after trip", errors, expect_running=True)
    if not tripped:
        RESULTS.append(("5 trip", ["no trip message"]))
    await pg.close()


async def s6_reload_mid_run(b):
    errors = []
    pg = await new_page(b, errors)
    await click(pg, "⚡ Turn the plant on")
    await click(pg, "▶ RUN", 3500)
    url_before = pg.url
    c_before = await clock(pg)
    await pg.reload()
    await wait_app(pg)
    c_after = await clock(pg)
    probs = []
    if c_after.strip() in ("", "T+ 00:00:00"):
        probs.append(f"progress lost on reload ({c_before} -> {c_after})")
    if pg.url == url_before:
        probs.append("restored game kept the same id (shared links would collide)")
    RESULTS.append(("6 reload keeps progress", probs))
    print(f"{'OK  ' if not probs else 'FAIL'} 6 reload keeps progress ({c_before} -> {c_after})"
          + ("" if not probs else "\n      " + "\n      ".join(probs)))
    await health(pg, "6b after reload", errors)
    await pg.close()


async def s7_comparison_broken_cases(b):
    errors = []
    pg = await new_page(b, errors)
    await radio(pg, "Comparison Mode", 3000)
    # case A: 1 stage at the max pressure ratio (trips); case B: tiny plant (never finishes)
    groups = pg.get_by_role("group", name="Pressure ratio P₂/P₁", exact=True)
    await groups.nth(0).locator("input[type=range]").focus(); await pg.keyboard.press("End"); await pg.wait_for_timeout(800)
    st_ = pg.get_by_role("group", name="Compressor stages", exact=True)
    await st_.nth(0).locator("input[type=range]").focus(); await pg.keyboard.press("Home"); await pg.wait_for_timeout(800)
    for lab, key in (("Air mass flow ṁ (kg/s)", "Home"), ("Oxygen captured", "Home"), ("Pressure ratio P₂/P₁", "Home")):
        g = pg.get_by_role("group", name=lab, exact=True)
        await g.nth(1).locator("input[type=range]").focus(); await pg.keyboard.press(key); await pg.wait_for_timeout(800)
    await click(pg, "▶ RUN COMPARISON", 1000)
    for _ in range(60):
        if await pg.locator('[data-testid="stDataFrame"]').count():
            break
        await pg.wait_for_timeout(1000)
    await pg.wait_for_timeout(1500)
    await health(pg, "7 comparison with broken cases", errors)
    await pg.close()


async def s8_small_screen(b):
    errors = []
    for w, h in ((1280, 720), (1024, 700)):
        pg = await new_page(b, errors, w, h)
        await click(pg, "⚡ Turn the plant on")
        await click(pg, "▶ RUN", 3000)
        await health(pg, f"8 laptop {w}x{h}", errors, expect_running=True)
        await pg.close()


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        only = os.environ.get("ONLY")
        for s in (s1_spam_clock, s2_switch_while_running, s3_mission4_wrong_then_right, s4_storage_brim,
                  s5_trip_mid_run, s6_reload_mid_run, s7_comparison_broken_cases, s8_small_screen):
            if only and not s.__name__.startswith(only):
                continue
            try:
                await s(b)
            except Exception as e:                       # noqa: BLE001
                RESULTS.append((s.__name__, [f"script error: {type(e).__name__}: {str(e)[:300]}"]))
                print(f"FAIL {s.__name__}: script error {type(e).__name__}: {str(e)[:300]}", flush=True)
        await b.close()
    bad = [(n, p) for n, p in RESULTS if p]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks clean")
    return bad


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
