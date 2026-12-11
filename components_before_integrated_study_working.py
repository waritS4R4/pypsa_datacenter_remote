# SPDX-License-Identifier: MIT
"""
Add data center components to a PyPSA network.

Functions
---------
add_datacenter   — Add a single DC subsystem (bus, load, import/export, RES, storage).
add_virtual_links — Add spatial load-shifting links between DCs.
add_dsm          — Add temporal load-shifting (DSM) stores and links.
revert_link_signs — Fix sign attribute on virtual / DSM links.
"""

import pypsa
import numpy as np
import pandas as pd
from typing import Dict, List, Optional, Any

from pypsa_datacenter.palettes import load_profile


# ============================================================================
# Single data center
# ============================================================================

def add_datacenter(
    n: pypsa.Network,
    name: str,
    grid_bus: str,
    *,
    load_mw: float = 100.0,
    profile_shape: str = "baseload",
    custom_profile: Optional[pd.Series] = None,
    clean_techs: Optional[List[str]] = None,
    storage_techs: Optional[List[str]] = None,
    extendable: bool = True,
    res_profiles: Optional[Dict[str, pd.Series]] = None,
    res_capital_costs: Optional[Dict[str, float]] = None,
    res_marginal_costs: Optional[Dict[str, float]] = None,
    battery_params: Optional[Dict[str, Any]] = None,
    h2_params: Optional[Dict[str, Any]] = None,
    import_marginal_cost: float = 0.001,
    export_marginal_cost: float = 0.1,
    subtract_from_grid_load: bool = True,
    connection_allocation: bool = False,
    dc_min_capacity_mw = 500,
    dc_max_capacity_mw = 6000.0,
) -> None:
    """
    Add a data center subsystem to the network.

    This creates:
      - A new bus for the DC
      - A load at that bus
      - Import/export links to the grid bus
      - (Optional) behind-the-meter RES generators
      - (Optional) battery or H2 storage

    Parameters
    ----------
    n : pypsa.Network
    name : str
        Friendly name for the DC (used as bus name and component prefix).
    grid_bus : str
        Name of the existing grid bus this DC connects to.
    load_mw : float
        Nominal load in MW.
    profile_shape : str
        Built-in load shape name ("baseload" or "industry").
    custom_profile : pd.Series, optional
        If provided, used directly as the load profile (indexed by n.snapshots).
    clean_techs : list of str, optional
        RES carriers to add (e.g. ["onwind", "solar"]). Default: ["onwind", "solar"].
    storage_techs : list of str, optional
        Storage types to add (e.g. ["battery"], ["battery", "hydrogen"]).
        Default: no storage.
    extendable : bool
        Whether RES and storage capacities are optimizable.
    res_profiles : dict, optional
        {carrier: pd.Series} of per-unit availability profiles.
        If not provided, copies from the grid bus generator named
        ``"{grid_bus} {carrier}"`` (PyPSA-Eur convention).
    res_capital_costs : dict, optional
        {carrier: cost_EUR_per_MW_yr}. If not provided, copies from grid
        bus generator.
    res_marginal_costs : dict, optional
        {carrier: cost_EUR_per_MWh}. Default: 0 for each carrier.
    battery_params : dict, optional
        Override default battery parameters. Keys:
        capital_cost_energy, capital_cost_power, charger_efficiency,
        discharger_efficiency, lifetime.
    h2_params : dict, optional
        Override default H2 parameters. Keys:
        capital_cost_energy, capital_cost_electrolysis, capital_cost_fuelcell,
        electrolysis_efficiency, fuelcell_efficiency, lifetime.
    import_marginal_cost : float
        Marginal cost on grid import link (EUR/MWh).
    export_marginal_cost : float
        Marginal cost on grid export link (EUR/MWh).
    subtract_from_grid_load : bool
        If True, subtract DC load from the grid bus load (avoids double-counting).
    connection_allocation : bool
        If True, the DC capacity is an optimizable PyPSA Generator ``p_nom``
        rather than a fixed Load. The generator is forced to consume
        electricity according to the DC profile, i.e. its dispatch is
        ``-P_DC * profile``. This is intended for continuous zonal DC
        capacity-allocation studies. In this mode ``load_mw`` is only used
        as the reference capacity for a supplied ``custom_profile``; for
        built-in profiles a unit-MW profile is generated automatically.
    """

    # default clean techs is none becasue it is not considered in this study
    # if clean_techs is None:
    #     # clean_techs = ["onwind", "solar"]
    #     clean_techs = []
    if storage_techs is None:
        storage_techs = []

    # --- Bus ---
    n.add("Bus", name)

    # --- Import / Export links --- 
    n.add(
        "Link", f"{name} import",
        bus0=grid_bus, bus1=name,
        p_nom=1e6, marginal_cost=import_marginal_cost,
    )
    n.add(
        "Link", f"{name} export",
        bus0=name, bus1=grid_bus,
        p_nom=1e6, marginal_cost=export_marginal_cost,
    )

    # --- DC demand ---
    if connection_allocation:
    # P_DC = optimised electrical capacity at the predetermined bus.
    #
    # Generator dispatch: p(t) = P_DC * profile_pu(t)
    # Bus withdrawal:     -p(t), because sign=-1
    #
    # Fixing both dispatch bounds prevents arbitrary load curtailment.

        if custom_profile is not None:
            
            # custom_profile is a MW profile corresponding to load_mw.
            if load_mw <= 0:
                raise ValueError(
                    "load_mw must be > 0 when connection_allocation=True "
                    "and custom_profile is supplied."
                )

            profile = pd.Series(
                custom_profile, index=n.snapshots, dtype=float
            )
            profile_pu = profile / load_mw

        else:
            # Assumes load_profile returns demand in MW for the supplied
            # load_mw. Divide by the reference capacity to obtain per-unit.
            reference_capacity_mw = 100.0

            profile = load_profile(
                n,
                load_mw=reference_capacity_mw,
                profile_shape=profile_shape,
            )
            profile_pu = (
                pd.Series(profile, index=n.snapshots, dtype=float)
                / reference_capacity_mw
            )

        if (
            profile_pu.isna().any()
            or profile_pu.isin([float("inf"), float("-inf")]).any()
            or (profile_pu < 0).any()
        ):
            raise ValueError(
                f"DC profile for '{name}' must contain finite, "
                "non-negative values."
            )

        if (profile_pu > 1.0 + 1e-9).any():
            raise ValueError(
                f"DC profile for '{name}' exceeds 1 p.u.; "
                "check the reference capacity and profile normalisation."
            )

        # gen_min_mw = dc_min_capacity_mw
        # gen_max_mw = dc_max_capacity_mw

        # # Prevent building a data center in London to check the equivalent of ED
        # if name == "datacenter_London":
        #     gen_min_mw = 0.0
        #     gen_max_mw = 0.0
        #     print(f"'{name}' is blocked: capacity forced to 0 MW.")

        #     n.add(
        #     "Generator",
        #     f"{name} load",
        #     carrier="data_center load",
        #     bus=name,
        #     sign=-1,
        #     p_nom_extendable=True,
        #     p_nom_min=gen_min_mw,
        #     p_nom_max=gen_max_mw,
        #     p_min_pu=profile_pu,
        #     p_max_pu=profile_pu,
        #     capital_cost=0.0,
        #     marginal_cost=0.0,
        # )

        # Determine min/max capacity for the optimizable generator.

        n.add(
            "Generator",
            f"{name} load",
            carrier="data_center load",
            bus=name,   
            sign=-1,
            p_nom_extendable=True,
            p_nom_min=dc_min_capacity_mw,
            p_nom_max=dc_max_capacity_mw,
            p_min_pu=profile_pu,    # Non-negative utilisation profile
            p_max_pu=profile_pu,    # Fixed demand per MW of allocated capacity
            capital_cost=0.0,
            marginal_cost=0.0,     # Supply costs are already in the network objective
        )

        print(f"dc_min_capacity_mw: {dc_min_capacity_mw}, dc_max_capacity_mw: {dc_max_capacity_mw}")
        print(f"Added negative generator for dc representation '{name} load' with profile {profile_pu.values} p.u.")
    else:
        # Existing behaviour: fixed DC demand represented by a Load.
        if custom_profile is not None:
            profile = custom_profile
        else:
            profile = load_profile(n, load_mw=load_mw, profile_shape=profile_shape)

        n.add(
            "Load", f"{name} load",
            carrier="data_center load", bus=name,
            p_set=profile,
        )

        # Subtract fixed DC demand from the grid bus to avoid double-counting.
        if subtract_from_grid_load and grid_bus in n.loads_t.p_set.columns:
            grid_load_name = n.loads.index[n.loads.bus == grid_bus]
            if len(grid_load_name):
                grid_load_name = grid_load_name[0]
                n.loads_t.p_set[grid_load_name] -= n.loads_t.p_set[f"{name} load"]
    
    # --- RES generators ---
    for carrier in clean_techs:
        # Availability profile
        p_max_pu = _resolve_res_profile(n, carrier, grid_bus, res_profiles)
        cap_cost = _resolve_cost(n, carrier, grid_bus, res_capital_costs, "capital_cost")
        mar_cost = (
            res_marginal_costs.get(carrier, 0.0)
            if res_marginal_costs
            else 0.015
        )

        n.add(
            "Generator", f"{name} {carrier}",
            carrier=carrier, bus=name,
            p_nom_extendable=extendable,
            p_max_pu=p_max_pu,
            capital_cost=cap_cost,
            marginal_cost=mar_cost,
        )

    # --- Battery storage ---
    if "battery" in storage_techs:
        bp = _default_battery_params(n, grid_bus)
        if battery_params:
            bp.update(battery_params)

        n.add("Bus", f"{name} battery", carrier="battery")
        n.add(
            "Store", f"{name} battery",
            bus=f"{name} battery", e_cyclic=True,
            e_nom_extendable=extendable, carrier="battery",
            capital_cost=bp["capital_cost_energy"],
            lifetime=bp.get("lifetime", 15),
        )
        n.add(
            "Link", f"{name} battery charger",
            bus0=name, bus1=f"{name} battery",
            carrier="battery charger",
            efficiency=bp.get("charger_efficiency", 0.95),
            capital_cost=bp.get("capital_cost_power", 0),
            marginal_cost=1e-4,
            p_nom_extendable=extendable,
            lifetime=bp.get("lifetime", 15),
        )
        n.add(
            "Link", f"{name} battery discharger",
            bus0=f"{name} battery", bus1=name,
            carrier="battery discharger",
            efficiency=bp.get("charger_efficiency", 0.95),
            capital_cost=bp.get("capital_cost_power", 0),
            marginal_cost=1e-4,
            p_nom_extendable=extendable,
            lifetime=bp.get("lifetime", 15),
        )

    # --- H2 storage ---
    if "hydrogen" in storage_techs:
        hp = _default_h2_params()
        if h2_params:
            hp.update(h2_params)

        n.add("Bus", f"{name} H2", carrier="H2")
        n.add(
            "Store", f"{name} H2 Store",
            bus=f"{name} H2", e_cyclic=True,
            e_nom_extendable=extendable, carrier="H2 Store",
            capital_cost=hp.get("capital_cost_energy", 0),
            lifetime=hp.get("lifetime", 25),
        )
        n.add(
            "Link", f"{name} H2 Electrolysis",
            bus0=name, bus1=f"{name} H2",
            carrier="H2 Electrolysis",
            efficiency=hp.get("electrolysis_efficiency", 0.72),
            capital_cost=hp.get("capital_cost_electrolysis", 0),
            p_nom_extendable=extendable,
            lifetime=hp.get("lifetime", 25),
        )
        n.add(
            "Link", f"{name} H2 Fuel Cell",
            bus0=f"{name} H2", bus1=name,
            carrier="H2 Fuel Cell",
            efficiency=hp.get("fuelcell_efficiency", 0.55),
            capital_cost=hp.get("capital_cost_fuelcell", 0),
            p_nom_extendable=extendable,
            lifetime=hp.get("lifetime", 25),
        )



