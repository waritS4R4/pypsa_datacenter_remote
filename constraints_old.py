# SPDX-License-Identifier: MIT
"""
Optimization constraints for data center flexibility modeling.

All constraints are standalone functions that take explicit parameters
(no globals, no closures). The ``build_extra_functionality`` helper wires
them together into a single callback compatible with PyPSA's
``n.optimize(extra_functionality=...)``.
"""

import pypsa
import pandas as pd
from typing import Dict, List, Optional, Any


def _sum_component(expr):
    """Sum a Linopy expression over its component dimension."""
    component_dims = [dim for dim in expr.dims if dim != "snapshot"]
    return expr.sum(component_dims[0]) if component_dims else expr

# helper function to get the correct name of the load time series for a given data center
def get_dc_load_series(n, name):
    candidates = [
        f"{name} load",
        f"datacenter_{name} load",
    ]

    for load_name in candidates:
        if load_name in n.loads_t.p_set.columns:
            return n.loads_t.p_set[load_name], load_name

    raise KeyError(
        f"Could not find load time series for data centre '{name}'. "
        f"Tried: {candidates}. "
        f"Available data-centre loads: "
        f"{[c for c in n.loads_t.p_set.columns if 'datacenter_' in str(c)]}"
    )


def _sum_model_var(n: pypsa.Network, var_name: str, names) -> Any:
    """Select component variables and sum over PyPSA's version-specific dim."""
    names = list(names)
    if not names:
        return 0
    return _sum_component(n.model[var_name].loc[:, names])


# ============================================================================
# Individual constraint functions
# ============================================================================

def cfe_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    clean_techs: List[str],
    storage_charge_techs: List[str],
    storage_discharge_techs: List[str],
    penetration: float,
    grid_cfe: Dict[str, pd.Series],
    vl_carrier: str = "virtual_link",
    dsm_carrier: str = "dsm",
) -> None:
    """
    Hourly 24/7 carbon-free energy matching constraint.

    For each DC and each timestep:

        clean_gen + discharge*η - charge + import*CFE_grid - export
            >= penetration * (load + net_flexibility_shift)

    Parameters
    ----------
    n : pypsa.Network
        Network with model already created (after ``n.optimize.create_model()``).
    dc_names : list of str
        Data center bus names.
    clean_techs : list of str
        Carrier names counted as clean generation (e.g. ["onwind", "solar"]).
    storage_charge_techs : list of str
        Charger link names (e.g. ["battery charger"]).
    storage_discharge_techs : list of str
        Discharger link names (e.g. ["battery discharger", "H2 Fuel Cell"]).
    penetration : float
        Target CFE fraction (1.0 = 100%).
    grid_cfe : dict
        {dc_name: pd.Series} of grid CFE time series per DC.
    vl_carrier : str
    dsm_carrier : str
    """
    vls = n.links[n.links.carrier == vl_carrier]
    dsm = n.links[n.links.carrier == dsm_carrier]

    for name in dc_names:
        # Clean generation per timestep (sum over generators, keep snapshots)
        gen_names = [f"{name} {g}" for g in clean_techs
                     if f"{name} {g}" in n.generators.index]
        gen_sum = (
            _sum_model_var(n, "Generator-p", gen_names)
            if gen_names else 0
        )

        # Storage discharge per timestep (with efficiency)
        dis_names = [f"{name} {g}" for g in storage_discharge_techs
                     if f"{name} {g}" in n.links.index]
        discharge_sum = (
            _sum_component(
                n.model["Link-p"].loc[:, dis_names]
                * n.links.loc[dis_names, "efficiency"]
            )
            if dis_names else 0
        )

        # Storage charge per timestep (negative: takes from DC bus)
        chg_names = [f"{name} {g}" for g in storage_charge_techs
                     if f"{name} {g}" in n.links.index]
        charge_sum = (
            -_sum_model_var(n, "Link-p", chg_names)
            if chg_names else 0
        )

        # Grid import/export per timestep
        ci_export = _sum_model_var(n, "Link-p", [f"{name} export"])
        ci_import = _sum_model_var(n, "Link-p", [f"{name} import"])

        grid_supply_cfe = grid_cfe.get(name, pd.Series(0.0, index=n.snapshots))

        grid_sum = (
            -ci_export
            + ci_import * n.links.at[f"{name} import", "efficiency"]
              * grid_supply_cfe
        )

        lhs = gen_sum + discharge_sum + charge_sum + grid_sum

        # RHS: load per timestep + flexibility adjustments
        load = n.loads_t.p_set[f"{name} load"]
        #load, load_name = get_dc_load_series(n, name)

        # Virtual link shifts per timestep
        vls_snd = vls.query("bus0==@name").index
        vls_rec = vls.query("bus1==@name").index
        snd = _sum_model_var(n, "Link-p", vls_snd)
        rec = _sum_model_var(n, "Link-p", vls_rec)

        # DSM shifts per timestep
        dsm_delayin = dsm.query("bus0==@name").index
        dsm_delayout = dsm.query("bus1==@name").index
        delayin = _sum_model_var(n, "Link-p", dsm_delayin)
        delayout = _sum_model_var(n, "Link-p", dsm_delayout)

        flex = penetration * (rec - snd + delayin - delayout)

        n.model.add_constraints(
            lhs - flex >= penetration * load,
            name=f"CFE_constraint_{name}",
        )


