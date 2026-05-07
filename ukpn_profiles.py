# SPDX-License-Identifier: MIT
"""
ukpn_profiles — Download, clean, and use UKPN data centre load profiles.

Data source: UK Power Networks Open Data Portal (CC BY 4.0)
https://ukpowernetworks.opendatasoft.com

Four datasets:
  1. DC Demand Profiles  — 96 individual DCs, half-hourly utilisation ratios
  2. DC Utilisation       — max observed utilisation per DC (summary)
  3. DCs by Local Auth.   — aggregate capacity by local authority
  4. Standard Profiles    — UKPN's official planning profiles (incl. DC)

Quick start
-----------
    >>> from pypsa_datacenter.ukpn_profiles import load_profiles, ukpn_load_profile
    >>> df = load_profiles()                        # cleaned per-DC data
    >>> profile = ukpn_load_profile(n, load_mw=50)  # PyPSA-ready time series

Manual CSV download (recommended for large files)
-------------------------------------------------
The DC Demand Profiles dataset is ~54 MB (504K rows, our 10% API sample).
It is faster to download CSV files directly from the portal than through the API:

    https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-data-centre-demand-profiles/export/
    https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-data-centre-utilisation/export/
    https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-data-centres-by-local-authority/export/
    https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-standard-profiles-electricity-demand/export/

Place them in data/ as:
    data/ukpn_dc_profiles.csv
    data/ukpn_dc_utilisation.csv
    data/ukpn_dc_by_la.csv
    data/ukpn_standard_profiles.csv
"""

import os
import logging
from pathlib import Path
from typing import Optional, List, Literal

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------

DATA_DIR = Path(__file__).parent / "data"

FILENAMES = {
    "profiles": "ukpn_dc_profiles.csv",
    "utilisation": "ukpn_dc_utilisation.csv",
    "local_authority": "ukpn_dc_by_la.csv",
    "standard": "ukpn_standard_profiles.csv",
}

DATASET_IDS = {
    "profiles": "ukpn-data-centre-demand-profiles",
    "utilisation": "ukpn-data-centre-utilisation",
    "local_authority": "ukpn-data-centres-by-local-authority",
    "standard": "ukpn-standard-profiles-electricity-demand",
}

API_BASE = "https://ukpowernetworks.opendatasoft.com/api/explore/v2.1/catalog/datasets"

# Pre-computed normalised hourly profiles (mean=1.0, 24 values h0–h23).
# Derived from UKPN per-DC data (504K records, 96 DCs).
NORMALISED_PROFILES = {
    "all": [
        0.990, 0.981, 0.979, 0.971, 0.976, 0.977, 0.992, 1.000,
        1.002, 1.019, 1.017, 1.018, 1.023, 1.033, 1.019, 1.028,
        1.014, 1.015, 1.004, 0.997, 0.997, 0.990, 0.983, 0.977,
    ],
    "colocated": [
        0.989, 0.982, 0.977, 0.973, 0.977, 0.977, 0.994, 1.000,
        1.003, 1.021, 1.016, 1.018, 1.021, 1.035, 1.017, 1.029,
        1.015, 1.017, 1.002, 0.995, 0.998, 0.991, 0.979, 0.976,
    ],
    "enterprise": [
        0.998, 0.977, 0.992, 0.960, 0.972, 0.976, 0.979, 1.003,
        0.998, 1.006, 1.023, 1.016, 1.031, 1.024, 1.030, 1.021,
        1.012, 1.008, 1.012, 1.004, 0.989, 0.988, 1.001, 0.979,
    ],
    "flat": [
        1.003, 0.999, 0.993, 0.985, 0.986, 0.982, 0.996, 0.993,
        0.993, 1.013, 1.003, 1.007, 1.002, 1.029, 1.006, 1.012,
        1.000, 1.013, 1.001, 1.004, 0.999, 1.001, 0.991, 0.992,
    ],
    "variable": [
        0.887, 0.868, 0.918, 0.900, 0.929, 0.953, 1.062, 1.087,
        1.084, 1.090, 1.074, 1.089, 1.110, 1.045, 1.070, 1.105,
        1.095, 1.051, 0.995, 0.953, 0.939, 0.934, 0.892, 0.870,
    ],
    "ukpn_standard": [
        0.989, 0.989, 0.989, 0.988, 0.990, 0.992, 0.994, 0.998,
        1.002, 1.005, 1.011, 1.014, 1.016, 1.015, 1.015, 1.014,
        1.009, 1.005, 1.001, 0.997, 0.994, 0.993, 0.991, 0.990,
    ],
}