# ============================================================================
# Spatial flexibility — virtual links
# ============================================================================

def add_virtual_links(
    n: pypsa.Network,
    dc_names: List[str],
    *,
    carrier: str = "virtual_link",
    marginal_cost: float = 1e-5,
    p_nom: float = 1e9,
) -> None:
    """
    Add lossless virtual links between all pairs of data centers.

    Creates a complete directed graph: N*(N-1) links for N data centers.

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
        Bus names of the data centers.
    carrier : str
        Carrier label for the virtual links.
    marginal_cost : float
        Small cost to avoid degeneracy.
    p_nom : float
        Nominal capacity (set large for unconstrained).
    """
    for i, src in enumerate(dc_names):
        for j, dst in enumerate(dc_names):
            if i != j:
                n.add(
                    "Link", f"vcc_{src}_{dst}",
                    bus0=src, bus1=dst,
                    carrier=carrier,
                    marginal_cost=marginal_cost,
                    p_nom=p_nom,
                )


# ============================================================================
# Temporal flexibility — DSM
# ============================================================================

def add_dsm(
    n: pypsa.Network,
    dc_names: List[str],
    *,
    carrier: str = "dsm",
    marginal_cost: float = 1e-5,
    e_nom: float = 1e9,
    p_nom: float = 1e9,
) -> None:
    """
    Add demand-side management (temporal shifting) components for each DC.

    Creates per DC:
      - A DSM bus
      - An unbounded energy store
      - Delay-in link (DC → DSM bus)
      - Delay-out link (DSM bus → DC)

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
        Bus names of the data centers.
    carrier : str
        Carrier label for DSM components.
    marginal_cost : float
        Small cost to avoid degeneracy.
    e_nom : float
        Energy store capacity (set large for unconstrained).
    p_nom : float
        Link capacity (set large for unconstrained).
    """
    for name in dc_names:
        n.add("Bus", f"{name} DSM", carrier=carrier)
        n.add(
            "Store", f"{name} DSM",
            bus=f"{name} DSM", carrier=carrier,
            e_cyclic=True, e_nom=e_nom,
        )
        n.add(
            "Link", f"{name} DSM-delayin",
            bus0=name, bus1=f"{name} DSM",
            carrier=carrier, efficiency=1,
            p_nom=p_nom, marginal_cost=marginal_cost,
            p_nom_extendable=False,
        )
        n.add(
            "Link", f"{name} DSM-delayout",
            bus0=f"{name} DSM", bus1=name,
            carrier=carrier, efficiency=1,
            p_nom=p_nom, marginal_cost=marginal_cost,
            p_nom_extendable=False,
        )


