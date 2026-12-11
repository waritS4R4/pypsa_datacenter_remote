# this is the original file from the pypsa-dc repo, with some modifications to the constraints 
# to include the weighting in the sum, 
# so that the energy is conserved, not just the power.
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


# ============================================================================
# Helper functions
# ============================================================================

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


# ============================================================================
# Spatial shifting
# ============================================================================

def spatial_shift_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    flexibility_pct: float,
    vl_carrier: str = "virtual_link",
) -> None:
    """
    Limit spatial workload redistribution at each data centre.

    For each DC i and snapshot t:

        -delta * L_i,t
        <=
        received_i,t - sent_i,t
        <=
        delta * L_i,t

    Spatial workload is automatically conserved system-wide because
    each virtual-link flow leaves one DC and enters another DC.

    Therefore, no additional system-wide spatial conservation
    constraint is required.

    Parameters
    ----------
    n : pypsa.Network
        Network whose optimisation model has already been created.

    dc_names : list of str
        Data-centre bus names.

    flexibility_pct : float
        Maximum spatial deviation from the baseline load in percent.

        Example:
            flexibility_pct = 20

        allows:
            +/- 20% of the baseline DC workload.

    vl_carrier : str
        Carrier used for virtual spatial-shifting links.
    """

    delta = flexibility_pct / 100.0

    vls = n.links[
        n.links.carrier == vl_carrier
    ]

    for name in dc_names:

        # --------------------------------------------------------
        # Virtual links sending workload from this DC
        # --------------------------------------------------------

        vls_snd = vls.query(
            "bus0 == @name"
        ).index

        # --------------------------------------------------------
        # Virtual links receiving workload at this DC
        # --------------------------------------------------------

        vls_rec = vls.query(
            "bus1 == @name"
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

        # Baseline DC workload
        load = n.loads_t.p_set[
            f"{name} load"
        ]

        # Maximum permitted spatial deviation
        limit = load * delta

        # Net spatial change:
        #
        # positive -> DC receives additional workload
        # negative -> DC sends workload elsewhere
        net_spatial_shift = rec - snd

        n.model.add_constraints(
            net_spatial_shift <= limit,
            name=f"VL-upper_{name}",
        )

        n.model.add_constraints(
            net_spatial_shift >= -limit,
            name=f"VL-lower_{name}",
        )


# ============================================================================
# Temporal shifting
# ============================================================================

def temporal_shift_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    flexibility_pct: float,
    dsm_carrier: str = "dsm",
) -> None:
    """
    Limit temporal workload shifting at each data centre.

    For each DC i and snapshot t:

        -delta * L_i,t
        <=
        delayin_i,t - delayout_i,t
        <=
        delta * L_i,t

    Parameters
    ----------
    n : pypsa.Network

    dc_names : list of str
        Data-centre bus names.

    flexibility_pct : float
        Maximum temporal deviation in percent.

    dsm_carrier : str
        Carrier used for DSM links.
    """

    delta = flexibility_pct / 100.0

    dsm = n.links[
        n.links.carrier == dsm_carrier
    ]

    for name in dc_names:

        # DC -> DSM
        dsm_delayin = dsm.query(
            "bus0 == @name"
        ).index

        # DSM -> DC
        dsm_delayout = dsm.query(
            "bus1 == @name"
        ).index

        delayin = _sum_model_var(
            n,
            "Link-p",
            dsm_delayin,
        )

        delayout = _sum_model_var(
            n,
            "Link-p",
            dsm_delayout,
        )

        load = n.loads_t.p_set[
            f"{name} load"
        ]

        limit = load * delta

        # Keep the same sign convention used elsewhere:
        #
        # temporal adjustment = delayin - delayout
        temporal_shift = (
            delayin
            - delayout
        )

        n.model.add_constraints(
            temporal_shift <= limit,
            name=f"DSM-upper_{name}",
        )

        n.model.add_constraints(
            temporal_shift >= -limit,
            name=f"DSM-lower_{name}",
        )


# ============================================================================
# Combined spatial + temporal shifting
# ============================================================================