# ═══════════════════════════════════════════════════════════════════════════
# 1. DOWNLOAD
# ═══════════════════════════════════════════════════════════════════════════

def download_dataset(
    dataset: str = "standard",
    api_key: Optional[str] = None,
    data_dir: Optional[Path] = None,
    overwrite: bool = False,
) -> Path:
    """
    Download a UKPN dataset via the OpenDataSoft CSV export endpoint.

    For the large DC Demand Profiles dataset (~54 MB+), it is faster to
    download the CSV directly from the portal export page in a browser:
        https://ukpowernetworks.opendatasoft.com/explore/dataset/
        ukpn-data-centre-demand-profiles/export/

    Parameters
    ----------
    dataset : str
        One of "profiles", "utilisation", "local_authority", "standard".
    api_key : str, optional
        OpenDataSoft API key.  If not provided, uses the environment
        variable UKPN_API_KEY.
    data_dir : Path, optional
        Directory to save to.  Defaults to ``data/`` beside this module.
    overwrite : bool
        If False (default), skip download when file already exists.

    Returns
    -------
    Path
        Path to the downloaded CSV file.
    """
    import requests

    if dataset not in DATASET_IDS:
        raise ValueError(
            f"Unknown dataset '{dataset}'. Choose from {list(DATASET_IDS)}."
        )

    data_dir = Path(data_dir) if data_dir else DATA_DIR
    data_dir.mkdir(parents=True, exist_ok=True)
    out_path = data_dir / FILENAMES[dataset]

    if out_path.exists() and not overwrite:
        logger.info("Already exists: %s (use overwrite=True to re-download)", out_path)
        return out_path

    api_key = api_key or os.environ.get("UKPN_API_KEY", "")
    dataset_id = DATASET_IDS[dataset]
    url = f"{API_BASE}/{dataset_id}/exports/csv"
    params = {"delimiter": ",", "list_separator": "|"}
    if api_key:
        params["apikey"] = api_key

    logger.info("Downloading %s from UKPN portal...", dataset_id)
    resp = requests.get(url, params=params, stream=True, timeout=120)
    resp.raise_for_status()

    with open(out_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=65536):
            f.write(chunk)

    size_mb = out_path.stat().st_size / 1e6
    logger.info("Saved %s (%.1f MB)", out_path, size_mb)
    return out_path


def download_all(api_key: Optional[str] = None, data_dir: Optional[Path] = None):
    """Download all four UKPN datasets (skips existing files)."""
    for ds in DATASET_IDS:
        download_dataset(ds, api_key=api_key, data_dir=data_dir)


# ═══════════════════════════════════════════════════════════════════════════
# 2. CLEANING & VALIDATION
# ═══════════════════════════════════════════════════════════════════════════