# ============================================================================
# Link sign correction
# ============================================================================

def revert_link_signs(
    n: pypsa.Network,
    vl_carrier: str = "virtual_link",
    dsm_carrier: str = "dsm",
) -> None:
    """
    Set ``sign = -1`` on virtual workload-shifting links so they contribute
    correctly to nodal balance, and ``sign = 1`` on everything else.

    DSM links intentionally keep the standard link sign. Their net temporal
    load shift is represented in constraints as delay-in minus delay-out.

    Must be called **after** add_virtual_links / add_dsm and **before** solving.

    Parameters
    ----------
    n : pypsa.Network
    vl_carrier : str
    dsm_carrier : str
    """
    mask = n.links.carrier == vl_carrier   # check if the link is a virtual link
    n.links.loc[mask, "sign"] = -1 # if is VL make sign be -1
    n.links.loc[~mask, "sign"] = 1


# ============================================================================
# Internal helpers
# ============================================================================

def _resolve_res_profile(
    n: pypsa.Network,
    carrier: str,
    grid_bus: str,
    res_profiles: Optional[Dict[str, pd.Series]],
) -> pd.Series:
    """Try user-supplied profile, else copy from grid bus generator."""
    if res_profiles and carrier in res_profiles:
        return res_profiles[carrier]

    # Try PyPSA-Eur naming conventions
    for pattern in [
        f"{grid_bus} {carrier}",   # without year suffix
    ]:
        matches = [
            g for g in n.generators.index
            if g.startswith(pattern) and n.generators.at[g, "carrier"] == carrier
        ]
        if matches:
            return n.generators_t.p_max_pu[matches[0]]

    # Fallback: search by bus + carrier
    gens = n.generators.index[
        (n.generators.bus == grid_bus) & (n.generators.carrier == carrier)
    ]
    if len(gens):
        return n.generators_t.p_max_pu[gens[0]]

    raise ValueError(
        f"Cannot find availability profile for '{carrier}' at bus '{grid_bus}'. "
        f"Please pass it via res_profiles={{'{carrier}': series}}."
    )


