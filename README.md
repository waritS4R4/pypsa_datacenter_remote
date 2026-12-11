# pypsa_datacenter

Reusable data center flexibility modeling for [PyPSA](https://pypsa.org/).

Extracted and generalized from [Irieo/space-time-optimization](https://github.com/Irieo/space-time-optimization) 
(Riepin & Brown, 2023 — *"Spatio-temporal load shifting for truly clean computing"*).

## What it does

Adds data center subsystems to **any** PyPSA network with:

- **Spatial load shifting** — virtual links transfer compute workload between DC locations  
- **Temporal load shifting** — DSM stores defer workload within each day  
- **24/7 CFE constraints** — hourly carbon-free energy matching  
- **Annual RES matching** — volume-based renewable accounting  
- **Export caps, battery parity, daily conservation** — and more  

No new PyPSA component classes. Everything built from standard Buses, Links, Stores, and Generators.

## Installation

Copy the `pypsa_datacenter/` folder into your project, or install in development mode:

```bash
pip install pypsa   # if not already installed
# Then just copy pypsa_datacenter/ into your project
```

Dependencies: `pypsa`, `pandas`, `numpy` (all standard PyPSA dependencies).

## Quick Start

```python
import pypsa
from pypsa_datacenter import (
    add_datacenter,
    add_virtual_links,
    add_dsm,
    revert_link_signs,
    build_extra_functionality,
)

# Start with any PyPSA network
n = pypsa.Network("my_network.nc")

# 1. Add data centers
add_datacenter(n, name="DC_Denmark", grid_bus="DK1 0", load_mw=100,
               clean_techs=["onwind", "solar"], storage_techs=["battery"])

add_datacenter(n, name="DC_Germany", grid_bus="DE1 0", load_mw=100,
               clean_techs=["onwind", "solar"], storage_techs=["battery"])

dc_names = ["DC_Denmark", "DC_Germany"]

# 2. Add flexibility mechanisms
add_virtual_links(n, dc_names)       # spatial shifting
add_dsm(n, dc_names)                 # temporal shifting
revert_link_signs(n)                 # fix nodal balance

# 3. Build constraint callback and solve
extra_func = build_extra_functionality(
    dc_names=dc_names,
    policy="cfe",              # "ref", "cfe", or "res"
    penetration=1.0,           # 100% CFE target
    flexibility_pct=20,        # ±20% load deviation allowed
    clean_techs=["onwind", "solar"],
    storage_charge_techs=["battery charger"],
    storage_discharge_techs=["battery discharger"],
    spatial_shifting=True,
    temporal_shifting=True,
)

n.optimize(extra_functionality=extra_func, solver_name="highs")
```

## Module Overview

### `components.py` — Add DC subsystems to the network

| Function | Purpose |
|---|---|
| `add_datacenter()` | Add one DC: bus, load, import/export links, RES, storage |
| `add_virtual_links()` | Add lossless virtual links between all DC pairs |
| `add_dsm()` | Add temporal DSM stores and links per DC |
| `revert_link_signs()` | Fix sign on VL/DSM links for correct nodal balance |

### `constraints.py` — Optimization constraints

| Function | Purpose |
|---|---|
| `cfe_constraint()` | Hourly 24/7 carbon-free energy matching |
| `spatial_shift_constraint()` | Bound spatial shifting to ±δ% of load |
| `temporal_shift_constraint()` | Bound temporal shifting to ±δ% of load |
| `combined_shift_constraint()` | Joint spatial+temporal bound (shared budget) |
| `dsm_daily_conservation()` | Daily energy balance (no cross-day deferral) |
| `net_spatial_shift_zero()` | Annual balanced trade between DCs |
| `excess_export_constraint()` | Cap grid exports |
| `annual_res_constraint()` | Annual volume-based RES matching |
| `battery_parity_constraint()` | charger_cap = η × discharger_cap |
| `build_extra_functionality()` | **Builder**: assemble a ready-to-use callback |

### `grid_cfe.py` — Grid carbon intensity

| Function | Purpose |
|---|---|
| `calculate_grid_cfe()` | Compute time-varying grid CFE score after solving |
| `solve_with_cfe_iteration()` | Iteratively solve with CFE feedback loop |

### `palettes.py` — Technology palettes and load profiles

| Function | Purpose |
|---|---|
| `palette()` | Get tech lists for p1/p2/p3 palettes |
| `load_profile()` | Generate baseload/industry load profiles |

### `ukpn_profiles.py` — UKPN data center load profiles

| Function | Purpose |
|---|---|
| `ukpn_load_profile()` | Generate normalised DC load profiles from UKPN data |

Six profiles derived from UKPN Open Data: `flat`, `standard`, `colocated`,
`variable`, `weekday_night`, `weekend_boost`. See [`data/UKPN_DC_profiles_analysis.md`](data/UKPN_DC_profiles_analysis.md) for methodology.

## Key Parameters

| Parameter | Type | Description |
|---|---|---|
| `load_mw` | float | Nominal DC load (MW) |
| `flexibility_pct` | float | Max load deviation 0–40 (%) |
| `policy` | str | `"ref"` / `"cfe"` / `"res"` |
| `penetration` | float | Target clean fraction (0.0–1.0) |
| `clean_techs` | list | Carriers counted as clean |
| `storage_techs` | list | `["battery"]`, `["battery", "hydrogen"]` |
| `spatial_shifting` | bool | Enable virtual links |
| `temporal_shifting` | bool | Enable DSM |
| `excess_share` | float | Max export as fraction of load (0.0 = none) |
| `netshift_zero` | bool | Require annual balanced spatial trade |

## Examples

See the [`examples/`](examples/) folder:

- [`example_3dc.py`](examples/example_3dc.py) — self-contained script: toy 3-bus network with 3 data centers  
- [`tutorial.ipynb`](examples/tutorial.ipynb) — full multi-DC tutorial notebook  
- [`cfe_single_dc.ipynb`](examples/cfe_single_dc.ipynb) — single-DC CFE comparison  
- [`dc_flexibility.ipynb`](examples/dc_flexibility.ipynb) — temporal and spatial flexibility without CFE  
- [`profile_comparison.ipynb`](examples/profile_comparison.ipynb) — UKPN load profiles × policy comparison  
- [`ukpn_profiles.ipynb`](notebooks/ukpn_profiles.ipynb) — import UKPN profiles into a PyPSA network or script

Pre-run notebooks with outputs are in [`examples/executed/`](examples/executed/).

```bash
cd pypsa_datacenter
python examples/example_3dc.py
```

## How it Works

Each data center is modeled as a subsystem of standard PyPSA components:

```
Grid ←─[import link]─← DC Bus ←─ [local RES generators]
                         │
                   [Battery / H2 Storage]
                         │
          ┌──────────────┼──────────────┐
     Temporal Shift              Spatial Shift
     (DSM store)              (Virtual links)
          │                         │
          │                    Other DCs
          │
 DC Bus ─→ [export link] ─→ Grid
```

**Virtual links** carry compute workload (not electricity) — no losses, no Kirchhoff's laws.  
**DSM stores** represent deferred computation — bounded by daily conservation.  
Link `sign = -1` on VL/DSM corrects PyPSA's nodal balance accounting.

## Citation

If you use this in research, please cite the original paper:

```bibtex
@article{riepin2023,
    title={Spatio-temporal load shifting for truly clean computing},
    author={Riepin, Iegor and Brown, Tom},
    year={2023}
}
```

## License

MIT