def spatial_shift_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    flexibility_pct: float,
    vl_carrier: str = "virtual_link",
) -> None:
    """
    Bound spatial (virtual link) load shifting to ±δ% of nominal load.

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
    flexibility_pct : float
        Maximum deviation in percent (e.g. 20 means ±20%).
    vl_carrier : str
    """
    delta = flexibility_pct / 100.0
    vls = n.links[n.links.carrier == vl_carrier]

    for name in dc_names:
        vls_snd = vls.query("bus0==@name").index
        vls_rec = vls.query("bus1==@name").index

        snd = _sum_model_var(n, "Link-p", vls_snd)
        rec = _sum_model_var(n, "Link-p", vls_rec)
        load = n.loads_t.p_set[f"{name} load"]

        rhs_up = load * delta
        rhs_lo = -load * delta

        n.model.add_constraints(rec - snd <= rhs_up, name=f"vl_limit-upper_{name}")
        n.model.add_constraints(rec - snd >= rhs_lo, name=f"vl_limit-lower_{name}")


def temporal_shift_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    flexibility_pct: float,
    dsm_carrier: str = "dsm",
) -> None:
    """
    Bound temporal (DSM) load shifting to ±δ% of nominal load.

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
    flexibility_pct : float
    dsm_carrier : str
    """
    delta = flexibility_pct / 100.0
    dsm = n.links[n.links.carrier == dsm_carrier]

    for name in dc_names:
        dsm_delayin = dsm.query("bus0==@name").index
        dsm_delayout = dsm.query("bus1==@name").index

        delayin = _sum_model_var(n, "Link-p", dsm_delayin)
        delayout = _sum_model_var(n, "Link-p", dsm_delayout)

        load = n.loads_t.p_set[f"{name} load"]
        rhs_up = load * delta
        rhs_lo = -load * delta

        n.model.add_constraints(delayin - delayout <= rhs_up, name=f"DSM-upper_{name}")
        n.model.add_constraints(delayin - delayout >= rhs_lo, name=f"DSM-lower_{name}")


def combined_shift_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    flexibility_pct: float,
    vl_carrier: str = "virtual_link",
    dsm_carrier: str = "dsm",
) -> None:
    """
    Joint bound on spatial + temporal shifting (shared flexibility budget).

    The combined net deviation (VL + DSM) is bounded by ±δ% of load.

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
    flexibility_pct : float
    vl_carrier : str
    dsm_carrier : str
    """
    delta = flexibility_pct / 100.0
    vls = n.links[n.links.carrier == vl_carrier]
    dsm = n.links[n.links.carrier == dsm_carrier]

    for name in dc_names:
        vls_snd = vls.query("bus0==@name").index
        vls_rec = vls.query("bus1==@name").index
        dsm_delayin = dsm.query("bus0==@name").index
        dsm_delayout = dsm.query("bus1==@name").index

        snd = _sum_model_var(n, "Link-p", vls_snd)
        rec = _sum_model_var(n, "Link-p", vls_rec)
        delayin = _sum_model_var(n, "Link-p", dsm_delayin)
        delayout = _sum_model_var(n, "Link-p", dsm_delayout)

        load = n.loads_t.p_set[f"{name} load"]
        rhs_up = load * delta
        rhs_lo = -load * delta

        n.model.add_constraints(
            rec - snd + delayin - delayout <= rhs_up, name=f"DC-upper_{name}",
        )
        n.model.add_constraints(
            rec - snd + delayin - delayout >= rhs_lo, name=f"DC-lower_{name}",
        )

