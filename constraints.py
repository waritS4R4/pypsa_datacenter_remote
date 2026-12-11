# This is the original constraint with minimal modifications 
# which is net_spatial_shift_zero, which is modified to include the weighting in the sum,

# SPDX-License-Identifier: MIT
"""
Optimization constraints for data center flexibility modeling.

All constraints are standalone functions that take explicit parameters
(no globals, no closures). The ``build_extra_functionality`` helper wires
them together into a single callback compatible with PyPSA's
``n.optimize(extra_functionality=...)``.
"""

import pypsa
from pypsa.descriptors import get_switchable_as_dense
import pandas as pd
from typing import Dict, List, Optional, Any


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
            n.model["Generator-p"].loc[:, gen_names].sum("name")
            if gen_names else 0
        )

        # Storage discharge per timestep (with efficiency)
        dis_names = [f"{name} {g}" for g in storage_discharge_techs
                     if f"{name} {g}" in n.links.index]
        discharge_sum = (
            (n.model["Link-p"].loc[:, dis_names]
             * n.links.loc[dis_names, "efficiency"]).sum("name")
            if dis_names else 0
        )

        # Storage charge per timestep (negative: takes from DC bus)
        chg_names = [f"{name} {g}" for g in storage_charge_techs
                     if f"{name} {g}" in n.links.index]
        charge_sum = (
            -n.model["Link-p"].loc[:, chg_names].sum("name")
            if chg_names else 0
        )

        # Grid import/export per timestep
        ci_export = n.model["Link-p"].loc[:, [f"{name} export"]].sum("name")
        ci_import = n.model["Link-p"].loc[:, [f"{name} import"]].sum("name")

        grid_supply_cfe = grid_cfe.get(name, pd.Series(0.0, index=n.snapshots))

        grid_sum = (
            -ci_export
            + ci_import * n.links.at[f"{name} import", "efficiency"]
              * grid_supply_cfe
        )

        lhs = gen_sum + discharge_sum + charge_sum + grid_sum

        # RHS: load per timestep + flexibility adjustments
        load = n.loads_t.p_set[f"{name} load"]

        # Virtual link shifts per timestep
        vls_snd = vls.query("bus0==@name").index
        vls_rec = vls.query("bus1==@name").index
        snd = n.model["Link-p"].loc[:, vls_snd].sum("name") if len(vls_snd) else 0
        rec = n.model["Link-p"].loc[:, vls_rec].sum("name") if len(vls_rec) else 0

        # DSM shifts per timestep
        dsm_delayin = dsm.query("bus0==@name").index
        dsm_delayout = dsm.query("bus1==@name").index
        delayin = n.model["Link-p"].loc[:, dsm_delayin].sum("name") if len(dsm_delayin) else 0
        delayout = n.model["Link-p"].loc[:, dsm_delayout].sum("name") if len(dsm_delayout) else 0

        flex = penetration * (rec - snd + delayout - delayin)

        n.model.add_constraints(
            lhs - flex >= penetration * load,
            name=f"CFE_constraint_{name}",
        )

def _sum_component(expr):
    """
    Sum a Linopy expression over its component dimension,
    while keeping the snapshot dimension.
    """

    component_dims = [
        dim
        for dim in expr.dims
        if dim != "snapshot"
    ]

    return (
        expr.sum(component_dims[0])
        if component_dims
        else expr
    )


