# UKPN Data Centre Demand Profiles — Analysis Notes

## Data Source

**UK Power Networks (UKPN)** publishes open data on data centre electricity demand
across its three licence areas in South-East England:

- **EPN** — Eastern Power Networks
- **LPN** — London Power Networks
- **SPN** — South Eastern Power Networks

Four related datasets (all CC BY 4.0):

| Dataset | What it contains | Individual profiles |
|---|---|---|
| [Data Centre Demand Profiles](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-data-centre-demand-profiles/) | Half-hourly load profiles (utilisation ratio) per DC, from Jan 2023 onwards | **96 DCs**, each with ~5,256 half-hourly readings (5.19M records total) |
| [Data Centre Utilisation](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-data-centre-utilisation/) | Maximum observed utilisation per DC | **89 DCs** (one summary row each, no time series) |
| [Data Centres by Local Authority](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-data-centres-by-local-authority/) | Operational and pipeline capacity (MVA) by local authority district | **39 districts** (aggregate capacity, no DC-level profiles) |
| [Standard Profiles for Electricity Demand](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-standard-profiles-electricity-demand/) | UKPN's official yearly demand profiles (incl. data centres) for planning studies | **1 DC profile** among 10 demand types (17,520 half-hourly steps) |

### How utilisation is measured

Loads are expressed as a **utilisation ratio**: the half-hourly observed import
apparent power (kVA) divided by the meter's maximum import capacity (kVA).

$$
\text{\% Utilisation} = \frac{\sum S_{\text{MPAN, half-hourly observed import}}}{\sum S_{\text{MPAN, Maximum Import Capacity}}}
$$

Where S = apparent power in kVA. For multi-metered sites, both numerator and
denominator are summed across all meter points.

Values above 1.0 (>100%) are possible when observed demand exceeds the declared
maximum import capacity.

### Anonymisation

Sites are anonymised — only voltage level and DC type are preserved. Nearly 100
operational sites were identified through internal desktop exercises and
corroborated with external sources.

---

## Data Centre Types

UKPN classifies data centres into two types based on ownership and tenancy model:

### Co-located (Colocation / Colo)

A **co-located** data centre is a facility where **one company owns and operates
the physical building and infrastructure** (power, cooling, network), but
**other customers rent space** to operate their own IT equipment as tenants.

- The DC operator provides the "shell": power feeds, cooling, physical security, network connectivity
- Tenants bring their own servers, storage, and networking gear (or rent them)
- Multiple tenants share the same facility
- Examples: Equinix, Digital Realty, CyrusOne, NTT, Global Switch

**Load characteristics**: Tends to be very stable/flat because multiple tenants
with different workload patterns average out. The facility operator has limited
control over individual tenant loads.

### Enterprise

An **enterprise** data centre is **owned and operated by a single company** for
its own internal use.

- The company owns both the building and the IT equipment
- Serves only that company's workloads (internal applications, databases, etc.)
- May be on-premises at a corporate campus or in a dedicated facility
- Examples: a bank's private DC, a retailer's warehouse computing facility

**Load characteristics**: Can be more variable because all workloads belong to
one organisation with correlated business hours. More likely to show
weekday/weekend and seasonal patterns.

### Voltage Levels

UKPN also classifies DCs by their grid connection voltage:

| Level | Abbreviation | Typical capacity | Typical DC size |
|---|---|---|---|
| **Extra-High Voltage** | EHV | 33–132 kV | Very large hyperscale or campus DCs (>20 MW) |
| **High Voltage** | HV | 11 kV | Medium to large DCs (1–20 MW) |
| **Low Voltage** | LV | 400 V | Small edge or enterprise DCs (<1 MW) |

---

## Dataset Summary

| Metric | Value |
|---|---|
| Records downloaded | 504,614 (of 5.19M total; API export limit) |
| Unique DCs | 96 (80 operational with >1% utilisation) |
| Date range | Feb 2023 – Nov 2024 |
| Time resolution | Half-hourly (48 readings/day) |
| DC types | 78 co-located, 18 enterprise |
| Voltage levels | 60 HV, 24 LV, 12 EHV |