# Temporal conservation constraint: all deferred work must be completed within each day
def dsm_daily_conservation(
    n: pypsa.Network,
    dc_names: List[str],
    dsm_carrier: str = "dsm",
) -> None:
    """
    Daily energy balance for DSM: all deferred work completed within each day.

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
    dsm_carrier : str
    """
    dsm = n.links[n.links.carrier == dsm_carrier]

    for name in dc_names:
        delayin_links = dsm.query("bus0==@name").index    # DC -> DSM (charge)
        delayout_links = dsm.query("bus1==@name").index   # DSM -> DC (discharge)

        delayin = _sum_model_var(n, "Link-p", delayin_links)
        delayout = _sum_model_var(n, "Link-p", delayout_links)

        daily_ins = delayin.groupby("snapshot.dayofyear").sum()
        daily_outs = delayout.groupby("snapshot.dayofyear").sum()

        n.model.add_constraints(
            daily_ins - daily_outs == 0, name=f"DSM-conservation_{name}",
        )


# def net_spatial_shift_zero(
#     n: pypsa.Network,
#     dc_names: List[str],
#     vl_carrier: str = "virtual_link",
# ) -> None:
#     """
#     Annual balanced trade: each DC's total outflow must equal total inflow.

#     Parameters
#     ----------
#     n : pypsa.Network
#     dc_names : list of str
#     vl_carrier : str
#     """
#     weights = n.snapshot_weightings["generators"]
#     vls = n.links[n.links.carrier == vl_carrier]

#     for name in dc_names:
#         vls_snd = vls.query("bus0==@name").index
#         vls_rec = vls.query("bus1==@name").index

#         snd = _sum_model_var(n, "Link-p", vls_snd)
#         rec = _sum_model_var(n, "Link-p", vls_rec)

#         n.model.add_constraints(snd.sum() == rec.sum(), name=f"netshift_{name}")

# Daily net spatial shifting constraint 
# def net_spatial_shift_zero(
#     n: pypsa.Network,
#     dc_names: List[str],
#     vl_carrier: str = "virtual_link",
# ) -> None:
#     """
#     Daily balanced spatial shifting: for each data centre, total spatial
#     outflow must equal total spatial inflow within each day.

#     This prevents the optimiser from exporting workload from one DC on one day
#     and recovering it much later in the year.

#     Parameters
#     ----------
#     n : pypsa.Network
#     dc_names : list of str
#         Data-centre bus names.
#     vl_carrier : str
#         Carrier name used for virtual spatial-shifting links.
#     """
#     weights = n.snapshot_weightings["generators"]
#     vls = n.links[n.links.carrier == vl_carrier]

#     snapshots = n.snapshots
#     days = snapshots.normalize().unique()

#     for name in dc_names:
#         vls_snd = vls.query("bus0 == @name").index
#         vls_rec = vls.query("bus1 == @name").index

#         # Skip if this DC has no spatial-shifting links
#         if len(vls_snd) == 0 and len(vls_rec) == 0:
#             print(f"[WARNING] No virtual links connected to {name}; skipping daily spatial balance.")
#             continue

#         snd = _sum_model_var(n, "Link-p", vls_snd)
#         rec = _sum_model_var(n, "Link-p", vls_rec)

#         for day in days:
#             day_mask = snapshots.normalize() == day
#             day_snapshots = snapshots[day_mask]

#             day_weights = weights.loc[day_snapshots]

