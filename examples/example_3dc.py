#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""
Example: Model 3 data centers with spatial & temporal flexibility on a
simple PyPSA network.

This example creates a toy 3-bus network from scratch (no PyPSA-Eur needed)
and demonstrates the full pypsa_datacenter workflow.

Requirements:
    pip install pypsa pandas numpy

Usage:
    python example_3dc.py
"""

import pypsa
import numpy as np
import pandas as pd

# Import the standalone package
from pypsa_datacenter import (
    add_datacenter,
    add_virtual_links,
    add_dsm,
    revert_link_signs,
    build_extra_functionality,
    load_profile,
)


def main():
    # ==================================================================
    # 1. Create a simple 3-bus power system
    # ==================================================================
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2025-01-01", periods=24 * 7, freq="h"))
    n.snapshot_weightings.loc[:, :] = 1.0

    # Three grid buses
    for bus in ["Bus_DK", "Bus_DE", "Bus_PT"]:
        n.add("Bus", bus)

    # Transmission lines
    n.add("Line", "DK-DE", bus0="Bus_DK", bus1="Bus_DE", s_nom=1000, x=0.1, r=0.01)
    n.add("Line", "DE-PT", bus0="Bus_DE", bus1="Bus_PT", s_nom=500, x=0.2, r=0.02)

    # Wind & solar at each bus
    np.random.seed(42)
    hours = len(n.snapshots)
    for bus in ["Bus_DK", "Bus_DE", "Bus_PT"]:
        # Wind profile (synthetic)
        wind_cf = np.clip(0.3 + 0.2 * np.random.randn(hours), 0, 1)
        n.add(
            "Generator", f"{bus} onwind",
            bus=bus, carrier="onwind",
            p_nom=2000, p_max_pu=wind_cf,
            marginal_cost=0.015,
        )
        # Solar profile (synthetic day/night)
        hour_of_day = np.array([s.hour for s in n.snapshots])
        solar_cf = np.clip(np.sin(np.pi * (hour_of_day - 6) / 12) * 0.8, 0, 1)
        n.add(
            "Generator", f"{bus} solar",
            bus=bus, carrier="solar",
            p_nom=3000, p_max_pu=solar_cf,
            marginal_cost=0.0,
        )

    # Gas backup
    for bus in ["Bus_DK", "Bus_DE", "Bus_PT"]:
        n.add(
            "Generator", f"{bus} gas",
            bus=bus, carrier="gas",
            p_nom=5000, marginal_cost=60.0,
        )

    # System demand
    base_demand = 500 + 200 * np.sin(2 * np.pi * np.arange(hours) / 24)
    for bus in ["Bus_DK", "Bus_DE", "Bus_PT"]:
        n.add("Load", f"{bus} load", bus=bus, p_set=base_demand)

    # ==================================================================
    # 2. Add data centers using pypsa_datacenter
    # ==================================================================

    # Define DC names and which grid bus each connects to
    dc_config = {
        "DC_Denmark": "Bus_DK",
        "DC_Germany": "Bus_DE",
        "DC_Portugal": "Bus_PT",
    }

    for dc_name, grid_bus in dc_config.items():
        add_datacenter(
            n,
            name=dc_name,
            grid_bus=grid_bus,
            load_mw=100,                    # 100 MW each
            profile_shape="baseload",       # flat 24/7 load
            clean_techs=["onwind", "solar"],
            storage_techs=["battery"],      # behind-the-meter battery
            extendable=True,
            battery_params={
                "capital_cost_energy": 150_000,
                "capital_cost_power": 50_000,
                "charger_efficiency": 0.95,
                "discharger_efficiency": 0.95,
                "lifetime": 15,
            },
        )

    dc_names = list(dc_config.keys())

    # ==================================================================
    # 3. Add spatial & temporal flexibility
    # ==================================================================

    # Virtual links for spatial load shifting between DCs
    add_virtual_links(n, dc_names)

    # DSM stores for temporal load shifting
    add_dsm(n, dc_names)

    # Fix link signs (must call after adding VLs and DSM)
    revert_link_signs(n)

    # ==================================================================
    # 4. Build constraints and solve
    # ==================================================================

    # Build the extra_functionality callback
    extra_func = build_extra_functionality(
        dc_names=dc_names,
        policy="cfe",             # hourly CFE matching
        penetration=1.0,          # 100% clean energy target
        flexibility_pct=20,       # ±20% load flexibility
        clean_techs=["onwind", "solar"],
        storage_charge_techs=["battery charger"],
        storage_discharge_techs=["battery discharger"],
        excess_share=0.0,         # no grid exports
        spatial_shifting=True,
        temporal_shifting=True,
        netshift_zero=False,
    )

    # Solve
    n.optimize(
        extra_functionality=extra_func,
        solver_name="highs",   # free solver; change to "gurobi" if available
    )

    # ==================================================================
    # 5. Inspect results
    # ==================================================================
    print("\n" + "=" * 60)
    print("OPTIMIZATION RESULTS")
    print("=" * 60)
    print(f"\nObjective value (total cost): {n.objective:,.0f} EUR")

    # DC-specific RES capacity
    for dc in dc_names:
        print(f"\n--- {dc} ---")
        for carrier in ["onwind", "solar"]:
            gen_name = f"{dc} {carrier}"
            if gen_name in n.generators.index:
                cap = n.generators.at[gen_name, "p_nom_opt"]
                print(f"  {carrier}: {cap:.1f} MW")
        batt = f"{dc} battery"
        if batt in n.stores.index:
            print(f"  battery: {n.stores.at[batt, 'e_nom_opt']:.1f} MWh")

    # Virtual link utilization
    vl_links = n.links[n.links.carrier == "virtual_link"]
    if len(vl_links):
        print(f"\nVirtual link total flow: {n.links_t.p0[vl_links.index].sum().sum():.0f} MWh")

    # DSM utilization
    dsm_links = n.links[n.links.carrier == "dsm"]
    if len(dsm_links):
        print(f"DSM total flow: {n.links_t.p0[dsm_links.index].sum().sum():.0f} MWh")

    print("\nDone!")


if __name__ == "__main__":
    main()
