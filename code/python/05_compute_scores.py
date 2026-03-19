"""
05_compute_scores.py

Score realized DealScan covenant packages against the 25-package synthetic
distribution. Compute three state variables:
  1. tightness_pctile — composite tightness percentile
  2. complexity_gap / complexity_pctile — covenant count deviation
  3. standardization_jaccard_modal / _avg — type-set similarity

Inputs:
  - realized_covenants_wide.csv
  - realized_covenants_long.csv
  - generated_packages_25.csv
  - generated_covenants_long_25.csv
  - sample_500_deals.csv

Output:
  - deal_scores.csv
"""

import pandas as pd
import numpy as np
from collections import Counter
from pathlib import Path

# ── Paths ──────────────────────────────────────────────────────────────────
SYNTH_DIR = Path(__file__).resolve().parent.parent / "synthetic_data"

realized_wide = pd.read_csv(SYNTH_DIR / "realized_covenants_wide.csv")
realized_long = pd.read_csv(SYNTH_DIR / "realized_covenants_long.csv")
synth_packages = pd.read_csv(SYNTH_DIR / "generated_packages_25.csv")
synth_long = pd.read_csv(SYNTH_DIR / "generated_covenants_long_25.csv")
sample = pd.read_csv(SYNTH_DIR / "sample_500_deals.csv")

print(f"Realized wide: {len(realized_wide)} deals")
print(f"Realized long: {len(realized_long)} covenants")
print(f"Synthetic packages: {len(synth_packages)} rows ({len(synth_packages)//25} deals × 25)")
print(f"Synthetic long: {len(synth_long)} covenants")
print(f"Sample: {len(sample)} deals")

# ── Canonical covenant types (from generator) ──────────────────────────────
# Types where HIGHER threshold = TIGHTER (max-type covenants, inverted)
MAX_TYPES = {"Debt/EBITDA", "Leverage Ratio", "Debt/TNW", "Sr Debt/EBITDA"}
# Types where HIGHER threshold = LOOSER (min-type covenants, direct)
MIN_TYPES = {"Interest Coverage", "Fixed Charge Coverage", "Current Ratio", "DSCR"}
# Dollar-amount types (CapEx cap = tighter if lower; EBITDA floor = tighter if higher)
# CapEx: lower = tighter → treat like MAX_TYPE (invert)
# EBITDA Floor: higher = tighter → treat like MIN_TYPE (direct)
DOLLAR_TYPES = {"CapEx", "EBITDA Floor"}

ALL_STANDARD_TYPES = MAX_TYPES | MIN_TYPES | DOLLAR_TYPES


# ── Helper: compute composite tightness score for a covenant package ───────
def compute_tightness(cov_types, thresholds, n_covenants,
                      type_ranges, max_n_cov):
    """
    Composite tightness = weighted average of:
      - Count component (40%): n_covenants / max_n_cov
      - Threshold component (60%): average within-type tightness percentile

    For max-type covenants (Debt/EBITDA, Leverage): lower threshold = tighter
    For min-type covenants (Interest Cov, FCC): higher threshold = tighter
    For CapEx: lower = tighter (like max-type)
    For EBITDA Floor: higher = tighter (like min-type)
    """
    if max_n_cov == 0:
        return 0.0

    # Count component
    count_score = n_covenants / max_n_cov

    # Threshold component
    thresh_scores = []
    for ct, th in zip(cov_types, thresholds):
        if pd.isna(th) or ct not in type_ranges:
            continue
        lo, hi = type_ranges[ct]
        if hi == lo:
            thresh_scores.append(0.5)
            continue

        if ct in MAX_TYPES or ct == "CapEx":
            # Lower threshold = tighter → invert
            raw = (hi - th) / (hi - lo)
        elif ct in MIN_TYPES or ct == "EBITDA Floor":
            # Higher threshold = tighter → direct
            raw = (th - lo) / (hi - lo)
        else:
            continue  # skip Other types

        thresh_scores.append(np.clip(raw, 0, 1))

    if thresh_scores:
        threshold_score = np.mean(thresh_scores)
    else:
        threshold_score = 0.5  # neutral if no threshold info

    return 0.4 * count_score + 0.6 * threshold_score


# ── Step 1: Build type-level threshold ranges from synthetic distribution ──
# For each covenant type, get the range of thresholds across all synthetic packages
type_ranges = {}
for ct in ALL_STANDARD_TYPES:
    vals = synth_long.loc[synth_long["cov_type"] == ct, "threshold"].dropna()
    if len(vals) > 0:
        type_ranges[ct] = (vals.quantile(0.01), vals.quantile(0.99))

print("\nThreshold ranges (1st-99th percentile):")
for ct, (lo, hi) in sorted(type_ranges.items()):
    print(f"  {ct:25s}: [{lo:.2f}, {hi:.2f}]")

# Max covenant count across synthetic distribution (for count normalization)
max_n_cov_synth = synth_packages["n_covenants"].quantile(0.99)
print(f"\n99th pctile synthetic n_covenants: {max_n_cov_synth}")