#             n.model.add_constraints(
#                 (snd.loc[day_snapshots] * day_weights).sum()
#                 ==
#                 (rec.loc[day_snapshots] * day_weights).sum(),
#                 name=f"netshift_daily_{name}_{day.strftime('%Y%m%d')}",
#             )

# Monthly net spatial shifting constraint
# def net_spatial_shift_zero(
#     n: pypsa.Network,
#     dc_names: List[str],
#     vl_carrier: str = "virtual_link",
# ) -> None:
#     """
#     Monthly balanced trade: each DC's total spatial outflow must equal
#     total spatial inflow within each month.

#     Parameters
#     ----------
#     n : pypsa.Network
#     dc_names : list of str
#     vl_carrier : str
#     """
#     weights = n.snapshot_weightings["generators"]
#     vls = n.links[n.links.carrier == vl_carrier]

#     snapshots = n.snapshots

#     # Group snapshots by calendar month
#     month_groups = snapshots.to_series().groupby(
#         snapshots.to_series().dt.to_period("M")
#     )

#     for dc_name in dc_names:
#         vls_snd = vls.query("bus0 == @dc_name").index
#         vls_rec = vls.query("bus1 == @dc_name").index

#         # Skip if this DC has no spatial-shifting links
#         if len(vls_snd) == 0 and len(vls_rec) == 0:
#             print(
#                 f"[WARNING] No virtual links connected to {dc_name}; "
#                 "skipping monthly spatial balance."
#             )
#             continue

#         snd = _sum_model_var(n, "Link-p", vls_snd)
#         rec = _sum_model_var(n, "Link-p", vls_rec)

#         for month, month_snapshots in month_groups:
#             month_snapshots = month_snapshots.index
#             month_weights = weights.loc[month_snapshots]

#             month_label = f"{month.start_time:%Y%m}"

#             # Add constraint: total outflow = total inflow for this month
#             n.model.add_constraints(
#                 (snd.loc[month_snapshots] * month_weights).sum()
#                 ==
#                 (rec.loc[month_snapshots] * month_weights).sum(),
#                 name=f"netshift_monthly_{dc_name}_{month_label}",
#             )

# Conservation of total workload system-wide at every snapshot for spatial shifting
#def spatial_systemwide_conservation(
def net_spatial_shift_zero( #use the same name ffor integration 
    n: pypsa.Network,
    dc_names: List[str],
    vl_carrier: str = "virtual_link",
) -> None:
    """
    Conserve total computing workload system-wide at every snapshot
    for spatial shifting.

    Spatial shifting changes WHERE workload is processed, but not
    WHEN or HOW MUCH workload is processed system-wide.

    Therefore:

        sum_i (received_i - sent_i) = 0

    at every snapshot.

    Parameters
    ----------
    n : pypsa.Network
        PyPSA network.

    dc_names : list of str
        Data-centre bus names.

    vl_carrier : str
        Carrier used for virtual spatial-shifting links.
    """

    vls = n.links[
        n.links.carrier == vl_carrier
    ]

    total_net_shift = 0

    for dc_name in dc_names:

        vls_snd = vls.query(
            "bus0 == @dc_name"
        ).index

        vls_rec = vls.query(
            "bus1 == @dc_name"
        ).index

        snd = _sum_model_var(
            n,
            "Link-p",
            vls_snd,
        )

        rec = _sum_model_var(
            n,
            "Link-p",
            vls_rec,
        )

        # Positive = this DC receives workload
        # Negative = this DC sends workload
        net_shift = rec - snd

        total_net_shift = (
            total_net_shift
            + net_shift
        )

    # Total system workload cannot change due to spatial shifting.
    n.model.add_constraints(
        total_net_shift == 0,
        name="spatial_systemwide_conservation",
    )