class CleaningReport:
    """Summary of what the cleaning step removed/flagged."""

    def __init__(self):
        self.original_rows = 0
        self.final_rows = 0
        self.dropped_nan_utilisation = 0
        self.dropped_nan_dc_type = 0
        self.dropped_duplicates = 0
        self.dropped_negative = 0
        self.flagged_zero = 0
        self.flagged_over_100 = 0
        self.flagged_over_150 = 0
        self.n_dcs_before = 0
        self.n_dcs_after = 0

    def __repr__(self):
        lines = [
            "UKPN Profiles Cleaning Report",
            "=" * 40,
            f"Original rows:          {self.original_rows:>10,}",
            f"Final rows:             {self.final_rows:>10,}",
            f"Dropped NaN utilisation: {self.dropped_nan_utilisation:>9,}",
            f"Dropped NaN dc_type:    {self.dropped_nan_dc_type:>10,}",
            f"Dropped duplicates:     {self.dropped_duplicates:>10,}",
            f"Dropped negative:       {self.dropped_negative:>10,}",
            f"Flagged zero util:      {self.flagged_zero:>10,}",
            f"Flagged >100% util:     {self.flagged_over_100:>10,}",
            f"  of which >150%:       {self.flagged_over_150:>10,}",
            f"DCs before / after:     {self.n_dcs_before:>5} / {self.n_dcs_after}",
        ]
        return "\n".join(lines)


def clean_profiles(
    df: pd.DataFrame,
    drop_zero: bool = False,
    max_utilisation: Optional[float] = None,
    min_readings_per_dc: int = 100,
) -> tuple:
    """
    Clean the raw DC Demand Profiles data.

    Operations:
      - Parse timestamps to UTC datetime
      - Drop rows with NaN utilisation or NaN dc_type
      - Drop duplicate (DC, timestamp) rows
      - Drop negative utilisation (data error)
      - Flag zero utilisation (kept by default; drop with ``drop_zero=True``)
      - Flag >100% utilisation (kept; physically possible but unusual)
      - Optionally cap or drop rows above ``max_utilisation``
      - Drop DCs with fewer than ``min_readings_per_dc`` valid readings

    Parameters
    ----------
    df : DataFrame
        Raw profiles data (as loaded from ukpn_dc_profiles.csv).
    drop_zero : bool
        If True, remove rows where utilisation == 0 (likely meter outage).
    max_utilisation : float, optional
        If set, drop rows where utilisation exceeds this value (e.g. 1.5).
    min_readings_per_dc : int
        Drop DCs with fewer than this many readings after cleaning.

    Returns
    -------
    (DataFrame, CleaningReport)
        Cleaned data and a summary report.
    """
    report = CleaningReport()
    report.original_rows = len(df)
    report.n_dcs_before = df["anonymised_data_centre_name"].nunique()

    # Parse timestamps
    df = df.copy()
    df["utc_timestamp"] = pd.to_datetime(df["utc_timestamp"], utc=True)
    if "local_timestamp" in df.columns:
        df["local_timestamp"] = pd.to_datetime(df["local_timestamp"])

    # Drop NaN utilisation
    mask_nan_util = df["hh_utilisation_ratio"].isna()
    report.dropped_nan_utilisation = mask_nan_util.sum()
    df = df[~mask_nan_util]

    # Drop NaN dc_type
    mask_nan_type = df["dc_type"].isna()
    report.dropped_nan_dc_type = mask_nan_type.sum()
    df = df[~mask_nan_type]

    # Drop duplicates
    n_before = len(df)
    df = df.drop_duplicates(subset=["anonymised_data_centre_name", "utc_timestamp"])
    report.dropped_duplicates = n_before - len(df)

    # Drop negative
    mask_neg = df["hh_utilisation_ratio"] < 0
    report.dropped_negative = mask_neg.sum()
    df = df[~mask_neg]

    # Flag zero utilisation
    report.flagged_zero = (df["hh_utilisation_ratio"] == 0).sum()
    if drop_zero:
        df = df[df["hh_utilisation_ratio"] > 0]

    # Flag high utilisation
    report.flagged_over_100 = (df["hh_utilisation_ratio"] > 1.0).sum()
    report.flagged_over_150 = (df["hh_utilisation_ratio"] > 1.5).sum()
    if max_utilisation is not None:
        df = df[df["hh_utilisation_ratio"] <= max_utilisation]

    # Drop sparse DCs
    counts = df.groupby("anonymised_data_centre_name").size()
    valid_dcs = counts[counts >= min_readings_per_dc].index
    df = df[df["anonymised_data_centre_name"].isin(valid_dcs)]

    # Sort
    df = df.sort_values(
        ["anonymised_data_centre_name", "utc_timestamp"]
    ).reset_index(drop=True)

    report.final_rows = len(df)
    report.n_dcs_after = df["anonymised_data_centre_name"].nunique()

    return df, report


