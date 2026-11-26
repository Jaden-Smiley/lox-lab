# LOX Lab: a Falcon 9 propellant-plant thermodynamics simulator

AME 310 (Engineering Thermodynamics I) Fall 2026 project. An interactive
virtual lab where you run a pad propellant plant: pull in air, compress it,
separate the oxygen, liquefy it, store it, and load a Falcon 9-style rocket
with LOX and RP-1 before it boils off.

## Physical system

```
atmosphere -> compressor -> separator -> liquefier -> LOX storage -> LOX pump -> rocket LOX tank
 (SSSF)       (SSSF)        (SSSF)       (SSSF)       (transient)     (SSSF)     (transient)
RP-1 farm  -> RP-1 pump -> rocket RP-1 tank
```

Steady-flow devices and transient control volumes are kept separate in the
code: `devices.py` holds the SSSF models, and `plant.py` integrates the tank
ODEs.

## Modeling assumptions

- Air is ideal gas with constant specific heats, 21% O2 and 79% N2 (argon lumped into N2).
- Compressor: adiabatic stages with equal pressure ratios and isentropic efficiency. Intercoolers and the aftercooler return the gas to 300 K.
- Separator: warm, isothermal (PSA/membrane-style) black box. Its minimum work comes from the ideal-gas entropy of mixing, divided by a second-law efficiency. **Achievable purity vs. feed pressure is an assumed saturating curve** (a game-balance model, not derived physics).
- Liquefier: black box. Its minimum work is the exergy change from gas at 300 K to saturated liquid at 1 atm, found from c_p, T_sat and h_fg alone, then divided by a figure of merit. N2 impurity is handled with its own pure-fluid properties (ideal solution).
- Tanks: vented at 1 atm with uniform, saturated contents. Heat leak causes boil-off at Q / h_fg. Pump work entering the LOX flashes an equal energy's worth of liquid.
- Pumps: incompressible, w = v·ΔP / η.
- Kinetic and potential energy changes are neglected.

## Validation

`python -m loxlab.validation` prints the report; `python -m pytest -q` runs it as tests.

| Check | Result |
|---|---|
| O2 and N2 mass conservation over a full mission | < 1e-13 relative |
| Global first-law balance over a full mission | < 1e-13 relative |
| Isentropic compressor vs PR^((k-1)/k) | exact |
| Full separation W_min vs −RT Σ x ln x | exact |
| Liquefier w_min vs CoolProp real-fluid exergy | O2 0.07%, N2 0.5% |
| Storage tank fill vs analytic solution | < 1e-14 relative |
| Solver tolerance (rtol 1e-6 → 1e-8, half step) | 3e-5 relative change |

## The game

A mission-control dashboard with a main menu of three modes:

- **Mission Mode** runs four missions. Device efficiencies are fixed hardware here, so the player wins by operating the plant well, not by maxing out sliders.
  1. *First Light*: bring the plant online and make 5 t of LOX.
  2. *Rocket Grade*: make 10 t at ≥ 99.5% O₂. That needs a pressure ratio of about 10.25, which means more compressor stages.
  3. *Lean Machine*: make 10 t at ≥ 90% on a 9.0 MWh energy budget. The default settings use 9.5 MWh.
  4. *Launch Window*: fill Falcon 9 with rocket-grade LOX and RP-1, then launch before T+10 h. Go/no-go checks scrub a bad launch, and the flight tank boils off about 0.24 kg/s while it waits.
- **Free Play** has no objectives and unlocks device efficiencies, intake air temperature and pressure, tank heat-leak rates and the initial LOX in storage.
- **Comparison Mode** runs two plant configurations through the same "make a full load, then pump it aboard" scenario. It shows differences in pressure, temperature, mass, volume, work, heat, efficiency, boil-off and conservation error side by side.

Chart tabs show tank masses, power, cumulative work by device, pressure and temperature histories, purity, and a live **energy ledger** (energy in, out and stored, with its closure error). The schematic labels every SSSF device and transient control volume, and a Modeling Assumptions panel explains the model in the app.

**Scoring is engineering-based.** The headline metric is pad 2nd-law efficiency: the minimum (reversible) work for the LOX actually delivered, divided by the work actually spent. It penalizes device losses, boil-off and overproduction. Boil-off fraction and time used are graded too. The compressor **trips offline** if a stage would discharge above 450 K. Warnings fire for a starved LOX pump, a full storage tank throttling the plant, and off-spec purity. A live conservation check is shown on screen.

**Molecules.** The schematic draws the gas streams as moving molecules (blue O₂, gray N₂) in their real proportions. The product stream gets visibly bluer as purity rises, and the vent carries mostly nitrogen.

## Investigations

`python -m investigations.run_investigations` regenerates every figure in `investigations/figures/` and every number quoted in the report (`investigations/results.json`) in about 5 seconds.

1. Compressor pressure ratio vs. purity and energy: energy is lowest at PR ≈ 4, but rocket grade needs PR ≈ 10.25 (+13% energy).
2. Staging and intercooling: three intercooled stages save 21% of the work and stay under the 450 K limit. Staging without intercooling costs slightly *more* work than one stage.
3. O₂ recovery: going from 40% to 95% recovery cuts air flow from 10.7 to 4.5 kg per kg O₂, and total work by 30%.
4. Liquefaction: condensing at 90 K is 78% of the minimum work. Liquefying all the air instead of separating first costs 3.8× more.
5. Loading timing: a full load takes about 17 min, and each extra minute topped off boils about 14 kg. A full tank holds only about 14 min without top-off.

## Layout

```
app.py                 Streamlit user interface only
loxlab/properties.py   ideal-gas and saturation data
loxlab/devices.py      compressor, separator, liquefier, pumps (SSSF)
loxlab/plant.py        tanks + time integration (transient), Plant.step()
loxlab/game.py         missions, launch checks, scoring, warnings, comparison runner
loxlab/diagram.py      animated SVG plant schematic
loxlab/validation.py   conservation and reference checks
tests/                 pytest
```

## Running

```
pip install -r requirements.txt
python -m pytest -q        # validation suite + app tests driving every mode
streamlit run app.py       # the game, opens in your browser (or double-click run.bat on Windows)
```

Package versions in `requirements.txt` are pinned to the versions tested. When deploying on Streamlit Community Cloud, choose Python 3.13 under Advanced settings.