# This conservation is for when both spatial and temporal shifting are enabled, so that the total workload is conserved system-wide at every snapshot, while allowing for both spatial and temporal adjustments.
def combined_systemwide_conservation(
    n: pypsa.Network,
    dc_names: List[str],
    flexibility_pct: float,
    vl_carrier: str = "virtual_link",
    dsm_carrier: str = "dsm",
) -> None:
    """
    Conserve total computing workload system-wide when BOTH spatial
    and temporal shifting are enabled.

    Spatial shifting redistributes workload geographically.

    Temporal shifting is allowed to increase/decrease total workload
    at individual snapshots, subject to the system-wide flexibility
    bound:

        -delta * total_load_t
        <= total_adjustment_t
        <= delta * total_load_t

    The shifted workload must then balance over each day:

        sum_t w_t * total_adjustment_t = 0

    Parameters
    ----------
    n : pypsa.Network
        PyPSA network.

    dc_names : list of str
        Data-centre bus names.

    flexibility_pct : float
        Maximum system-wide temporal deviation in percent.

    vl_carrier : str
        Carrier for virtual spatial-shifting links.

    dsm_carrier : str
        Carrier for temporal DSM links.
    """

    delta = flexibility_pct / 100.0

    vls = n.links[
        n.links.carrier == vl_carrier
    ]

    dsms = n.links[
        n.links.carrier == dsm_carrier
    ]

    # ------------------------------------------------------------
    # Baseline total DC load
    # ------------------------------------------------------------

    total_base_load = sum(
        n.loads_t.p_set[
            f"{name} load"
        ]
        for name in dc_names
    )


    # ------------------------------------------------------------
    # Calculate total workload adjustment
    # ------------------------------------------------------------

    total_adjustment = 0

    for dc_name in dc_names:

        # ========================================================
        # Spatial adjustment
        # ========================================================

        vls_snd = vls.query(
            "bus0 == @dc_name"
        ).index

        vls_rec = vls.query(
            "bus1 == @dc_name"
        ).index

        spatial_snd = _sum_model_var(
            n,
            "Link-p",
            vls_snd,
        )

        spatial_rec = _sum_model_var(
            n,
            "Link-p",
            vls_rec,
        )

        spatial_adjustment = (
            spatial_rec
            - spatial_snd
        )


        # ========================================================
        # Temporal adjustment
        # ========================================================

        dsm_snd = dsms.query(
            "bus0 == @dc_name"
        ).index

        dsm_rec = dsms.query(
            "bus1 == @dc_name"
        ).index

        temporal_snd = _sum_model_var(
            n,
            "Link-p",
            dsm_snd,
        )

        temporal_rec = _sum_model_var(
            n,
            "Link-p",
            dsm_rec,
        )

        temporal_adjustment = (
            temporal_snd
            - temporal_rec
        )


        # ========================================================
        # Combined adjustment
        # ========================================================

        total_adjustment = (
            total_adjustment
            + spatial_adjustment
            + temporal_adjustment
        )


    # ------------------------------------------------------------
    # Hourly system-wide flexibility bound
    # ------------------------------------------------------------

    rhs = (
        total_base_load
        * delta
    )

    n.model.add_constraints(
        total_adjustment <= rhs,
        name="combined_systemwide_upper",
    )

    n.model.add_constraints(
        total_adjustment >= -rhs,
        name="combined_systemwide_lower",
    )


    # ------------------------------------------------------------
    # Daily total computing-work conservation
    # ------------------------------------------------------------

    weights = n.snapshot_weightings[
        "generators"
    ]

    snapshots = n.snapshots

    day_groups = (
        snapshots
        .to_series()
        .groupby(
            snapshots.to_series().dt.date
        )
    )

    for day, day_snapshots in day_groups:

        day_snapshots = (
            day_snapshots.index
        )

        day_weights = weights.loc[
            day_snapshots
        ]

        n.model.add_constraints(
            (
                total_adjustment.loc[
                    day_snapshots
                ]
                * day_weights
            ).sum()
            == 0,
            name=(
                "combined_systemwide_daily_"
                f"{day:%Y%m%d}"
            ),
        )

def excess_export_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    excess_share: float = 0.0,
) -> None:
    """
    Cap clean energy exports to grid to a fraction of total load.

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
    excess_share : float
        Maximum share of load that can be exported (0.0 = no exports).
    """
    weights = n.snapshot_weightings["generators"]

    for name in dc_names:
        ci_export = n.model["Link-p"].loc[:, [f"{name} export"]]
        excess = (ci_export * weights).sum()
        total_load = (n.loads_t.p_set[f"{name} load"] * weights).sum()

        n.model.add_constraints(
            excess <= excess_share * total_load, name=f"Excess_constraint_{name}",
        )


