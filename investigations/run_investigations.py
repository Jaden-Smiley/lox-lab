"""Parameter investigations for the AME 310 report.

Run from the repo root:   python -m investigations.run_investigations
Writes figures to investigations/figures/ and every number quoted in the
report to investigations/results.json.

Steady-flow studies (1-4) evaluate the SSSF device models directly, per kg of
product. Transient studies (5) integrate the full plant with Plant.step().
"""

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from loxlab import devices as dv
from loxlab import properties as pr
from loxlab.plant import Plant, Config, Controls

HERE = os.path.dirname(os.path.abspath(__file__))
FIG = os.path.join(HERE, "figures")
os.makedirs(FIG, exist_ok=True)

# Print-friendly style shared by every figure
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.titlesize": 11,
    "axes.titleweight": "bold", "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.alpha": 0.3, "figure.dpi": 150, "savefig.bbox": "tight",
    "legend.frameon": False,
})
C = dict(comp="#7c3aed", sep="#059669", liq="#0284c7", pump="#d97706",
         lox="#0284c7", rkt="#1d4ed8", grey="#6b7280", red="#dc2626", amber="#d97706")
KWH = 3.6e6
results = {}


def specific(**kw):
    """Per-kg figures for one steady operating point (1 kg/s of air basis)."""
    c = Controls(**kw)
    comp = dv.compressor(c.air_mdot, c.pressure_ratio, c.eta_compressor,
                         c.n_stages, c.intercool, aftercool=True)
    sep = dv.separator(c.air_mdot, comp["P_exit"], c.recovery, c.eta_separator)
    liq = dv.liquefier(sep["product"], c.liquefier_fom)
    m_o2 = sep["product"]["O2"]
    m_tot = m_o2 + sep["product"]["N2"]
    return dict(
        purity=sep["purity"], m_o2=m_o2, m_product=m_tot,
        air_per_kg_o2=c.air_mdot / m_o2,
        w_comp=comp["W_in"] / m_o2 / KWH, w_sep=sep["W_in"] / m_o2 / KWH,
        w_liq=liq["W_in"] / m_o2 / KWH,
        w_total=(comp["W_in"] + sep["W_in"] + liq["W_in"]) / m_o2 / KWH,
        T_max=max(comp["stage_T_out"]), comp_w_per_kg_air=comp["W_in"] / c.air_mdot / 1e3,
        wmin_sep=sep["W_min"] / m_o2 / 1e3, wmin_liq=liq["W_min"] / m_o2 / 1e3)


