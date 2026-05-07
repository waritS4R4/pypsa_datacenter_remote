# SPDX-License-Identifier: MIT
"""
Grid CFE (Carbon-Free Energy) score calculation and iterative solving.
"""

import pypsa
import pandas as pd
from typing import Dict, List, Optional, Any


def calculate_grid_cfe(
    n: pypsa.Network,
    dc_name: str,
    grid_bus: str,
    *,
    clean_techs: Optional[List[str]] = None,
    emitters: Optional[List[str]] = None,
) -> pd.Series:
    """
    Calculate the time-varying CFE score of grid supply at a location.

    This measures what fraction of generation at the grid bus's country/zone
    comes from clean sources, accounting for imports from other zones.

    Parameters
    ----------
    n : pypsa.Network
        Solved network.
    dc_name : str
        Data center bus name (excluded from grid calculations).
    grid_bus : str
        Grid bus the DC is connected to.
    clean_techs : list of str, optional
        Carriers considered clean. Default includes renewables, nuclear, hydro.
    emitters : list of str, optional
        Carriers considered dirty. Default includes fossil generators.

    Returns
    -------
    pd.Series
        Grid CFE fraction indexed by snapshots, values in [0, 1].
    """
    if clean_techs is None:
        clean_techs = [
            "onwind", "offwind", "offwind-ac", "offwind-dc",
            "solar", "solar rooftop", "ror", "hydro",
            "nuclear", "biomass", "urban central solid biomass CHP",
        ]
    if emitters is None:
        emitters = ["CCGT", "OCGT", "coal", "lignite", "oil"]

    clean_techs = pd.Index(clean_techs)
    emitters_idx = pd.Index(emitters)

    # Identify the country/zone prefix from the grid bus
    node = grid_bus

    # Partition buses: grid (rest of system) vs country (local)
    grid_buses = n.buses.index[
        ~n.buses.index.str.contains(dc_name) & ~n.buses.index.str.contains(node)
    ]
    country_buses = n.buses.index[n.buses.index.str.contains(node)]

    # --- Rest-of-system clean & dirty ---
    clean_grid_generators = n.generators.index[
        n.generators.bus.isin(grid_buses) & n.generators.carrier.isin(clean_techs)
    ]
    clean_grid_links = n.links.index[
        n.links.bus1.isin(grid_buses) & n.links.carrier.isin(clean_techs)
    ]
    clean_grid_sus = n.storage_units.index[
        n.storage_units.bus.isin(grid_buses) & n.storage_units.carrier.isin(clean_techs)
    ]
    dirty_grid_links = n.links.index[
        n.links.bus1.isin(grid_buses) & n.links.carrier.isin(emitters_idx)
    ]

    clean_grid_gens_t = n.generators_t.p[clean_grid_generators].sum(axis=1)
    clean_grid_ls_t = -n.links_t.p1[clean_grid_links].sum(axis=1)
    clean_grid_sus_t = n.storage_units_t.p[clean_grid_sus].sum(axis=1) if len(clean_grid_sus) else 0
    clean_grid_resources = clean_grid_gens_t + clean_grid_ls_t + clean_grid_sus_t

    dirty_grid_resources = -n.links_t.p1[dirty_grid_links].sum(axis=1)

    import_cfe = clean_grid_resources / (clean_grid_resources + dirty_grid_resources).replace(0, 1)

    # --- Country clean & dirty ---
    clean_country_generators = n.generators.index[
        n.generators.bus.isin(country_buses) & n.generators.carrier.isin(clean_techs)
    ]
    clean_country_links = n.links.index[
        n.links.bus1.isin(country_buses) & n.links.carrier.isin(clean_techs)
    ]
    clean_country_sus = n.storage_units.index[
        n.storage_units.bus.isin(country_buses) & n.storage_units.carrier.isin(clean_techs)
    ]
    dirty_country_links = n.links.index[
        n.links.bus1.isin(country_buses) & n.links.carrier.isin(emitters_idx)
    ]

    clean_country_gens_t = n.generators_t.p[clean_country_generators].sum(axis=1)
    clean_country_ls_t = -n.links_t.p1[clean_country_links].sum(axis=1)
    clean_country_sus_t = n.storage_units_t.p[clean_country_sus].sum(axis=1) if len(clean_country_sus) else 0
    clean_country_resources = clean_country_gens_t + clean_country_ls_t + clean_country_sus_t

    dirty_country_resources = -n.links_t.p1[dirty_country_links].sum(axis=1)

    # --- Country imports via lines & DC links ---
    line_imp_a = n.lines_t.p1.loc[:, n.lines.bus0.str.contains(node)].clip(lower=0).sum(axis=1)
    line_imp_b = n.lines_t.p0.loc[:, n.lines.bus1.str.contains(node)].clip(lower=0).sum(axis=1)

    dc_link_mask_a = (
        n.links.bus0.str.contains(node)
        & (n.links.carrier == "DC")
        & ~n.links.index.str.contains(dc_name)
    )
    dc_link_mask_b = (
        n.links.bus1.str.contains(node)
        & (n.links.carrier == "DC")
        & ~n.links.index.str.contains(dc_name)
    )
    links_imp_a = n.links_t.p1.loc[:, dc_link_mask_a].clip(lower=0).sum(axis=1) if dc_link_mask_a.any() else 0
    links_imp_b = n.links_t.p0.loc[:, dc_link_mask_b].clip(lower=0).sum(axis=1) if dc_link_mask_b.any() else 0

    country_import = line_imp_a + line_imp_b + links_imp_a + links_imp_b

    # --- Final grid CFE ---
    denominator = clean_country_resources + dirty_country_resources + country_import
    grid_supply_cfe = (clean_country_resources + country_import * import_cfe) / denominator.replace(0, 1)

    # Clamp to [0, 1]
    grid_supply_cfe = grid_supply_cfe.clip(0, 1)

    return grid_supply_cfe