def _resolve_cost(
    n: pypsa.Network,
    carrier: str,
    grid_bus: str,
    user_costs: Optional[Dict[str, float]],
    cost_attr: str,
) -> float:
    """Try user-supplied cost, else copy from grid bus generator."""
    if user_costs and carrier in user_costs:
        return user_costs[carrier]

    # Search existing generator at grid bus
    gens = n.generators.index[
        (n.generators.bus == grid_bus) & (n.generators.carrier == carrier)
    ]
    if not len(gens):
        # Try startswith for year-suffixed names
        gens = [
            g for g in n.generators.index
            if g.startswith(f"{grid_bus} {carrier}")
        ]
    if len(gens):
        return n.generators.at[gens[0], cost_attr]

    return 0.0  # fallback


def _default_battery_params(n: pypsa.Network, grid_bus: str) -> dict:
    """Best-effort defaults from the network, or sensible hardcoded values."""
    params = {
        "capital_cost_energy": 150_000,  # EUR/MWh
        "capital_cost_power": 50_000, #this was initially zero
        "charger_efficiency": 0.95,
        "discharger_efficiency": 0.95,
        "lifetime": 15,
    }
    # Try to pick up from existing battery at grid_bus
    stores = [s for s in n.stores.index if s.startswith(f"{grid_bus} battery")]
    if stores:
        params["capital_cost_energy"] = n.stores.at[stores[0], "capital_cost"]
        params["lifetime"] = n.stores.at[stores[0], "lifetime"]

    chargers = [l for l in n.links.index if l.startswith(f"{grid_bus} battery charger")]
    if chargers:
        params["capital_cost_power"] = n.links.at[chargers[0], "capital_cost"]
        params["charger_efficiency"] = n.links.at[chargers[0], "efficiency"]

    dischargers = [l for l in n.links.index if l.startswith(f"{grid_bus} battery discharger")]
    if dischargers:
        params["discharger_efficiency"] = n.links.at[dischargers[0], "efficiency"]

    return params


def _default_h2_params() -> dict:
    """Sensible defaults for H2 storage."""
    return {
        "capital_cost_energy": 2_000,      # EUR/MWh (underground cavern)
        "capital_cost_electrolysis": 500_000,  # EUR/MW_el
        "capital_cost_fuelcell": 340_000,      # EUR/MW_el
        "electrolysis_efficiency": 0.72,
        "fuelcell_efficiency": 0.55,
        "lifetime": 25,
    }