# ---------------------------------------------------------------------------
# Investigation 1: pressure ratio -> purity vs energy
# ---------------------------------------------------------------------------
def inv1():
    PRs = np.linspace(2, 14, 61)
    rows = [specific(air_mdot=1.0, pressure_ratio=p, n_stages=3, recovery=0.8) for p in PRs]
    pur = np.array([r["purity"] for r in rows]) * 100
    wc = np.array([r["w_comp"] for r in rows])
    ws = np.array([r["w_sep"] for r in rows])
    wl = np.array([r["w_liq"] for r in rows])
    pr_spec = float(np.interp(99.5, pur, PRs))

    fig, ax = plt.subplots(figsize=(6.5, 3.8))
    ax.stackplot(PRs, wc, ws, wl, colors=[C["comp"], C["sep"], C["liq"]], alpha=0.85,
                 labels=["Compressor", "Separator", "Liquefier"])
    ax.set_xlabel("Compressor pressure ratio")
    ax.set_ylabel("Work per kg of O₂ delivered (kWh/kg)")
    ax2 = ax.twinx()
    ax2.plot(PRs, pur, color="black", lw=2, label="O₂ purity")
    ax2.axhline(99.5, color=C["red"], ls="--", lw=1)
    ax2.text(13.9, 97.0, "rocket grade 99.5%", color=C["red"], fontsize=8, va="top", ha="right")
    ax2.axvline(pr_spec, color=C["red"], ls=":", lw=1)
    ax2.set_ylabel("Product purity (mol % O₂)")
    ax2.set_ylim(20, 105)
    ax2.spines["right"].set_visible(True)
    ax2.grid(False)
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=4, fontsize=8)
    i_min = int(np.argmin(wc + ws + wl))
    ax.plot(PRs[i_min], (wc + ws + wl)[i_min], "v", color="black", ms=7)
    ax.annotate(f"minimum {(wc+ws+wl)[i_min]:.2f} kWh/kg\nat PR ≈ {PRs[i_min]:.1f}",
                (PRs[i_min], (wc + ws + wl)[i_min]), xytext=(5.0, 0.72), fontsize=8,
                color="white", arrowprops=dict(arrowstyle="-", lw=0.8, color="white"))
    ax.set_ylim(0, 1.3)
    ax.set_title(f"1 · Energy is lowest at PR ≈ {PRs[i_min]:.0f}, "
                 f"but rocket grade needs {pr_spec:.2f}")
    fig.savefig(os.path.join(FIG, "inv1_pressure_ratio.png")); plt.close(fig)

    at = lambda p: specific(air_mdot=1.0, pressure_ratio=p, n_stages=3, recovery=0.8)
    a6, a105 = at(6.0), at(10.5)
    results["inv1"] = dict(
        pr_for_rocket_grade=round(pr_spec, 2),
        pr6=dict(purity=a6["purity"], w_total=a6["w_total"], w_comp=a6["w_comp"],
                 w_sep=a6["w_sep"], w_liq=a6["w_liq"]),
        pr10_5=dict(purity=a105["purity"], w_total=a105["w_total"], w_comp=a105["w_comp"],
                    w_sep=a105["w_sep"], w_liq=a105["w_liq"]),
        extra_energy_rocket_grade_pct=(a105["w_total"] / a6["w_total"] - 1) * 100,
        pr_min_energy=float(PRs[i_min]), w_min_energy=float((wc + ws + wl)[i_min]),
        min_purity=float(pur[i_min]),
        premium_over_min_pct=(a105["w_total"] / float((wc + ws + wl)[i_min]) - 1) * 100)


# ---------------------------------------------------------------------------
# Investigation 2: compressor staging and intercooling
# ---------------------------------------------------------------------------
def inv2():
    PR = 10.5
    stages = [1, 2, 3, 4]
    w_ic = [dv.compressor(1.0, PR, 0.85, n, True)["W_in"] / 1e3 for n in stages]
    w_no = [dv.compressor(1.0, PR, 0.85, n, False)["W_in"] / 1e3 for n in stages]
    t_ic = [max(dv.compressor(1.0, PR, 0.85, n, True)["stage_T_out"]) for n in stages]
    t_no = [max(dv.compressor(1.0, PR, 0.85, n, False)["stage_T_out"]) for n in stages]
    # isothermal limit: w = R T ln(PR) (ideal, reversible)
    w_iso = pr.AIR["R"] * pr.T0 * np.log(PR) / 1e3

    fig, (a, b) = plt.subplots(1, 2, figsize=(7.5, 3.4))
    x = np.arange(len(stages)); wdt = 0.38
    a.bar(x - wdt / 2, w_no, wdt, color=C["grey"], label="No intercooling")
    a.bar(x + wdt / 2, w_ic, wdt, color=C["comp"], label="Intercooled to 300 K")
    a.axhline(w_iso, color="black", ls="--", lw=1, label="Reversible isothermal")
    a.set_xticks(x, [str(s) for s in stages]); a.set_xlabel("Number of stages")
    a.set_ylabel("Compressor work (kJ per kg air)"); a.legend(fontsize=8, loc="upper left", ncol=1)
    a.set_ylim(0, max(w_no) * 1.55)
    b.bar(x - wdt / 2, t_no, wdt, color=C["grey"])
    b.bar(x + wdt / 2, t_ic, wdt, color=C["comp"])
    b.axhline(450, color=C["red"], ls="--", lw=1)
    b.text(3.72, 450, "450 K\nlimit", ha="left", va="center", color=C["red"], fontsize=8, clip_on=False)
    b.set_xticks(x, [str(s) for s in stages]); b.set_xlabel("Number of stages")
    b.set_ylabel("Peak discharge temperature (K)"); b.set_ylim(250, max(t_no) * 1.08)
    fig.suptitle(f"2 · Staging and intercooling at PR = {PR}", fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "inv2_staging.png")); plt.close(fig)
    results["inv2"] = dict(PR=PR, stages=stages, w_intercooled_kJkg=w_ic, w_no_ic_kJkg=w_no,
                           Tmax_intercooled=t_ic, Tmax_no_ic=t_no, w_isothermal_kJkg=w_iso,
                           saving_1_to_3_pct=(1 - w_ic[2] / w_ic[0]) * 100)


