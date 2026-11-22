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

## Layout

```
loxlab/properties.py   ideal-gas and saturation data
loxlab/devices.py      compressor, separator, liquefier, pumps (SSSF)
loxlab/plant.py        tanks + time integration (transient), Plant.step()
loxlab/validation.py   conservation and reference checks
tests/                 pytest
```

## Running

```
pip install -r requirements.txt
python -m pytest -q
```