def _sum_model_var(
    n: pypsa.Network,
    var_name: str,
    names,
) -> Any:
    """
    Select component variables and sum over the
    component dimension.

    If no components are selected, return 0.
    """

    names = list(names)

    if not names:
        return 0

    return _sum_component(
        n.model[var_name].loc[:, names]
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

        snd = n.model["Link-p"].loc[:, vls_snd].sum("name")
        rec = n.model["Link-p"].loc[:, vls_rec].sum("name")
        
        
        # snd = _sum_model_var(
        #         n,
        #         "Link-p",
        #         vls_snd,
        #     )
    
        # rec = _sum_model_var(
        #     n,
        #     "Link-p",
        #     vls_rec,
        # )

        #if integrated study the variable should be from nagative genertor dispatch
        # if integrated_study:
        #     load =  n.generators_t.p[f"{name} load"] 
        # else:
        #     load = n.loads_t.p_set[f"{name} load"]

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
    integrated_study = False,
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

        delayin = n.model["Link-p"].loc[:, dsm_delayin].sum("name")
        delayout = n.model["Link-p"].loc[:, dsm_delayout].sum("name")

        # delayin = _sum_model_var(
        #     n,
        #     "Link-p",
        #     dsm_delayin
        # )
        # delayout = _sum_model_var(
        #     n,
        #     "Link-p",
        #     dsm_delayout
        # )


        if integrated_study:
            gen_name = f"{name} load"   

            #check names
            print("gen_name:", repr(gen_name))
            print("in network:", gen_name in n.generators.index)
            print("extendable:", n.generators.loc[gen_name, "p_nom_extendable"]
                if gen_name in n.generators.index else "n/a")
            print("extendable gens (vars):", list(n.model["Generator-p_nom"].coords["name"].values)
                if "Generator-p_nom" in n.model.variables else "no Generator-p_nom variable")
            
            p_nom = n.model["Generator-p_nom"].loc[gen_name]           # scalar decision variable

            # if gen_name in n.generators_t.p_max_pu.columns:
            #     profile = n.generators_t.p_max_pu[gen_name]      # time-varying profile
            # else:
            #     profile = pd.Series(
            #         n.generators.at[gen_name, "p_max_pu"],       # static value (1.0 for flat)
            #         index=n.snapshots,
            #     )

            # differnet  between static generators_t and generators
            p_max_pu = get_switchable_as_dense(n, "Generator", "p_max_pu")   # snapshots x all generators
            profile = p_max_pu[gen_name]

            dispatch_capacity = p_nom * profile 
            
            rhs_up = dispatch_capacity * delta
            rhs_lo = -dispatch_capacity * delta

        else:
            load = n.loads_t.p_set[f"{name} load"]

            rhs_up = load * delta
            rhs_lo = -load * delta

        n.model.add_constraints(delayout - delayin <= rhs_up, name=f"DSM-upper_{name}")
        n.model.add_constraints(delayout - delayin >= rhs_lo, name=f"DSM-lower_{name}")


def combined_shift_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    flexibility_pct: float,
    vl_carrier: str = "virtual_link",
    dsm_carrier: str = "dsm",
    integrated_study = False,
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

        snd = n.model["Link-p"].loc[:, vls_snd].sum("name")
        rec = n.model["Link-p"].loc[:, vls_rec].sum("name")
        delayin = n.model["Link-p"].loc[:, dsm_delayin].sum("name")
        delayout = n.model["Link-p"].loc[:, dsm_delayout].sum("name")

        # snd = _sum_model_var(n, "Link-p", vls_snd)
        # rec = _sum_model_var(n, "Link-p", vls_rec)
        # delayin = _sum_model_var(n, "Link-p", dsm_delayin)
        # delayout = _sum_model_var(n, "Link-p", dsm_delayout)

        # ---- Replace fixed load with generator dispatch capacity ----
    
        if integrated_study:
            gen_name = f"{dc_names} load"
            profile = n.generators_t.p_max_pu[gen_name]  # time series (snapshots)
        
            p_nom = n.model["Generator-p_nom"].loc[gen_name]  # decision variable
            capacity = p_nom * profile * flexibility_pct

            rhs_up = capacity * delta
            rhs_lo = -capacity * delta

        else: # for flex study only load is known
            load = n.loads_t.p_set[f"{name} load"]
            
            rhs_up = load * delta
            rhs_lo = -load * delta

        # else:
        #     load = n.loads_t.p_set[f"{name} load"]

        #     rhs_up = load * delta
        #     rhs_lo = -load * delta

        n.model.add_constraints(
            rec - snd + delayout - delayin <= rhs_up, name=f"DC-upper_{name}",
        )
        n.model.add_constraints(
            rec - snd + delayout - delayin >= rhs_lo, name=f"DC-lower_{name}",
        )

# Temporal workload conservation: all deferred work must be completed within each day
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
        dsm_delayin_idx = dsm.query("bus0==@name").index
        dsm_delayout_idx = dsm.query("bus1==@name").index

        # Note: DSM-delayin goes DC->DSM so bus0=DC, DSM-delayout goes DSM->DC so bus0=DSM
        # The original code queries bus0 for delayout and bus1 for delayin:
        #   dsm_link_delayout = dsm.query("bus0==@name") -> these are links FROM name (delayin)
        #   dsm_link_delayin  = dsm.query("bus1==@name") -> these are links TO name (delayout)
        # We follow the original naming convention here.
        delayin_links = dsm.query("bus0==@name").index    # DC -> DSM (charge)
        delayout_links = dsm.query("bus1==@name").index   # DSM -> DC (discharge)

        delayout = n.model["Link-p"].loc[:, delayin_links].sum("name")
        delayin = n.model["Link-p"].loc[:, delayout_links].sum("name")

        daily_outs = delayout.groupby("snapshot.dayofyear").sum()
        daily_ins = delayin.groupby("snapshot.dayofyear").sum()

        n.model.add_constraints(
            daily_outs - daily_ins == 0, name=f"DSM-conservation_{name}",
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

#         snd = n.model["Link-p"].loc[:, vls_snd].sum("name")
#         rec = n.model["Link-p"].loc[:, vls_rec].sum("name")

#         n.model.add_constraints(snd.sum() == rec.sum(), name=f"netshift_{name}")


# Conserve the total spatially shifted workload system-wide (sum over all DCs) at each hour
def net_spatial_shift_zero(
    n: pypsa.Network,
    dc_names: List[str],
    vl_carrier: str = "virtual_link",
) -> None:
    """
    Enforce system-wide conservation of spatial workload at each snapshot.

    Spatial shifting can redistribute workload between data centres,
    but cannot create or destroy workload:

        sum_n(received_n,t - sent_n,t) = 0

    for every snapshot t.

    Notes
    -----
    With correctly constructed lossless virtual links connecting only
    the specified data centres, this condition is already implied by
    the virtual-link formulation. It is retained here as an explicit
    consistency constraint/safeguard.
    """

    vls = n.links[n.links.carrier == vl_carrier]

    if vls.empty:
        print(
            "[WARNING] No virtual links found; "
            "spatial conservation constraint not added."
        )
        return

    link_p = n.model["Link-p"]

    total_net_shift = None

    for name in dc_names:

        vls_snd = vls.query("bus0 == @name").index
        vls_rec = vls.query("bus1 == @name").index

        # Net spatial change in workload at this DC
        if len(vls_rec) > 0:
            rec = link_p.loc[:, vls_rec].sum("name")
        else:
            rec = 0

        if len(vls_snd) > 0:
            snd = link_p.loc[:, vls_snd].sum("name")
        else:
            snd = 0

        net_shift = rec - snd

        if total_net_shift is None:
            total_net_shift = net_shift
        else:
            total_net_shift = total_net_shift + net_shift

    if total_net_shift is not None:
        n.model.add_constraints(
            total_net_shift == 0,
            name="net_spatial_shift_zero",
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


# def dc_dispatch_constraint_from_opt_capacity(
#     n: pypsa.Network,
#     dc_names: List[str],
#     flexibility_pct: float = 0.0,
#     carrier: str = "data_center load",
# ) -> None:
#     """
#     Bound extendable negative data-center generator dispatch around its
#     profile-scaled optimized capacity.

#     ``flexibility_pct`` is a percentage (e.g. 20 means ±20%). Generators
#     are matched to data-center buses through their ``bus`` and ``carrier``
#     attributes.
#     """
#     if flexibility_pct < 0:
#         raise ValueError("flexibility_pct must be non-negative.")

#     delta = flexibility_pct / 100.0
#     dc_generators = n.generators.index[
#         n.generators.carrier.eq(carrier)
#         & n.generators.bus.isin(dc_names)
#         & n.generators.sign.lt(0)
#         & n.generators.p_nom_extendable
#     ]
#     if not len(dc_generators):
#         return

#     # p_max_pu stores the profile scaled by (1 + delta) to leave room for
#     # the upper flexibility bound in PyPSA's native generator constraints.
#     profile = n.generators_t.p_max_pu.loc[:, dc_generators] / (1.0 + delta)
#     capacity = n.model["Generator-p_nom"].loc[dc_generators]
#     dispatch = n.model["Generator-p"].loc[:, dc_generators]
#     profile_scaled_capacity = capacity * profile

#     n.model.add_constraints(
#         dispatch <= profile_scaled_capacity * (1.0 + delta),
#         name="DC-dispatch-capacity-upper",
#     )
#     n.model.add_constraints(
#         dispatch >= profile_scaled_capacity * (1.0 - delta),
#         name="DC-dispatch-capacity-lower",
#     )


# Add data center capacity constraint to ensure that the total capacity of the data center does not exceed a certain limit. This can be useful for modeling scenarios where there are physical or regulatory limits on the size of data centers.
def dc_capacity_allocation_constraint(
    n,
    planned_capacity_mw,
    carrier="data_center load",
):
    """
    Force total optimised data-centre capacity across all candidate
    locations to equal the planned national capacity.
    """
    dc_generators = n.generators.index[
        n.generators.carrier == carrier
    ]

    if len(dc_generators) == 0:
        raise ValueError(
            "No optimisable data-centre demand generators found."
        )

    # Capacity decision variable
    p_nom = n.model.variables["Generator-p_nom"]

    # Select only data-centre demand capacity variables
    dc_p_nom = p_nom.loc[dc_generators]

    # Total allocated DC capacity must equal national planned capacity
    n.model.add_constraints(
        dc_p_nom.sum() == planned_capacity_mw,
        name="DC-total-planned-capacity",
    )

# ============================================================================
# Builder: assemble extra_functionality callback
# ============================================================================

def build_extra_functionality(
    n: pypsa.Network,
    dc_names: List[str],
    *,
    policy: str = "ref",
    penetration: float = 1.0,
    flexibility_pct: float = 0.0,
    clean_techs: Optional[List[str]] = None,
    storage_charge_techs: Optional[List[str]] = None,
    storage_discharge_techs: Optional[List[str]] = None,
    grid_cfe: Optional[Dict[str, pd.Series]] = None,
    excess_share: float = 0.0,
    spatial_shifting: bool = True,
    temporal_shifting: bool = True,
    netshift_zero: bool = True,
    res_techs: Optional[List[str]] = None,
    vl_carrier: str = "virtual_link",
    dsm_carrier: str = "dsm",

    #for connection study
    connection_allocation=False,
    integrated_study = False,
    planned_capacity_mw=None,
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
        Maximum load deviation in percent. For extendable negative
        data-center generators, this is also the allowed dispatch deviation;
        match it to ``dispatch_flexibility_pct`` passed to ``add_datacenter``.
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

    dc_generators = n.generators.index[
    n.generators.carrier == "data_center load"
        ]

    print(f"Data-center generators before building extra functionality: {dc_generators}")

    # The returned closure captures everything above by reference,
    # so grid_cfe can be mutated between iterations.
    def extra_functionality(n, snapshots):

        battery_parity_constraint(n)

        print("===========================================================================")
        print(f"scenario config: temporal: {temporal_shifting}, spatial: {spatial_shifting}, integrated study: {integrated_study}")
        print("===========================================================================")

        if spatial_shifting and temporal_shifting: # both flex case
            combined_shift_constraint(
                n, dc_names, flexibility_pct,
                vl_carrier=vl_carrier, dsm_carrier=dsm_carrier,
            )
        elif (spatial_shifting and not integrated_study): # in integrated study this is handled by dispatching limits
            spatial_shift_constraint( #bounded constraint
                n, dc_names, flexibility_pct, vl_carrier=vl_carrier,
            )
        elif temporal_shifting:
            temporal_shift_constraint( #bounded  constraint
                n, dc_names, flexibility_pct, dsm_carrier=dsm_carrier, integrated_study=integrated_study,
            )

        # no flexibility constraints if both flags are False
        else:
            pass

        # these constrain are unchanged because it check links paraeters not the dispatch
        if temporal_shifting: #daily conservation constraint
            dsm_daily_conservation(n, dc_names, dsm_carrier=dsm_carrier)
        if netshift_zero: #spatial shifting conservation constraint
            net_spatial_shift_zero(n, dc_names, vl_carrier=vl_carrier)

        # if policy == "test_ss" include a term in the objective function to incentivise spatial shifting, to test if the loads can shifted between DCs 
        if policy == "test_ss":
            m = n.model
    
            # Virtual links
            vl_links = n.links.index[
                n.links.carrier == "virtual_link"
            ]
    
            if len(vl_links) == 0:
                print("WARNING: No virtual links found.")
                return
    
            print(f"Found {len(vl_links)} virtual links")
    
            # Link flow variable
            link_p = m.variables["Link-p"]
    
            # Select virtual links
            vl_p = link_p.sel(name=vl_links)
    
            # Artificial reward £/MWh
            shift_reward = 100.0
    
            # Reward spatial shifting
            shift_term = -shift_reward * vl_p.sum()
    
            # Add to existing PyPSA objective
            m.objective += shift_term
    
            print(
                f"Added spatial-shifting reward: "
                f"{shift_reward} per MWh"
            )

        dc_generators = n.generators.index[
        n.generators.carrier == "data_center load"
            ]

        print(f"Data-center generators under building extra functionality: {dc_generators}")

        # dc_dispatch_constraint_from_opt_capacity(
        #     n, dc_names, flexibility_pct,
        # )

        # check if it is under connection study
        if connection_allocation or integrated_study:

            print(f"Adding data center capacity allocation constraint with planned capacity {planned_capacity_mw} MW")
            #check if the dc generator reach this stage

            dc_generators = n.generators.index[
            n.generators.carrier == "data_center load"
                ]

            print(f"Data-center generators before adding the total constraint: {dc_generators}")

            dc_capacity_allocation_constraint(
                n,
                planned_capacity_mw,
                carrier="data_center load"
            )

        # extrafunctionality when both model are integrated
        

    #return extra_functionality(n, n.snapshots)
    return extra_functionality