# ---------------------------------------------------------------------------
# Investigation 3: O2 recovery
# ---------------------------------------------------------------------------
def inv3():
    R = np.linspace(0.4, 0.95, 23)
    rows = [specific(air_mdot=1.0, pressure_ratio=10.5, n_stages=3, recovery=r) for r in R]
    fig, a = plt.subplots(figsize=(6.5, 3.6))
    a.stackplot(R, [r["w_comp"] for r in rows], [r["w_sep"] for r in rows],
                [r["w_liq"] for r in rows], colors=[C["comp"], C["sep"], C["liq"]],
                alpha=0.85, labels=["Compressor", "Separator", "Liquefier"])
    a.set_xlabel("O₂ recovery (fraction of feed O₂ captured)")
    a.set_ylabel("Work per kg O₂ (kWh/kg)")
    a2 = a.twinx()
    a2.plot(R, [r["air_per_kg_o2"] for r in rows], color="black", lw=2, label="Air needed")
    a2.set_ylabel("Air drawn in (kg per kg O₂)"); a2.spines["right"].set_visible(True)
    a2.grid(False); a2.set_ylim(0, 12)
    h1, l1 = a.get_legend_handles_labels(); h2, l2 = a2.get_legend_handles_labels()
    a.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=8)
    a.set_title("3 · Low recovery means compressing air you throw away")
    fig.savefig(os.path.join(FIG, "inv3_recovery.png")); plt.close(fig)
    lo, hi = rows[0], rows[-1]
    results["inv3"] = dict(r_lo=float(R[0]), r_hi=float(R[-1]),
                           w_total_lo=lo["w_total"], w_total_hi=hi["w_total"],
                           air_lo=lo["air_per_kg_o2"], air_hi=hi["air_per_kg_o2"],
                           wmin_sep_lo_kJkg=lo["wmin_sep"], wmin_sep_hi_kJkg=hi["wmin_sep"])