# ═══════════════════════════════════════════════════════════════════════════
# 3. LOADING — convenient entry points
# ═══════════════════════════════════════════════════════════════════════════

def load_profiles(
    data_dir: Optional[Path] = None,
    clean: bool = True,
    **clean_kwargs,
) -> pd.DataFrame:
    """
    Load the DC Demand Profiles CSV (cleaned by default).

    Parameters
    ----------
    data_dir : Path, optional
        Directory containing the CSV.  Defaults to ``data/``.
    clean : bool
        If True (default), run ``clean_profiles()`` on the raw data.
    **clean_kwargs
        Passed to ``clean_profiles()`` (e.g. ``drop_zero=True``).

    Returns
    -------
    DataFrame
        Columns: anonymised_data_centre_name, dc_type,
        cleansed_voltage_level, utc_timestamp, hh_utilisation_ratio.
    """
    data_dir = Path(data_dir) if data_dir else DATA_DIR
    path = data_dir / FILENAMES["profiles"]
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Download it first with download_dataset('profiles') "
            f"or manually from the UKPN portal export page."
        )
    df = pd.read_csv(path)
    if clean:
        df, report = clean_profiles(df, **clean_kwargs)
        logger.info("%s", report)
    return df


def load_utilisation(data_dir: Optional[Path] = None) -> pd.DataFrame:
    """Load the DC Utilisation summary CSV."""
    data_dir = Path(data_dir) if data_dir else DATA_DIR
    path = data_dir / FILENAMES["utilisation"]
    if not path.exists():
        raise FileNotFoundError(f"{path} not found.")
    return pd.read_csv(path)


def load_standard_profiles(data_dir: Optional[Path] = None) -> pd.DataFrame:
    """
    Load UKPN standard demand profiles (17,520 half-hourly records, 1 year).

    Returns a DataFrame with UTC timestamp index and columns for each
    demand type (datacentre, domestic, commercial, etc.).
    """
    data_dir = Path(data_dir) if data_dir else DATA_DIR
    path = data_dir / FILENAMES["standard"]
    if not path.exists():
        raise FileNotFoundError(f"{path} not found.")
    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()
    return df


# ═══════════════════════════════════════════════════════════════════════════
# 4. PROFILE EXTRACTION & STATISTICS
# ═══════════════════════════════════════════════════════════════════════════

def dc_summary(df: pd.DataFrame) -> pd.DataFrame:
    """
    Per-DC summary statistics from cleaned profiles data.

    Returns a DataFrame indexed by DC name with columns:
        dc_type, voltage, mean_util, std_util, min_util, max_util,
        load_factor, cv, diurnal_range_pct, n_readings.
    """
    df = df.copy()
    df["hour"] = df["utc_timestamp"].dt.hour

    records = []
    for name, grp in df.groupby("anonymised_data_centre_name"):
        u = grp["hh_utilisation_ratio"]
        hourly_mean = grp.groupby("hour")["hh_utilisation_ratio"].mean()
        diurnal_range = (
            (hourly_mean.max() - hourly_mean.min()) / hourly_mean.mean() * 100
            if hourly_mean.mean() > 0 else 0
        )
        records.append({
            "dc_name": name,
            "dc_type": grp["dc_type"].iloc[0],
            "voltage": grp["cleansed_voltage_level"].iloc[0],
            "mean_util": u.mean(),
            "std_util": u.std(),
            "min_util": u.min(),
            "max_util": u.max(),
            "load_factor": u.mean() / u.max() if u.max() > 0 else 0,
            "cv": u.std() / u.mean() if u.mean() > 0 else 0,
            "diurnal_range_pct": diurnal_range,
            "n_readings": len(grp),
        })

    return pd.DataFrame(records).set_index("dc_name")