def annual_res_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    penetration: float,
    res_techs: Optional[List[str]] = None,
) -> None:
    """
    Annual volume-based RES matching: total RES gen = target × total load.

    Parameters
    ----------
    n : pypsa.Network
    dc_names : list of str
    penetration : float
        Target fraction (1.0 = 100%).
    res_techs : list of str, optional
        Carriers to count as RES. Default: ["onwind", "solar"].
    """
    if res_techs is None:
        res_techs = ["onwind", "solar"]
    weights = n.snapshot_weightings["generators"]

    for name in dc_names:
        res_gens = [f"{name} {g}" for g in res_techs
                    if f"{name} {g}" in n.generators.index]
        lhs = (n.model["Generator-p"].loc[:, res_gens] * weights).sum()
        total_load = (n.loads_t.p_set[f"{name} load"] * weights).sum()

        n.model.add_constraints(
            lhs == penetration * total_load,
            name=f"100RES_annual_matching_{name}",
        )


def battery_parity_constraint(n: pypsa.Network) -> None:
    """
    Enforce charger_capacity = efficiency × discharger_capacity for all
    extendable batteries.

    Parameters
    ----------
    n : pypsa.Network
    """
    discharger_bool = n.links.index.str.contains("battery discharger")
    charger_bool = n.links.index.str.contains("battery charger")

    dischargers_ext = n.links[discharger_bool].query("p_nom_extendable").index
    chargers_ext = n.links[charger_bool].query("p_nom_extendable").index

    if not len(dischargers_ext) or not len(chargers_ext):
        return

    eff = n.links.efficiency[dischargers_ext].values
    lhs = (
        n.model["Link-p_nom"].loc[chargers_ext]
        - n.model["Link-p_nom"].loc[dischargers_ext] * eff
    )
    n.model.add_constraints(lhs == 0, name="Link-charger_ratio")


# ============================================================================
# Builder: assemble extra_functionality callback
# ============================================================================