def solve_with_cfe_iteration(
    n: pypsa.Network,
    dc_names: List[str],
    grid_buses: Dict[str, str],
    extra_functionality_builder,
    *,
    n_iterations: int = 1,
    solver_name: str = "highs",
    solver_options: Optional[dict] = None,
    clean_techs: Optional[List[str]] = None,
    emitters: Optional[List[str]] = None,
    log_fn: Optional[str] = None,
) -> pd.DataFrame:
    """
    Iteratively solve the network, updating grid CFE between iterations.

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
        Data center bus names.
    grid_buses : dict
        {dc_name: grid_bus_name} mapping.
    extra_functionality_builder : callable
        A function that was returned by ``build_extra_functionality()``.
        Its ``grid_cfe`` dict will be mutated between iterations.
    n_iterations : int
        Number of solve iterations (1 = single pass with grid CFE=0).
    solver_name : str
    solver_options : dict, optional
    clean_techs : list of str, optional
        Passed to ``calculate_grid_cfe``.
    emitters : list of str, optional
        Passed to ``calculate_grid_cfe``.
    log_fn : str, optional
        Solver log file path.

    Returns
    -------
    pd.DataFrame
        Grid CFE time series for each DC and iteration.
    """
    if solver_options is None:
        solver_options = {}

    # Build tracking DataFrame
    values = [f"iteration {i}" for i in range(n_iterations + 1)]
    cols = pd.MultiIndex.from_tuples(
        [(bus, v) for bus in grid_buses.values() for v in values]
    )
    grid_cfe_df = pd.DataFrame(0.0, index=n.snapshots, columns=cols)

    # Get the grid_cfe dict reference from the closure
    # We access it through the builder's closure variables
    import types
    grid_cfe_ref = None
    if hasattr(extra_functionality_builder, "__closure__") and extra_functionality_builder.__closure__:
        for cell in extra_functionality_builder.__closure__:
            try:
                val = cell.cell_contents
                if isinstance(val, dict):
                    grid_cfe_ref = val
                    break
            except ValueError:
                continue

    for i in range(n_iterations):
        # Update grid CFE from previous iteration
        if grid_cfe_ref is not None:
            for dc_name in dc_names:
                grid_bus = grid_buses[dc_name]
                grid_cfe_ref[dc_name] = grid_cfe_df.loc[:, (grid_bus, f"iteration {i}")]

        n.optimize.create_model()
        extra_functionality_builder(n, n.snapshots)

        solve_kwargs = dict(solver_name=solver_name, **solver_options)
        if log_fn:
            solve_kwargs["log_fn"] = log_fn

        n.optimize.solve_model(**solve_kwargs)

        # Compute grid CFE from solution
        for dc_name in dc_names:
            grid_bus = grid_buses[dc_name]
            grid_cfe_df.loc[:, (grid_bus, f"iteration {i+1}")] = calculate_grid_cfe(
                n, dc_name=dc_name, grid_bus=grid_bus,
                clean_techs=clean_techs, emitters=emitters,
            )

    return grid_cfe_df