def normalised_hourly_profile(
    df: pd.DataFrame,
    dc_type: Optional[str] = None,
) -> pd.Series:
    """
    Compute a normalised (mean=1) hourly profile from per-DC data.

    Parameters
    ----------
    df : DataFrame
        Cleaned profiles data.
    dc_type : str, optional
        Filter to "Co-located" or "Enterprise".  None = all DCs.

    Returns
    -------
    pd.Series
        24-element series indexed by hour (0–23), values around 1.0.
    """
    if dc_type is not None:
        df = df[df["dc_type"] == dc_type]
    df = df.copy()
    df["hour"] = df["utc_timestamp"].dt.hour
    hourly = df.groupby("hour")["hh_utilisation_ratio"].mean()
    return hourly / hourly.mean()


# ═══════════════════════════════════════════════════════════════════════════
# 5. PYPSA INTEGRATION
# ═══════════════════════════════════════════════════════════════════════════

def ukpn_load_profile(
    n,
    load_mw: float = 100.0,
    profile: str = "colocated",
    seasonal: bool = False,
    data_dir: Optional[Path] = None,
) -> pd.Series:
    """
    Create a PyPSA-ready data centre load profile using UKPN shapes.

    Uses pre-computed normalised hourly profiles from real UKPN data
    to modulate a constant baseload.  Optionally overlays the seasonal
    pattern from the UKPN standard profiles dataset.

    Parameters
    ----------
    n : pypsa.Network
        Network whose ``snapshots`` define the time index.
    load_mw : float
        Nominal data centre load (MW).  The profile oscillates around
        this value.
    profile : str
        Which normalised shape to use.  One of:
        "all", "colocated", "enterprise", "flat", "variable",
        "ukpn_standard".  Default: "colocated".
    seasonal : bool
        If True, overlay monthly scaling from the UKPN standard profiles
        dataset (requires ``data/ukpn_standard_profiles.csv``).
        The seasonal factor modulates the hourly shape so that summer
        months are ~5% higher and winter ~5% lower (cooling effect).
    data_dir : Path, optional
        Where to find the standard profiles CSV (for seasonal=True).

    Returns
    -------
    pd.Series
        Load time series (MW) indexed by ``n.snapshots``.

    Examples
    --------
    >>> import pypsa
    >>> from pypsa_datacenter.ukpn_profiles import ukpn_load_profile
    >>> n = pypsa.Network()
    >>> n.set_snapshots(pd.date_range("2019", periods=8760, freq="h"))
    >>> profile = ukpn_load_profile(n, load_mw=50, profile="colocated")
    >>> n.add("Load", "DC1", bus="bus0", p_set=profile)
    """
    if profile not in NORMALISED_PROFILES:
        raise ValueError(
            f"Unknown profile '{profile}'. "
            f"Choose from {list(NORMALISED_PROFILES)}."
        )

    shape_24 = np.array(NORMALISED_PROFILES[profile])

    # Map each snapshot hour to the shape
    hours = n.snapshots.hour
    hourly_factor = pd.Series(shape_24[hours], index=n.snapshots)

    if seasonal:
        monthly_factor = _seasonal_factors(n.snapshots, data_dir)
        load = load_mw * hourly_factor * monthly_factor
    else:
        load = load_mw * hourly_factor

    load.name = f"dc_load_{profile}"
    return load