# ── Step 2: Score each deal ───────────────────────────────────────────────
results = []

for _, deal in realized_wide.iterrows():
    pid = deal["PackageID"]
    realized_n = deal["realized_n_covenants"]
    realized_covlite = deal["realized_is_covlite"]

    # Get realized covenant types and thresholds
    realized_types = []
    realized_thresholds = []
    for j in range(1, 8):
        ct_col = f"cov_type{j}"
        th_col = f"threshold{j}"
        if ct_col in deal.index and pd.notna(deal[ct_col]) and deal[ct_col] != "":
            realized_types.append(deal[ct_col])
            realized_thresholds.append(deal[th_col])

    # Get standard types only (for Jaccard)
    realized_standard_types = set(
        ct for ct in realized_types if ct in ALL_STANDARD_TYPES
    )

    # Get this deal's synthetic packages
    deal_synth = synth_packages[synth_packages["PackageID"] == pid]
    deal_synth_long = synth_long[synth_long["PackageID"] == pid]

    if len(deal_synth) == 0:
        print(f"  WARNING: No synthetic packages for PackageID {pid}")
        continue

    # ── Variable 1: Tightness Percentile ──
    # Compute realized tightness
    realized_tightness = compute_tightness(
        realized_types, realized_thresholds, realized_n,
        type_ranges, max_n_cov_synth
    )

    # Compute tightness for each synthetic package
    synth_tightness_scores = []
    for _, sp in deal_synth.iterrows():
        sp_types = []
        sp_thresholds = []
        for j in range(1, 4):  # synthetic has up to 3 covenants
            ct_col = f"cov{j}_type"
            th_col = f"cov{j}_threshold"
            if ct_col in sp.index and pd.notna(sp[ct_col]) and sp[ct_col] != "":
                sp_types.append(sp[ct_col])
                sp_thresholds.append(sp[th_col])
        score = compute_tightness(
            sp_types, sp_thresholds, sp["n_covenants"],
            type_ranges, max_n_cov_synth
        )
        synth_tightness_scores.append(score)

    synth_tightness_scores = np.array(synth_tightness_scores)
    # Percentile rank: fraction of synthetic scores <= realized
    tightness_pctile = np.mean(synth_tightness_scores <= realized_tightness)

    # ── Variable 2: Complexity Gap ──
    synth_n_covs = deal_synth["n_covenants"].values
    median_synth_n = np.median(synth_n_covs)
    complexity_gap = realized_n - median_synth_n
    complexity_pctile = np.mean(synth_n_covs <= realized_n)

    # ── Variable 3: Standardization Index (Jaccard) ──
    # Find modal type set across 25 synthetic packages
    synth_type_sets = []
    for lbl in deal_synth["package_label"].unique():
        pkg_covs = deal_synth_long[
            (deal_synth_long["PackageID"] == pid) &
            (deal_synth_long["package_label"] == lbl)
        ]
        type_set = frozenset(
            ct for ct in pkg_covs["cov_type"].dropna()
            if ct in ALL_STANDARD_TYPES
        )
        synth_type_sets.append(type_set)

    # Modal type set
    type_set_counts = Counter(synth_type_sets)
    modal_type_set = type_set_counts.most_common(1)[0][0] if type_set_counts else frozenset()

    # Jaccard vs modal
    if len(realized_standard_types) == 0 and len(modal_type_set) == 0:
        jaccard_modal = np.nan  # both empty (cov-lite)
    else:
        union = realized_standard_types | modal_type_set
        intersection = realized_standard_types & modal_type_set
        jaccard_modal = len(intersection) / len(union) if len(union) > 0 else 0.0

    # Average Jaccard vs all 25 packages
    jaccard_scores = []
    for ts in synth_type_sets:
        if len(realized_standard_types) == 0 and len(ts) == 0:
            jaccard_scores.append(np.nan)
        else:
            union = realized_standard_types | ts
            intersection = realized_standard_types & ts
            j = len(intersection) / len(union) if len(union) > 0 else 0.0
            jaccard_scores.append(j)

    jaccard_avg = np.nanmean(jaccard_scores) if jaccard_scores else np.nan

    # Count of minor/other types in realized
    n_minor = sum(1 for ct in realized_types if ct not in ALL_STANDARD_TYPES)

    results.append({
        "PackageID": pid,
        "realized_n_covenants": realized_n,
        "realized_is_covlite": realized_covlite,
        "realized_tightness_score": round(realized_tightness, 4),
        "tightness_pctile": round(tightness_pctile, 4),
        "complexity_gap": round(complexity_gap, 2),
        "complexity_pctile": round(complexity_pctile, 4),
        "standardization_jaccard_modal": round(jaccard_modal, 4) if not np.isnan(jaccard_modal) else np.nan,
        "standardization_jaccard_avg": round(jaccard_avg, 4) if not np.isnan(jaccard_avg) else np.nan,
        "synth_median_n_cov": round(median_synth_n, 1),
        "synth_median_tightness": round(np.median(synth_tightness_scores), 4),
        "n_minor_types": n_minor,
        "modal_type_set": "|".join(sorted(modal_type_set)) if modal_type_set else "",
        "realized_type_set": "|".join(sorted(realized_standard_types)) if realized_standard_types else "",
    })

