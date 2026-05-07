# SPDX-License-Identifier: MIT
"""
pypsa_datacenter — Reusable data center flexibility modeling for PyPSA.

Extracted and generalized from:
    Irieo/space-time-optimization (Riepin & Brown, 2023)
    "Spatio-temporal load shifting for truly clean computing"

This package adds data center components, spatial/temporal load shifting,
and 24/7 CFE constraints to any PyPSA network.
"""

from pypsa_datacenter.components import (
    add_datacenter,
    add_virtual_links,
    add_dsm,
    revert_link_signs,
)
from pypsa_datacenter.constraints import build_extra_functionality
from pypsa_datacenter.grid_cfe import calculate_grid_cfe
from pypsa_datacenter.palettes import palette, load_profile
from pypsa_datacenter.ukpn_profiles import ukpn_load_profile

__all__ = [
    "add_datacenter",
    "add_virtual_links",
    "add_dsm",
    "revert_link_signs",
    "build_extra_functionality",
    "calculate_grid_cfe",
    "palette",
    "load_profile",
    "ukpn_load_profile",
]