def _seasonal_factors(snapshots, data_dir=None):
    """Monthly scaling factors from the UKPN standard DC profile."""
    data_dir = Path(data_dir) if data_dir else DATA_DIR
    path = data_dir / FILENAMES["standard"]

    if path.exists():
        sp = pd.read_csv(path)
        sp["timestamp"] = pd.to_datetime(sp["timestamp"], utc=True)
        sp["month"] = sp["timestamp"].dt.month
        monthly_means = sp.groupby("month")["datacentre"].mean()
        overall_mean = sp["datacentre"].mean()
        monthly_factor_map = (monthly_means / overall_mean).to_dict()
    else:
        # Fallback: hard-coded from our analysis
        logger.warning(
            "Standard profiles CSV not found at %s; using hard-coded seasonal factors.",
            path,
        )
        monthly_factor_map = {
            1: 1.023, 2: 1.030, 3: 1.012, 4: 1.013,
            5: 0.973, 6: 1.047, 7: 1.016, 8: 0.998,
            9: 0.998, 10: 0.976, 11: 0.972, 12: 0.945,
        }

    months = snapshots.month
    return pd.Series(
        [monthly_factor_map.get(m, 1.0) for m in months],
        index=snapshots,
    )


# ═══════════════════════════════════════════════════════════════════════════
# 6. SINGLE-DC PROFILE EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════

def get_dc_profile(
    df: pd.DataFrame,
    dc_name: str,
    resample: Optional[str] = None,
) -> pd.Series:
    """
    Extract a single DC's utilisation time series.

    Parameters
    ----------
    df : DataFrame
        Cleaned profiles data.
    dc_name : str
        E.g. "Data Centre #12".
    resample : str, optional
        Resample frequency (e.g. "1h", "1D").  None = raw half-hourly.

    Returns
    -------
    pd.Series
        Utilisation ratio indexed by UTC timestamp.
    """
    dc = df[df["anonymised_data_centre_name"] == dc_name].copy()
    if dc.empty:
        available = sorted(df["anonymised_data_centre_name"].unique())
        raise ValueError(
            f"DC '{dc_name}' not found. Available: {available[:10]}..."
        )
    ts = dc.set_index("utc_timestamp")["hh_utilisation_ratio"].sort_index()
    if resample:
        ts = ts.resample(resample).mean()
    return ts


# ═══════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(
        description="UKPN data centre profiles: download, clean, inspect."
    )
    sub = parser.add_subparsers(dest="command")

    # download
    p_dl = sub.add_parser("download", help="Download datasets from UKPN portal")
    p_dl.add_argument(
        "dataset",
        nargs="?",
        default="all",
        choices=["all", "profiles", "utilisation", "local_authority", "standard"],
    )
    p_dl.add_argument("--api-key", default=None)
    p_dl.add_argument("--overwrite", action="store_true")

    # clean
    p_cl = sub.add_parser("clean", help="Load & clean profiles, print report")
    p_cl.add_argument("--drop-zero", action="store_true")
    p_cl.add_argument("--max-util", type=float, default=None)

    # summary
    p_su = sub.add_parser("summary", help="Print per-DC summary statistics")

    # profile
    p_pr = sub.add_parser("profile", help="Print a normalised hourly profile")
    p_pr.add_argument(
        "name",
        nargs="?",
        default="colocated",
        choices=list(NORMALISED_PROFILES.keys()),
    )

    args = parser.parse_args()

    if args.command == "download":
        if args.dataset == "all":
            download_all(api_key=args.api_key)
        else:
            download_dataset(args.dataset, api_key=args.api_key, overwrite=args.overwrite)

    elif args.command == "clean":
        df = load_profiles(clean=True, drop_zero=args.drop_zero, max_utilisation=args.max_util)
        print(f"\nCleaned data: {len(df):,} rows, {df['anonymised_data_centre_name'].nunique()} DCs")

    elif args.command == "summary":
        df = load_profiles()
        print(dc_summary(df).to_string())

    elif args.command == "profile":
        shape = NORMALISED_PROFILES[args.name]
        print(f"Normalised hourly profile: {args.name}")
        for h, v in enumerate(shape):
            bar = "#" * int((v - 0.85) * 200) if v > 0.85 else ""
            print(f"  h{h:02d}: {v:.4f}  {bar}")

    else:
        parser.print_help()
