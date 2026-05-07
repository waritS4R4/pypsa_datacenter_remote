# SPDX-License-Identifier: MIT
"""
Technology palettes and load profiles for data center modeling.
"""

import numpy as np
import pandas as pd
import pypsa
from typing import Dict, Any, List, Tuple, Optional


# ---------------------------------------------------------------------------
# Technology palettes
# ---------------------------------------------------------------------------

# Built-in palettes matching the original paper.
# Users can also pass custom dicts directly to add_datacenter().
PALETTES = {
    "p1": {
        "clean_techs": ["onwind", "solar"],
        "storage_techs": ["battery"],
        "storage_chargers": ["battery charger"],
        "storage_dischargers": ["battery discharger"],
    },
    "p2": {
        "clean_techs": ["onwind", "solar"],
        "storage_techs": ["battery", "hydrogen"],
        "storage_chargers": ["battery charger", "H2 Electrolysis"],
        "storage_dischargers": ["battery discharger", "H2 Fuel Cell"],
    },
    "p3": {
        "clean_techs": ["onwind", "solar", "allam_ccs"],
        "storage_techs": ["battery"],
        "storage_chargers": ["battery charger"],
        "storage_dischargers": ["battery discharger"],
    },
}


def palette(tech_palette: str) -> Tuple[List[str], List[str], List[str], List[str]]:
    """
    Return (clean_techs, storage_techs, storage_chargers, storage_dischargers)
    for a named palette.

    Parameters
    ----------
    tech_palette : str
        One of "p1", "p2", "p3".

    Returns
    -------
    tuple of four lists
    """
    if tech_palette not in PALETTES:
        raise ValueError(
            f"Unknown palette '{tech_palette}'. Choose from {list(PALETTES.keys())}."
        )
    p = PALETTES[tech_palette]
    return (
        p["clean_techs"],
        p["storage_techs"],
        p["storage_chargers"],
        p["storage_dischargers"],
    )


# ---------------------------------------------------------------------------
# Load profiles
# ---------------------------------------------------------------------------

# Pre-defined 24-hour shapes (fractions summing to 1.0).
LOAD_SHAPES = {
    "baseload": [1 / 24] * 24,
    "industry": [0.009] * 5
    + [0.016, 0.031, 0.07, 0.072, 0.073, 0.072, 0.07]
    + [0.052, 0.054, 0.066, 0.07, 0.068, 0.063]
    + [0.035] * 2
    + [0.045] * 2
    + [0.009],
}


def load_profile(
    n: pypsa.Network,
    load_mw: float = 100.0,
    profile_shape: str = "baseload",
    custom_shape: Optional[List[float]] = None,
) -> pd.Series:
    """
    Create an annual load profile for a data center.

    Parameters
    ----------
    n : pypsa.Network
        Network whose snapshots define the time index.
    load_mw : float
        Nominal data center load in MW.
    profile_shape : str
        Name of a built-in shape ("baseload" or "industry").
        Ignored if *custom_shape* is provided.
    custom_shape : list of float, optional
        A 24-element list of hourly fractions (must sum to ~1.0).

    Returns
    -------
    pd.Series
        Indexed by ``n.snapshots``.
    """
    if custom_shape is not None:
        shape = custom_shape
    elif profile_shape in LOAD_SHAPES:
        shape = LOAD_SHAPES[profile_shape]
    else:
        raise ValueError(
            f"Unknown profile_shape '{profile_shape}'. "
            f"Choose from {list(LOAD_SHAPES.keys())} or pass custom_shape."
        )

    # Detect time resolution from snapshot spacing
    if len(n.snapshots) > 1:
        freq_hours = (n.snapshots[1] - n.snapshots[0]).total_seconds() / 3600
        scaling = max(1, int(round(freq_hours)))
    else:
        scaling = 1

    load_day = load_mw * 24  # MWh per day
    load_profile_day = pd.Series(shape) * load_day

    if scaling > 1:
        load_profile_day = load_profile_day.groupby(
            np.arange(len(load_profile_day)) // scaling
        ).mean()

    n_days = len(n.snapshots) // len(load_profile_day)
    remainder = len(n.snapshots) % len(load_profile_day)
    parts = [load_profile_day] * n_days
    if remainder:
        parts.append(load_profile_day.iloc[:remainder])

    profile = pd.concat(parts, ignore_index=True)
    profile.index = n.snapshots
    return profile