# ---------------------------------------------------------------------------
# Investigation 4: what liquefaction costs, and separate-first vs liquefy-all
# ---------------------------------------------------------------------------
def inv4():
    sp = "O2"
    g, l = pr.GAS[sp], pr.LIQ[sp]
    T0, Ts = pr.T0, l["Tsat"]
    q_sens = g["cp"] * (T0 - Ts) / 1e3
    q_lat = l["hfg"] / 1e3
    w_sens = g["cp"] * (T0 * np.log(T0 / Ts) - (T0 - Ts)) / 1e3
    w_lat = l["hfg"] * (T0 - Ts) / Ts / 1e3

    # separate first vs liquefy all air (ideal minimum work, per kg O2)
    w_o2 = pr.mass_fraction_o2_air()
    air_per_o2 = 1.0 / w_o2
    n2_per_o2 = air_per_o2 - 1.0
    liq_all = (dv.specific_min_liquefaction_work("O2")
               + n2_per_o2 * dv.specific_min_liquefaction_work("N2")) / 1e3
    sep_full = dv.min_separation_work(1.0, [0.21, 0.79], 0.21, [1.0], 0.79, [1.0]) \
        / (0.21 * pr.O2["M"]) / 1e3
    sep_first = sep_full + dv.specific_min_liquefaction_work("O2") / 1e3

    fig, (a, b) = plt.subplots(1, 2, figsize=(7.8, 3.5), gridspec_kw=dict(width_ratios=[1, 1]))
    x = np.arange(2); wdt = 0.36
    a.bar(x - wdt / 2, [q_sens, q_lat], wdt, color="#93c5fd", label="Heat removed")
    a.bar(x + wdt / 2, [w_sens, w_lat], wdt, color=C["liq"], label="Minimum work")
    for i, (q, w) in enumerate(((q_sens, w_sens), (q_lat, w_lat))):
        a.text(i - wdt / 2, q + 8, f"{q:.0f}", ha="center", fontsize=8)
        a.text(i + wdt / 2, w + 8, f"{w:.0f}", ha="center", fontsize=8)
    a.set_xticks(x, ["Cool gas\n300 K → 90 K", "Condense\nat 90 K"])
    a.set_ylabel("kJ per kg O₂"); a.legend(fontsize=8, loc="upper left")
    a.set_title("Liquefying O₂ (ideal)", fontsize=10)
    a.set_ylim(0, w_lat * 1.18)
    b.bar([0, 1], [sep_first, liq_all], color=[C["sep"], C["grey"]], width=0.5)
    for i, v in enumerate((sep_first, liq_all)):
        b.text(i, v + 25, f"{v:.0f}", ha="center", fontsize=9)
    b.set_xticks([0, 1], ["Separate warm,\nliquefy O₂ only", "Liquefy all air,\nkeep O₂"])
    b.set_ylabel("Minimum work (kJ per kg O₂)")
    b.set_title("Process order (ideal, no recuperation)", fontsize=10)
    b.set_ylim(0, liq_all * 1.15)
    fig.suptitle(f"4 · Cold is expensive: condensing at 90 K is "
                 f"{w_lat/(w_sens+w_lat):.0%} of the minimum work", fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "inv4_liquefaction.png")); plt.close(fig)

    # FOM sensitivity, at the PR 10.5 operating point
    foms = [0.2, 0.35, 0.5]
    tot = {f: specific(air_mdot=1.0, pressure_ratio=10.5, n_stages=3, recovery=0.8,
                       liquefier_fom=f)["w_total"] for f in foms}
    results["inv4"] = dict(q_sens=q_sens, q_lat=q_lat, w_sens=w_sens, w_lat=w_lat,
                           carnot_factor_latent=(T0 - Ts) / Ts,
                           sep_first_kJkg=sep_first, liquefy_all_kJkg=liq_all,
                           ratio=liq_all / sep_first, air_per_kg_o2=air_per_o2,
                           fom_sensitivity_kwhkg={str(k): v for k, v in tot.items()})


# ---------------------------------------------------------------------------
# Investigation 5: when to load the rocket (transient boil-off)
# ---------------------------------------------------------------------------
def inv5():
    cfg = Config()
    T0_launch = 3600.0               # launch 1 h after storage is full (study window)
    leads = [10, 20, 30, 45, 60]     # minutes before T-0 that loading starts
    fig, a = plt.subplots(figsize=(6.5, 3.6))
    out = []
    cmap = plt.get_cmap("Blues")
    for i, lead in enumerate(leads):
        p = Plant(cfg, Controls(plant_on=False))
        # pre-fill storage with 22 t of rocket-grade LOX (ideal start state)
        p.y[0] = 22_000.0 * 0.9957; p.y[1] = 22_000.0 * 0.0043
        p.step(T0_launch - lead * 60)
        p.set_controls(lox_pump_on=True)
        filled_at = None
        ts, ms = [], []
        while p.t < T0_launch:
            p.step(15)
            s = p.state()
            ts.append(p.t / 60); ms.append(s["rkt_lox_total"] / 1000)
            if filled_at is None and s["rkt_lox_total"] >= 0.999 * cfg.rocket_lox_capacity:
                filled_at = p.t
        s = p.state()
        boiled_rkt = sum(s[f"m_boil_{x}"] for x in ("O2", "N2"))
        out.append(dict(lead_min=lead, rocket_lox_at_T0=s["rkt_lox_total"],
                        boiled_total_kg=boiled_rkt, storage_left=s["store_total"],
                        filled=filled_at is not None))
        a.plot(ts, ms, color=cmap(0.35 + 0.6 * i / (len(leads) - 1)), lw=2,
               label=f"start T−{lead} min")
    a.axhline(0.99 * cfg.rocket_lox_capacity / 1000, color=C["red"], ls="--", lw=1)
    a.text(1, 0.99 * cfg.rocket_lox_capacity / 1000 - 1.2, "99% full launch criterion",
           color=C["red"], fontsize=8)
    a.set_xlabel("Time (min, T−0 at 60)"); a.set_ylabel("Rocket LOX (t)")
    a.set_xlim(0, 61); a.legend(fontsize=8, loc="lower right")
    per_min = (out[-1]["boiled_total_kg"] - out[1]["boiled_total_kg"]) / (leads[-1] - leads[1])
    a.set_title(f"5 · Loading takes ~17 min; each extra minute topped off boils ~{per_min:.0f} kg")
    fig.savefig(os.path.join(FIG, "inv5_loading.png")); plt.close(fig)

    # without top-off: how long can a full rocket hold?
    hold_kgps = cfg.rocket_heat_leak / pr.LIQ["O2"]["hfg"]
    hold_min = 0.01 * cfg.rocket_lox_capacity / hold_kgps / 60

    # storage insulation during a 6 h production run
    leaks = [500, 2000, 5000, 10000]
    ins = []
    for q in leaks:
        p = Plant(Config(storage_heat_leak=q), Controls(pressure_ratio=10.5, n_stages=3))
        p.step(6 * 3600)
        s = p.state()
        ins.append(dict(leak_W=q, boiled_kg=s["m_boil_O2"] + s["m_boil_N2"],
                        made_kg=s["m_made_O2"] + s["m_made_N2"]))
    results["inv5"] = dict(loads=out, boiloff_per_extra_min_kg=per_min, rocket_boiloff_kgps=hold_kgps,
                           hold_without_topoff_min=hold_min, storage_insulation=ins)