### Type × Voltage Cross-Tab (number of DCs)

|  | EHV | HV | LV |
|---|---|---|---|
| **Co-located** | 9 | 50 | 19 |
| **Enterprise** | 3 | 10 | 5 |

---

## Key Findings

### 1. Most DCs are remarkably flat

The diurnal (time-of-day) variation was computed for each DC as:

$$
\text{Diurnal range (\%)} = \frac{\max(\bar{u}_h) - \min(\bar{u}_h)}{\text{mean}(\bar{u}_h)} \times 100
$$

where $\bar{u}_h$ is the mean utilisation at hour $h$.

| Category | DCs | Share | Description |
|---|---|---|---|
| **Flat** (<5% diurnal variation) | 33 | 41% | Near-constant 24/7 load |
| **Moderate** (5–20%) | 32 | 40% | Slight daytime bump |
| **Variable** (>20%) | 15 | 19% | Clear diurnal pattern |

### 2. Average diurnal pattern is subtle

| Type | Night (h0–h5) | Day (h9–h17) | Variation |
|---|---|---|---|
| **Co-located** | 0.214–0.216 | 0.222–0.227 | 6.0% |
| **Enterprise** | 0.199–0.205 | 0.208–0.214 | 7.5% |

Both types peak around **noon–1pm** and trough around **midnight–5am**.
Co-located facilities are slightly flatter than enterprise.

### 3. Weekday vs weekend is minor

- Co-located: weekday is **2.8% higher** than weekend on average
- Enterprise: weekday is **2.9% higher** than weekend
- The difference is concentrated in business hours (9am–5pm), where weekdays
  are 5–9% higher; nights are nearly identical

### 4. Seasonal variation

- **Co-located**: 7.5% seasonal range (lowest in Oct, highest in Aug) — likely
  driven by cooling load in summer
- **Enterprise**: 17.6% seasonal range — more sensitive to business cycles and
  seasonal workloads

### 5. Utilisation is low on average

| Metric | Value |
|---|---|
| Mean utilisation (across DCs) | 25.3% |
| Median utilisation | 21.9% |
| Mean load factor (mean/max) | 0.635 |
| Mean coefficient of variation | 0.310 |

Data centres are **massively over-provisioned** relative to actual consumption.
This is consistent with industry reports that typical DC utilisation is 20–40%.

### 6. Variation *between* DCs dominates

The spread between DCs is far larger than the time-of-day variation within any
single DC:

- **Between-DC standard deviation**: 0.22 (in utilisation ratio)
- **Within-DC diurnal variation**: ~0.01
- Top DC (#67): 148% utilisation (overloaded — demand exceeds declared capacity)
- Many DCs sit at just 1–5% utilisation

### 7. Utilisation by voltage level

| Voltage | Mean util | Std |
|---|---|---|
| High Voltage | 24.6% | 23.7% |
| Low Voltage | 19.2% | 17.7% |
| Extra-High Voltage | 11.9% | 13.7% |

EHV sites (the largest DCs) have the **lowest average utilisation** — these are
likely hyperscale facilities with large reserved capacity that is not yet fully
occupied.

### 8. Maximum observed utilisation (companion dataset)

From the separate utilisation dataset (89 DCs):

| Metric | Co-located | Enterprise |
|---|---|---|
| Mean max utilisation | 43.7% | 39.7% |
| Median max utilisation | 38.8% | 40.4% |
| Range | 1.7% – 182.0% | 0.4% – 89.8% |

Two DCs exceeded 100% max utilisation — their observed demand exceeded their
declared import capacity.

---

## Interesting Variable DCs

The 15 DCs with >20% diurnal variation are the most interesting for load
flexibility modeling:

| DC | Type | Voltage | Mean util | Diurnal var | Pattern |
|---|---|---|---|---|---|
| #58 | Co-located | HV | 22.4% | 68.7% | Classic office-hours (0.15 night → 0.30 day), strong weekday/weekend split |
| #95 | Co-located | LV | 16.8% | 65.7% | Double-peaked (morning+afternoon), near-zero weekends |
| #32 | Co-located | EHV | 3.4% | 63.5% | Noisy, low-util, irregular |
| #19 | Co-located | HV | 5.0% | 56.0% | Business-hours bump on weekdays |
| #73 | Co-located | LV | 1.5% | 53.4% | Small DC with clear office-hours shape |
| #60 | Co-located | HV | 9.5% | 50.7% | Smooth business-hours hump (0.07 → 0.12) |
| #1 | Enterprise | EHV | 2.3% | 42.6% | Low-util enterprise with slight daytime ramp |

DC #58 is the best example of a "variable enterprise workload hosted in a colo
facility" — it looks like an office-driven compute load rather than always-on
infrastructure.

---

## Normalized Hourly Profiles (for modeling)

Mean hourly profiles normalized to mean=1.0 (24 values, h0–h23):

### All operational DCs
```
0.990 0.981 0.979 0.971 0.976 0.977 0.992 1.000 1.002 1.019 1.017 1.018 1.023 1.033 1.019 1.028 1.014 1.015 1.004 0.997 0.997 0.990 0.983 0.977
```

### Co-located only
```
0.989 0.982 0.977 0.973 0.977 0.977 0.994 1.000 1.003 1.021 1.016 1.018 1.021 1.035 1.017 1.029 1.015 1.017 1.002 0.995 0.998 0.991 0.979 0.976
```

### Enterprise only
```
0.998 0.977 0.992 0.960 0.972 0.976 0.979 1.003 0.998 1.006 1.023 1.016 1.031 1.024 1.030 1.021 1.012 1.008 1.012 1.004 0.989 0.988 1.001 0.979
```

### Flat DCs only (41% of DCs)
```
1.003 0.999 0.993 0.985 0.986 0.982 0.996 0.993 0.993 1.013 1.003 1.007 1.002 1.029 1.006 1.012 1.000 1.013 1.001 1.004 0.999 1.001 0.991 0.992
```

### Variable DCs only (19% of DCs)
```
0.887 0.868 0.918 0.900 0.929 0.953 1.062 1.087 1.084 1.090 1.074 1.089 1.110 1.045 1.070 1.105 1.095 1.051 0.995 0.953 0.939 0.934 0.892 0.870
```

### Top-20 most utilised DCs
```
0.990 0.996 0.987 0.987 0.987 0.980 0.988 0.989 0.993 1.018 1.017 1.010 1.007 1.032 1.006 1.024 1.002 1.009 0.997 0.995 0.995 1.006 0.993 0.990
```

---

## UK Data Centre Capacity Landscape

From the Local Authority dataset:

| Metric | Value |
|---|---|
| **Total operational capacity** | 1,332 MVA |
| **Total pipeline capacity** | 5,582 MVA |
| **Growth factor** | 4.2× |

### Top districts by operational capacity

| Local Authority | Operational (MVA) | Pipeline (MVA) |
|---|---|---|
| Tower Hamlets (London) | 214.5 | 495.0 |
| Broxbourne | 150.0 | — |
| Dacorum | 121.1 | — |
| Welwyn Hatfield | 93.0 | 60.0 |
| Barking and Dagenham | 81.0 | — |
| Crawley | 73.0 | — |
| Woking | 60.8 | 55.0 |

### Top districts by pipeline capacity

| Local Authority | Pipeline (MVA) | Operational (MVA) |
|---|---|---|
| Havering | 900.0 | 28.0 |
| Central Bedfordshire | 650.0 | — |
| Newham | 530.0 | — |
| Tower Hamlets | 495.0 | 214.5 |
| Epping Forest | 315.0 | — |
| East Cambridgeshire | 320.0 | 5.0 |
| Brent | 270.0 | 17.5 |

The pipeline is dominated by a few very large projects (likely hyperscale),
with Havering alone expecting 900 MVA of new DC capacity.

---

## Autocorrelation (persistence of load)

How correlated is a DC's load with itself at various time lags:

| Lag | Flat DC (#67) | Mid DC (#29) | Variable DC (#58) |
|---|---|---|---|
| 30 min | 0.960 | 0.971 | 0.898 |
| 1 h | 0.920 | 0.943 | 0.744 |
| 6 h | 0.809 | 0.850 | 0.050 |
| 12 h | 0.734 | 0.798 | −0.034 |
| 24 h | 0.622 | 0.726 | 0.000 |
| 48 h | 0.510 | 0.663 | 0.066 |
| 1 week | 0.329 | 0.392 | 0.078 |

- **Flat DCs**: High persistence — today's load is a good predictor of
  tomorrow's. Load forecasting is easy.
- **Variable DCs**: Autocorrelation drops to ~0 by 6 hours — the daily pattern
  is clear but day-to-day levels are unpredictable.

---

## UKPN Data Centre Utilisation Dataset — Metadata & Methodology

Source: [Data Centre Utilisation](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-data-centre-utilisation/information/)

### What This Dataset Is

This is UKPN's **summary dataset** of maximum observed utilisations for each
operational data centre in their region. One row per DC; not a time series.

### UKPN's Own Description

> This dataset shows the maximum observed utilisations of operational data centres
> identified in UK Power Networks' region. The utilisations have been determined
> using actual demand data from connected sites within UK Power Networks licence
> areas, from 1 January 2023 onwards.
>
> Maximum utilisations are expressed proportionally, by comparing the maximum
> half-hourly observed import power seen across the site's meter point(s),
> against the meter's maximum import capacity. Units for both measures are
> apparent power, in kilovolt amperes (kVA).

### Methodology (UKPN's words)

> Over 100 operational data centre sites (and at least 10 per voltage level)
> were identified through internal desktop exercises and corroboration with
> external sources.
>
> After identifying these sites, their addresses and their MPAN(s) (Meter Point
> Administration Number(s)) were identified using internal systems.
>
> Half-hourly smart meter import data were retrieved using internal systems.
> This included both half-hourly meter data, and static data (such as the
> MPAN's maximum import capacity and voltage group).
>
> Half-hourly meter import data came in the form of active and reactive power,
> and the **apparent power was calculated using the power triangle**.
>
> In cases where there are numerous meter points for a given data centre site,
> the observed import powers across all relevant meter points are summed, and
> compared against the sum total of maximum import capacity for the meters.

### Formula

$$
\text{\% Max Observed Utilisation} = \frac{\max\left(\sum S_{\text{MPAN, observed demand}}\right)}{\sum S_{\text{MPAN, max import capacity}}}
$$

### Quality & Assurance

- Data sourced from **customer smart meters** via external providers
- Missing/bad data addressed through **omission** (not interpolation)
- Dataset reviewed **quarterly** by DSO Regional Development Team
- Review covers: new DC sites, demand changes, capacity changes
- Sufficient sites per voltage level to **assure anonymity**
- Licensed under **CC BY 4.0**

### Dataset Schema

| Field | Type | Description |
|---|---|---|
| `anonymised_name` | text | Anonymised DC name (e.g. "Data Centre #12") |
| `maximum_observed_utilisation` | double | Max observed utilisation as % |
| `cleansed_voltage_level` | text | EHV / HV / LV |
| `data_centre_type_derived` | text | Co-located / Enterprise |

### Related Datasets (UKPN's Dublin Core metadata)

UKPN explicitly links this dataset to:

1. **[Standard Profiles for Electricity Demand](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-standard-profiles-electricity-demand/)** — UKPN's official yearly load profiles (including data centres) used for import curtailment studies
2. **[Data Centre Demand Profiles](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-data-centre-demand-profiles/)** — The half-hourly per-DC profiles (our main dataset)
3. **[Large Demand List](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-large-demand-list/)** — Anonymised list of large (>5 MVA) demand projects

---

## UKPN Standard Profiles — The Official DC Load Profile

Source: [Standard Profiles UK Power Networks Uses for Electricity Demand](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-standard-profiles-electricity-demand/information/)

This is a distinct and important dataset: UKPN's **official representative load
profiles** used for planning studies. It includes profiles for data centres,
domestic, commercial, industrial, EV charging, and network rail.

### What It Is

> The dataset captures yearly load profiles for different demand types, used by
> UK Power Networks to run **import curtailment assessment studies**.
>
> Demand specific profiles include: commercial, industrial, domestic, EV
> charging stations, bus charging depots, network rail and **data centres**.
>
> The profiles have been developed using actual demand data from connected sites
> within UK Power Networks licence areas. The output is a yearly profile with
> half hourly granularity.
>
> The values are expressed as **load factors (percentages)** i.e., at each half
> hour the value can range from 0% to 100% of the maximum import capacity.

### How It Was Built

> A minimum of **ten connected demand sites** for each demand type have been
> used to create the representative profiles.
>
> A Python script was used to process the half-hourly MW data from each of the
> sites, which have been **normalized by the peak MW values** from the same site.
>
> The final profile has been created by selecting a **percentile ranging from
> 95 to 98%**.

This means the standard profile represents a **near-worst-case** (95th–98th
percentile) envelope, not an average — it's conservative for planning purposes.

### Data Centre Standard Profile — Key Stats (full year 2019)

| Metric | Value |
|---|---|
| Records | 17,520 (1 year, half-hourly) |
| Mean utilisation | **84.66%** |
| Std deviation | 4.72% |
| Min | 70.51% |
| Max | 98.66% |
| CV (std/mean) | **5.57%** |
| Diurnal range | **2.71%** |
| Seasonal range | **10.23%** |

#### Hourly Profile (% of max import capacity)

| Hour | Mean | Normalised |
|---|---|---|
| 00 | 83.77 | 0.989 |
| 01 | 83.75 | 0.989 |
| 02 | 83.68 | 0.989 |
| 03 | 83.67 | 0.988 |
| 04 | 83.78 | 0.990 |
| 05 | 83.96 | 0.992 |
| 06 | 84.16 | 0.994 |
| 07 | 84.47 | 0.998 |
| 08 | 84.81 | 1.002 |
| 09 | 85.07 | 1.005 |
| 10 | 85.60 | 1.011 |
| 11 | 85.83 | 1.014 |
| **12** | **85.97** | **1.016** (peak) |
| 13 | 85.93 | 1.015 |
| 14 | 85.92 | 1.015 |
| 15 | 85.81 | 1.014 |
| 16 | 85.45 | 1.009 |
| 17 | 85.09 | 1.005 |
| 18 | 84.72 | 1.001 |
| 19 | 84.41 | 0.997 |
| 20 | 84.15 | 0.994 |
| 21 | 84.04 | 0.993 |
| 22 | 83.88 | 0.991 |
| 23 | 83.83 | 0.990 |

**Peak h12, trough h03** — but the range is only **2.3 percentage points**.
Essentially flat within ±1.5% of mean.

#### Monthly Profile

| Month | Mean % |
|---|---|
| Jan | 86.60 |
| Feb | 87.18 |
| Mar | 85.67 |
| Apr | 85.78 |
| May | 82.38 |
| Jun | **88.67** (summer peak) |
| Jul | 86.05 |
| Aug | 84.52 |
| Sep | 84.52 |
| Oct | 82.58 |
| Nov | 82.24 |
| Dec | **80.01** (winter trough) |

The **8.7 pp seasonal swing** (June peak vs December trough) is the largest
source of variation — driven by cooling load.

### Comparison Across All UKPN Standard Demand Types

| Demand Type | Mean % | CV % | Range/Mean % | Character |
|---|---|---|---|---|
| **Data centre** | **84.66** | **5.57** | **33.25** | **Extremely flat, high baseload** |
| Commercial | 60.73 | 18.20 | 107.21 | Moderate variability |
| Industrial | 53.21 | 26.11 | 153.40 | Shift-pattern variability |
| EV charging | 34.84 | 54.13 | 279.34 | Highly peaky |
| Network rail | 34.50 | 33.93 | 222.52 | Variable, schedule-driven |
| Domestic | 27.54 | 43.89 | 310.30 | Very peaky (morning/evening) |

Data centres are **by far** the flattest and highest-utilisation demand type in
UKPN's portfolio. The CV of 5.57% is 3× lower than the next-flattest (commercial
at 18.2%).

### Why is the standard profile level so high (85%)?

The 84.7% mean utilisation in the standard profile is high both **relative to
UKPN's own per-DC data** and **relative to industry norms elsewhere**:

| Source | Utilisation level |
|---|---|
| UKPN per-DC average (this dataset) | **21.7%** |
| UKPN per-DC median | **21.9%** |
| Industry consensus (Uptime, JLL, CBRE) | **40–60%** (mature, well-loaded) |
| New / growing DCs | **20–30%** (capacity built ahead of demand) |
| Hyperscalers (Google, self-reported) | **~80–90%** (extreme optimisation, outlier) |
| **UKPN standard profile** | **84.7%** |

The standard profile is **3.9x higher** than the actual UKPN per-DC average.
This is because it was constructed from the **95th–98th percentile** across
10+ sites — it represents the near-worst-case demand envelope for conservative
grid planning, not typical behaviour. It sits at the level of a fully mature,
well-optimised DC at near-peak — comparable to hyperscaler self-reports.

### Shape comparison: standard profile vs per-DC averages

While the *level* differs greatly, the *normalised shape* is similar:

| Source | Diurnal range | Night (norm.) | Day peak (norm.) |
|---|---|---|---|
| UKPN standard profile | 2.7% | 0.988 | 1.016 |
| UKPN per-DC co-located avg | 6.0% | 0.977 | 1.035 |
| UKPN per-DC all-DC avg | 6.2% | 0.971 | 1.033 |

The standard profile shape is flatter (the percentile construction smooths out
variability), but both tell the same story: near-constant load with a gentle
midday bump. For normalised shape only, either source works.

### Implications for Modelling

1. **UKPN's standard profile confirms the near-flat assumption** — diurnal
   variation of ~2.7% makes a constant-load approximation defensible for
   first-order studies
2. **However**, individual DCs vary significantly (our per-DC analysis shows
   CV from 4% to 30%) — the standard profile is an average/conservative
   envelope, not what any single DC looks like
3. **Seasonal cooling effect matters**: the 8.7 pp summer-winter swing would
   affect annual energy calculations and may interact with renewable generation
   patterns (solar peaks align with DC cooling demand)
4. **The 95th–98th percentile construction** means this profile is designed for
   worst-case planning, not average behaviour — average utilisation across all
   DCs in our dataset is ~35%, not 85%
5. **If only one profile is needed**: use the per-DC co-located normalised
   profile (Section "Normalized Hourly Profiles") scaled to your assumed MW
   capacity — it captures more realistic variability than the over-smoothed
   standard profile

---

## Data Files

All downloaded data is stored in `data/`:

| File | Size | Contents |
|---|---|---|
| `ukpn_dc_profiles.csv` | 54 MB | 504K half-hourly records, 96 DCs |
| `ukpn_dc_utilisation.csv` | 5 KB | Max utilisation per DC |
| `ukpn_dc_by_la.csv` | 1 KB | Capacity by Local Authority (LA) district — 39 UK council areas with `operational_data_centre_capacity_mva` and `pipeline_data_centre_capacity_mva` columns. Geographic summary only (no time-series profiles). |
| `ukpn_standard_profiles.csv` | 2 MB | Full-year standard demand profiles (17,520 records), all demand types incl. DC |

**Note**: The profiles CSV contains ~10% of the full dataset (5.19M records)
due to API export limits. All 96 DCs are represented with ~5,400 readings each,
which is sufficient for deriving representative profiles.

---

*Data: UK Power Networks, CC BY 4.0. Analysis conducted March 2026.*