def combined_shift_constraint(
    n: pypsa.Network,
    dc_names: List[str],
    flexibility_pct: float,
    vl_carrier: str = "virtual_link",
    dsm_carrier: str = "dsm",
) -> None:
    """
    Apply one shared flexibility limit to spatial + temporal shifting.

    For each DC i and snapshot t:

        delta_L_i,t
        =
        spatial_shift_i,t
        +
        temporal_shift_i,t

    where:

        spatial_shift
        =
        received - sent

    and:

        temporal_shift
        =
        delayin - delayout

    The combined deviation is constrained by:

        -delta * L_i,t
        <=
        delta_L_i,t
        <=
        delta * L_i,t

    This prevents spatial and temporal flexibility from each independently
    using the full flexibility allowance.

    Example
    -------
    For a 100 MW DC with 20% flexibility:

        total spatial + temporal deviation <= 20 MW

    rather than allowing:
        20 MW spatial + 20 MW temporal = 40 MW.

    Parameters
    ----------
    n : pypsa.Network

    dc_names : list of str

    flexibility_pct : float

    vl_carrier : str

    dsm_carrier : str
    """

    delta = flexibility_pct / 100.0

    vls = n.links[
        n.links.carrier == vl_carrier
    ]

    dsm = n.links[
        n.links.carrier == dsm_carrier
    ]

    for name in dc_names:

        # ========================================================
        # Spatial shifting
        # ========================================================

        vls_snd = vls.query(
            "bus0 == @name"
        ).index

        vls_rec = vls.query(
            "bus1 == @name"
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

        spatial_shift = (
            rec
            - snd
        )


        # ========================================================
        # Temporal shifting
        # ========================================================

        dsm_delayin = dsm.query(
            "bus0 == @name"
        ).index

        dsm_delayout = dsm.query(
            "bus1 == @name"
        ).index

        delayin = _sum_model_var(
            n,
            "Link-p",
            dsm_delayin,
        )

        delayout = _sum_model_var(
            n,
            "Link-p",
            dsm_delayout,
        )

        temporal_shift = (
            delayin
            - delayout
        )


        # ========================================================
        # Shared flexibility budget
        # ========================================================

        combined_shift = (
            spatial_shift
            + temporal_shift
        )

        load = n.loads_t.p_set[
            f"{name} load"
        ]

        limit = load * delta

        n.model.add_constraints(
            combined_shift <= limit,
            name=f"DC-flex-upper_{name}",
        )

        n.model.add_constraints(
            combined_shift >= -limit,
            name=f"DC-flex-lower_{name}",
        )


# ============================================================================
# Temporal workload conservation
# ============================================================================

# Change from the last version is that now the weighting are included in the sum, so that the energy is conserved, not just the power.
def dsm_daily_conservation(
    n: pypsa.Network,
    dc_names: List[str],
    dsm_carrier: str = "dsm",
) -> None:
    """
    Ensure temporally shifted computing workload is completed
    within the same day.

    For every data centre i and day d:

        sum_t delayin_i,t
        =
        sum_t delayout_i,t

    Spatial shifting is NOT included here because spatial workload
    redistribution is already conserved automatically through the
    virtual-link topology.

    Parameters
    ----------
    n : pypsa.Network

    dc_names : list of str

    dsm_carrier : str
    """

    dsm = n.links[
        n.links.carrier == dsm_carrier
    ]

    weights = n.snapshot_weightings[
        "generators"
    ]

    snapshots = n.snapshots

    # Calendar-day grouping
    day_groups = (
        snapshots
        .to_series()
        .groupby(
            snapshots.to_series().dt.date
        )
    )

    for name in dc_names:

        # DC -> DSM
        delayin_links = dsm.query(
            "bus0 == @name"
        ).index

        # DSM -> DC
        delayout_links = dsm.query(
            "bus1 == @name"
        ).index

        delayin = _sum_model_var(
            n,
            "Link-p",
            delayin_links,
        )

        delayout = _sum_model_var(
            n,
            "Link-p",
            delayout_links,
        )

        for day, day_snapshots in day_groups:

            day_snapshots = (
                day_snapshots.index
            )

            day_weights = weights.loc[
                day_snapshots
            ]

            delayed_energy = (
                delayin.loc[
                    day_snapshots
                ]
                * day_weights
            ).sum()

            recovered_energy = (
                delayout.loc[
                    day_snapshots
                ]
                * day_weights
            ).sum()

            n.model.add_constraints(
                delayed_energy
                ==
                recovered_energy,
                name=(
                    f"DSM-conservation_"
                    f"{name}_"
                    f"{day:%Y%m%d}"
                ),
            )


# ============================================================================
# Battery parity
# ============================================================================

def battery_parity_constraint(
    n: pypsa.Network,
) -> None:
    """
    Enforce charger capacity =
    efficiency * discharger capacity
    for extendable batteries.
    """

    discharger_bool = (
        n.links.index.str.contains(
            "battery discharger"
        )
    )

    charger_bool = (
        n.links.index.str.contains(
            "battery charger"
        )
    )

    dischargers_ext = (
        n.links[
            discharger_bool
        ]
        .query("p_nom_extendable")
        .index
    )

    chargers_ext = (
        n.links[
            charger_bool
        ]
        .query("p_nom_extendable")
        .index
    )

    if (
        not len(dischargers_ext)
        or not len(chargers_ext)
    ):
        return

    eff = n.links.loc[
        dischargers_ext,
        "efficiency",
    ].values

    lhs = (
        n.model[
            "Link-p_nom"
        ].loc[
            chargers_ext
        ]
        -
        n.model[
            "Link-p_nom"
        ].loc[
            dischargers_ext
        ]
        * eff
    )

    n.model.add_constraints(
        lhs == 0,
        name="Link-charger_ratio",
    )


# ============================================================================
# Build extra functionality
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
    Return extra_functionality callback for PyPSA.

    Active flexibility logic
    ------------------------

    Spatial only:
        spatial_shift_constraint()

    Temporal only:
        temporal_shift_constraint()
        +
        dsm_daily_conservation()

    Spatial + temporal:
        combined_shift_constraint()
        +
        dsm_daily_conservation()

    Notes
    -----
    No additional spatial system-wide conservation constraint is
    required because directed virtual-link flows automatically
    conserve workload across the DC fleet.

    The ``netshift_zero`` argument is retained here only for
    backwards compatibility with existing configuration files,
    but it is no longer used.
    """

    if clean_techs is None:
        clean_techs = [
            "onwind",
            "solar",
        ]

    if storage_charge_techs is None:
        storage_charge_techs = []

    if storage_discharge_techs is None:
        storage_discharge_techs = []

    if grid_cfe is None:
        grid_cfe = {}

    if res_techs is None:
        res_techs = [
            "onwind",
            "solar",
        ]


    def extra_functionality(
        n,
        snapshots,
    ):

        # --------------------------------------------------------
        # Battery sizing constraint
        # --------------------------------------------------------

        battery_parity_constraint(n)


        # ========================================================
        # BOTH spatial and temporal shifting
        # ========================================================

        if (
            spatial_shifting
            and temporal_shifting
        ):

            combined_shift_constraint(
                n=n,
                dc_names=dc_names,
                flexibility_pct=flexibility_pct,
                vl_carrier=vl_carrier,
                dsm_carrier=dsm_carrier,
            )

            # Temporal work still needs to be completed.
            dsm_daily_conservation(
                n=n,
                dc_names=dc_names,
                dsm_carrier=dsm_carrier,
            )


        # ========================================================
        # Spatial shifting only
        # ========================================================

        elif spatial_shifting:

            spatial_shift_constraint(
                n=n,
                dc_names=dc_names,
                flexibility_pct=flexibility_pct,
                vl_carrier=vl_carrier,
            )

            # IMPORTANT:
            #
            # Do NOT add net_spatial_shift_zero().
            #
            # Spatial workload conservation follows automatically
            # from the directed virtual links:
            #
            # workload sent by one DC =
            # workload received by another DC.


        # ========================================================
        # Temporal shifting only
        # ========================================================

        elif temporal_shifting:

            temporal_shift_constraint(
                n=n,
                dc_names=dc_names,
                flexibility_pct=flexibility_pct,
                dsm_carrier=dsm_carrier,
            )

            dsm_daily_conservation(
                n=n,
                dc_names=dc_names,
                dsm_carrier=dsm_carrier,
            )


        # ========================================================
        # No flexibility
        # ========================================================

        else:
            pass


    return extra_functionality