scores_df = pd.DataFrame(results)
print(f"\nScored {len(scores_df)} deals")

# ── Step 3: Merge with sample characteristics ─────────────────────────────
# Ensure PackageID types match
sample["PackageID"] = sample["PackageID"].astype(int)
scores_df["PackageID"] = scores_df["PackageID"].astype(int)

deal_scores = scores_df.merge(
    sample[["PackageID", "gvkey", "Company", "industry", "year", "era",
            "credit_bucket", "AllInDrawn", "DealAmount"]],
    on="PackageID",
    how="left"
)

# ── Step 4: Export ─────────────────────────────────────────────────────────
outpath = SYNTH_DIR / "deal_scores.csv"
deal_scores.to_csv(outpath, index=False)
print(f"\nExported: {outpath}")
print(f"  Rows: {len(deal_scores)}")
print(f"  Columns: {list(deal_scores.columns)}")

# ── Step 5: Summary statistics ─────────────────────────────────────────────
print("\n" + "=" * 60)
print("SUMMARY STATISTICS")
print("=" * 60)

# Tightness
print("\n── Tightness Percentile ──")
print(deal_scores["tightness_pctile"].describe().to_string())
print(f"\nQuintile distribution:")
for q in [0.2, 0.4, 0.6, 0.8, 1.0]:
    n = (deal_scores["tightness_pctile"] <= q).sum()
    print(f"  ≤ {q:.1f}: {n} ({n/len(deal_scores)*100:.1f}%)")

# Complexity
print("\n── Complexity Gap ──")
print(deal_scores["complexity_gap"].describe().to_string())
print(f"\nPositive (more than typical): {(deal_scores['complexity_gap'] > 0).sum()}")
print(f"Zero: {(deal_scores['complexity_gap'] == 0).sum()}")
print(f"Negative (fewer than typical): {(deal_scores['complexity_gap'] < 0).sum()}")

# Standardization
print("\n── Standardization (Jaccard, modal) ──")
valid_j = deal_scores["standardization_jaccard_modal"].dropna()
print(f"Non-missing: {len(valid_j)} / {len(deal_scores)}")
print(valid_j.describe().to_string())

# By credit bucket
print("\n── Scores by Credit Bucket ──")
for bucket in sorted(deal_scores["credit_bucket"].dropna().unique()):
    sub = deal_scores[deal_scores["credit_bucket"] == bucket]
    print(f"\n  {bucket} (n={len(sub)}):")
    print(f"    Tightness pctile: mean={sub['tightness_pctile'].mean():.3f}, "
          f"median={sub['tightness_pctile'].median():.3f}")
    print(f"    Complexity gap:   mean={sub['complexity_gap'].mean():.2f}, "
          f"median={sub['complexity_gap'].median():.1f}")
    jm = sub["standardization_jaccard_modal"].dropna()
    print(f"    Jaccard (modal):  mean={jm.mean():.3f}, "
          f"median={jm.median():.3f}" if len(jm) > 0 else "    Jaccard: N/A")

# By era
print("\n── Scores by Era ──")
for era in sorted(deal_scores["era"].dropna().unique()):
    sub = deal_scores[deal_scores["era"] == era]
    print(f"\n  {era} (n={len(sub)}):")
    print(f"    Tightness pctile: mean={sub['tightness_pctile'].mean():.3f}")
    print(f"    Complexity gap:   mean={sub['complexity_gap'].mean():.2f}")

# Correlation: tightness vs spread
valid_spread = deal_scores.dropna(subset=["tightness_pctile", "AllInDrawn"])
valid_spread = valid_spread[valid_spread["AllInDrawn"] > 0]
if len(valid_spread) > 10:
    corr = valid_spread["tightness_pctile"].corr(valid_spread["AllInDrawn"])
    print(f"\n── Tightness vs Spread ──")
    print(f"  Correlation(tightness_pctile, AllInDrawn): {corr:.4f}")
    print(f"  N: {len(valid_spread)}")

# Deals with minor types
n_minor_deals = (deal_scores["n_minor_types"] > 0).sum()
print(f"\n── Minor/Other Types ──")
print(f"  Deals with ≥1 non-standard type: {n_minor_deals} ({n_minor_deals/len(deal_scores)*100:.1f}%)")

# Cov-lite summary
n_covlite = deal_scores["realized_is_covlite"].sum()
print(f"\n── Cov-Lite ──")
print(f"  Cov-lite deals: {n_covlite} ({n_covlite/len(deal_scores)*100:.1f}%)")
covlite = deal_scores[deal_scores["realized_is_covlite"] == 1]
if len(covlite) > 0:
    print(f"  Their tightness pctile: mean={covlite['tightness_pctile'].mean():.3f}, "
          f"median={covlite['tightness_pctile'].median():.3f}")

print("\nDone.")