def build_extra_functionality(
    dc_names: List[str],
    *,
    policy: str = "cfe",
    penetration: float = 1.0,
    flexibility_pct: float = 0.0,
    clean_techs: Optional[List[str]] = None,
    storage_charge_techs: Optional[List[str]] = None,
    storage_discharge_techs: Optional[List[str]] = None,
    grid_cfe: Optional[Dict[str, pd.Series]] = None,
    excess_share: float = 0.0,
    spatial_shifting: bool = True,
    temporal_shifting: bool = True,
    netshift_zero: bool = False,
    res_techs: Optional[List[str]] = None,
    vl_carrier: str = "virtual_link",
    dsm_carrier: str = "dsm",
):
    """
    Return an ``extra_functionality(n, snapshots)`` callback for PyPSA.

    This wires together all relevant constraints based on policy and flags.

    Parameters
    ----------
    dc_names : list of str
        Data center bus names.
    policy : str
        "ref" (no target), "cfe" (hourly CFE matching), or "res" (annual RES).
    penetration : float
        Target fraction (1.0 = 100% for cfe100/res100).
    flexibility_pct : float
        Maximum load deviation in percent.
    clean_techs : list of str
        Carriers counted as clean for CFE constraint.
    storage_charge_techs : list of str
    storage_discharge_techs : list of str
    grid_cfe : dict
        {dc_name: pd.Series}. Can be updated between iterations.
    excess_share : float
    spatial_shifting : bool
    temporal_shifting : bool
    netshift_zero : bool
    res_techs : list of str
    vl_carrier : str
    dsm_carrier : str

    Returns
    -------
    callable
        ``extra_functionality(n, snapshots)`` suitable for ``n.optimize()``.

    Example
    -------
    >>> extra_func = build_extra_functionality(
    ...     dc_names=["DC_Denmark", "DC_Germany"],
    ...     policy="cfe", penetration=1.0, flexibility_pct=20,
    ...     clean_techs=["onwind", "solar"],
    ...     storage_charge_techs=["battery charger"],
    ...     storage_discharge_techs=["battery discharger"],
    ... )
    >>> n.optimize(extra_functionality=extra_func, solver_name="highs")
    """
    if clean_techs is None:
        clean_techs = ["onwind", "solar"]
    if storage_charge_techs is None:
        storage_charge_techs = []
    if storage_discharge_techs is None:
        storage_discharge_techs = []
    if grid_cfe is None:
        grid_cfe = {}
    if res_techs is None:
        res_techs = ["onwind", "solar"]

    # The returned closure captures everything above by reference,
    # so grid_cfe can be mutated between iterations.
    def extra_functionality(n, snapshots):
        battery_parity_constraint(n)

        # if policy == "ref":
        #     pass
        # elif policy == "cfe":
        #     cfe_constraint(
        #         n, dc_names, clean_techs,
        #         storage_charge_techs, storage_discharge_techs,
        #         penetration, grid_cfe,
        #         vl_carrier=vl_carrier, dsm_carrier=dsm_carrier,
        #     )
        #     excess_export_constraint(n, dc_names, excess_share)

        #     if spatial_shifting and temporal_shifting:
        #         combined_shift_constraint(
        #             n, dc_names, flexibility_pct,
        #             vl_carrier=vl_carrier, dsm_carrier=dsm_carrier,
        #         )
        #     elif spatial_shifting:
        #         spatial_shift_constraint(
        #             n, dc_names, flexibility_pct, vl_carrier=vl_carrier,
        #         )
        #     elif temporal_shifting:
        #         temporal_shift_constraint(
        #             n, dc_names, flexibility_pct, dsm_carrier=dsm_carrier,
        #         )

        #     if temporal_shifting:
        #         dsm_daily_conservation(n, dc_names, dsm_carrier=dsm_carrier)
        #     if netshift_zero:
        #         net_spatial_shift_zero(n, dc_names, vl_carrier=vl_carrier)

        # elif policy == "res":
        #     annual_res_constraint(n, dc_names, penetration, res_techs)
        #     excess_export_constraint(n, dc_names, excess_share)
        # else:
        #     raise ValueError(
        #         f"Unknown policy '{policy}'. Use 'ref', 'cfe', or 'res'."
        #     )
        
        if spatial_shifting and temporal_shifting:

            combined_shift_constraint(
                n,
                dc_names,
                flexibility_pct,
                vl_carrier=vl_carrier,
                dsm_carrier=dsm_carrier,
            )

            combined_systemwide_conservation(
                n,
                dc_names,
                flexibility_pct,
                vl_carrier=vl_carrier,
                dsm_carrier=dsm_carrier,
            )


        elif spatial_shifting:

            spatial_shift_constraint(
                n,
                dc_names,
                flexibility_pct,
                vl_carrier=vl_carrier,
            )

            net_spatial_shift_zero(
                n,
                dc_names,
                vl_carrier=vl_carrier,
            )


        elif temporal_shifting:

            temporal_shift_constraint(
                n,
                dc_names,
                flexibility_pct,
                dsm_carrier=dsm_carrier,
            )

            dsm_daily_conservation(
                n,
                dc_names,
                dsm_carrier=dsm_carrier,
            )

        # Old version of the code that was commented out. The new version is above.
        # if spatial_shifting and temporal_shifting:
        #     combined_shift_constraint(
        #         n, dc_names, flexibility_pct,
        #         vl_carrier=vl_carrier, dsm_carrier=dsm_carrier,
        #     )
        # elif spatial_shifting:
        #     spatial_shift_constraint(
        #         n, dc_names, flexibility_pct, vl_carrier=vl_carrier,
        #     )
        # elif temporal_shifting:
        #     temporal_shift_constraint(
        #         n, dc_names, flexibility_pct, dsm_carrier=dsm_carrier,
        #     )

        # if temporal_shifting:
        #     dsm_daily_conservation(n, dc_names, dsm_carrier=dsm_carrier)
        # if netshift_zero and spatial_shifting:
        #     net_spatial_shift_zero(n, dc_names, vl_carrier=vl_carrier)

    return extra_functionality