# ---------------------------------------------------------------------------
# Validation figure: conservation over a mission, solver convergence
# ---------------------------------------------------------------------------
def validation_fig():
    from loxlab import validation as val
    p = Plant(Config(), Controls(pressure_ratio=10.5, n_stages=3))
    ts, em, ee = [], [], []
    for k in range(48):
        if k == 36:
            p.set_controls(lox_pump_on=True, rp1_pump_on=True)
        p.step(600)
        ts.append(p.t / 3600)
        em.append(max(val.mass_balance(p).values()))
        ee.append(val.energy_balance(p))
    eps = np.finfo(float).eps
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.8, 3.3))
    a.semilogy(ts, np.maximum(em, eps), color=C["lox"], lw=2, label="Mass (worst species)")
    a.semilogy(ts, np.maximum(ee, eps), color=C["amber"], lw=2, label="Energy (first law)")
    a.axhline(eps, color=C["grey"], ls=":", lw=1)
    a.text(0.2, eps * 0.25, "machine precision", fontsize=8, color=C["grey"])
    a.axvline(6, color="black", ls="--", lw=0.8)
    a.text(6.1, 1e-10, "pumps on", fontsize=8)
    a.set_ylim(1e-17, 1e-8); a.set_xlabel("Mission time (h)")
    a.set_ylabel("Relative imbalance"); a.legend(fontsize=8, loc="upper left")
    a.set_title("Conservation over a full mission", fontsize=10)

    rtols = [1e-3, 1e-4, 1e-5, 1e-6, 1e-7, 1e-8, 1e-9]
    ref = val.reference_mission(Config(rtol=1e-11, max_step=5)).state()["rkt_lox_total"]
    errs = [abs(val.reference_mission(Config(rtol=r, max_step=30)).state()["rkt_lox_total"] - ref)
            / ref for r in rtols]
    b.loglog(rtols, np.maximum(errs, eps), "o-", color=C["comp"], lw=2)
    b.set_xlabel("Solver relative tolerance"); b.set_ylabel("Error in rocket LOX at T−0")
    b.invert_xaxis(); b.set_title("Solver convergence (RK45)", fontsize=10)
    fig.suptitle("Validation", fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "validation.png")); plt.close(fig)
    results["validation"] = dict(max_mass_err=float(max(em)), max_energy_err=float(max(ee)),
                                 rtol=rtols, conv_err=[float(e) for e in errs],
                                 liquefier=val.check_liquefier_vs_real_gas())


if __name__ == "__main__":
    for f in (inv1, inv2, inv3, inv4, inv5, validation_fig):
        f()
        print("done", f.__name__)
    with open(os.path.join(HERE, "results.json"), "w") as fh:
        json.dump(results, fh, indent=2, default=float)
    print(json.dumps(results, indent=1, default=float)[:6000])
