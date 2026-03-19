#!/usr/bin/env python3
"""
06_pooled_trackA_generate_and_score.py

Generate 25 counterfactual covenant packages per deal for the FULL pooled sample
(original + expansion1 + expansion2 = 1,909 deals), then score realized covenants
against this synthetic distribution.

This replaces the original Track A pipeline (generate_covenants_25.py + 05_compute_scores.py)
which only ran on the original 456 deals.

Fixes the "-like" suffix issue: the generator uses "IG-like" etc. internally but the
output uses clean "IG", "BB", "B", "CCC" labels matching Track B.

Output:
  - synthetic_data/pooled_trackA_deal_scores.csv  (1,909 rows)
  - synthetic_data/pooled_trackA_packages_25.csv  (wide, 1 row per deal×package)
  - synthetic_data/pooled_trackA_covenants_long_25.csv (long, 1 row per covenant)
"""

import pandas as pd
import numpy as np
from collections import Counter
from pathlib import Path

np.random.seed(20260316)

# ── Paths ──────────────────────────────────────────────────────────────────
SYNTH_DIR = Path(__file__).resolve().parent.parent / "synthetic_data"

# ── Load pooled sample ─────────────────────────────────────────────────────
pooled = pd.read_csv(SYNTH_DIR / "pooled_trackB_deal_scores.csv")
print(f"Loaded pooled sample: {len(pooled)} deals")
print(f"Credit distribution:\n{pooled['credit_bucket'].value_counts().to_string()}")

# ── Load realized covenants (all three samples) ──────────────────────────
realized_dfs = []
for f in ["realized_covenants_wide.csv",
          "expansion_realized_covenants_wide.csv",
          "expansion2_realized_covenants_wide.csv"]:
    df = pd.read_csv(SYNTH_DIR / f)
    realized_dfs.append(df)
    print(f"  {f}: {len(df)} deals")

# Concatenate and deduplicate by PackageID
realized_wide = pd.concat(realized_dfs, ignore_index=True)
realized_wide = realized_wide.drop_duplicates(subset="PackageID", keep="first")
print(f"Pooled realized covenants: {len(realized_wide)} unique deals")

# ── Covenant Type Definitions (same as original generator) ────────────────
TYPES = [
    "Debt/EBITDA", "Interest Coverage", "Fixed Charge Coverage",
    "Leverage Ratio", "CapEx", "Debt/TNW", "Current Ratio",
    "DSCR", "Sr Debt/EBITDA", "EBITDA Floor"
]

BASE_RATES = {
    "Debt/EBITDA": 0.50, "Interest Coverage": 0.39,
    "Fixed Charge Coverage": 0.35, "Leverage Ratio": 0.20,
    "CapEx": 0.19, "Debt/TNW": 0.11, "Current Ratio": 0.09,
    "DSCR": 0.09, "Sr Debt/EBITDA": 0.09, "EBITDA Floor": 0.08
}

THRESHOLDS = {
    "Debt/EBITDA":        (2.5, 3.5, 6.0),
    "Interest Coverage":  (1.5, 2.5, 5.0),
    "Fixed Charge Coverage": (1.0, 1.25, 2.5),
    "Leverage Ratio":     (0.40, 0.60, 0.75),
    "CapEx":              (10, 30, 100),
    "Debt/TNW":           (0.5, 1.0, 2.5),
    "Current Ratio":      (1.0, 1.25, 2.0),
    "DSCR":               (1.0, 1.5, 2.5),
    "Sr Debt/EBITDA":     (1.5, 2.0, 3.0),
    "EBITDA Floor":       (10, 50, 200),
}

# Credit conditioning — keyed by CLEAN labels (no "-like" suffix)
CREDIT_ADJUSTMENTS = {
    "IG": {
        "avg_cov": 1.9,
        "Debt/EBITDA": 0.45, "Interest Coverage": 0.35,
        "covlite_prob": 0.08,
    },
    "BB": {
        "avg_cov": 2.4,
        "Debt/EBITDA": 0.60, "Interest Coverage": 0.42,
        "covlite_prob": 0.03,
    },
    "B": {
        "avg_cov": 2.6,
        "Debt/EBITDA": 0.60, "Interest Coverage": 0.40,
        "CapEx": 0.30, "EBITDA Floor": 0.15,
        "covlite_prob": 0.01,
    },
    "CCC": {
        "avg_cov": 2.4,
        "Debt/EBITDA": 0.55, "Interest Coverage": 0.25,
        "Fixed Charge Coverage": 0.50,
        "covlite_prob": 0.01,
    },
}

INDUSTRY_ADJUSTMENTS = {
    "Energy": {"Current Ratio": 0.49, "CapEx": 0.05, "Debt/EBITDA": 0.40},
    "Real Estate": {"DSCR": 0.29, "Leverage Ratio": 0.40, "Debt/EBITDA": 0.32},
    "Financial": {"Debt/TNW": 0.43, "Debt/EBITDA": 0.26},
    "Retail": {"Fixed Charge Coverage": 0.53},
    "Healthcare": {"Debt/EBITDA": 0.73, "Fixed Charge Coverage": 0.40, "DSCR": 0.15},
    "Technology": {"Sr Debt/EBITDA": 0.20, "Debt/TNW": 0.17},
}

ERA_ADJUSTMENTS = {
    "Pre-2005":  {"avg_cov": 2.1, "covlite_prob": 0.01},
    "2005-2012": {"avg_cov": 1.7, "covlite_prob": 0.08},
    "Post-2012": {"avg_cov": 2.5, "covlite_prob": 0.04},
}

N_PACKAGES = 25
LABELS = [chr(ord("A") + i) for i in range(N_PACKAGES)]


# ── Generator functions ───────────────────────────────────────────────────
def get_adjusted_rates(deal):
    rates = dict(BASE_RATES)
    credit = deal.get("credit_bucket", "")
    industry = deal.get("industry", "")
    if credit in CREDIT_ADJUSTMENTS:
        for k, v in CREDIT_ADJUSTMENTS[credit].items():
            if k in rates:
                rates[k] = v
    if industry in INDUSTRY_ADJUSTMENTS:
        for k, v in INDUSTRY_ADJUSTMENTS[industry].items():
            if k in rates:
                rates[k] = v
    return rates


def get_target_cov_count(deal):
    credit = deal.get("credit_bucket", "")
    era = deal.get("era", "")
    avg = 2.17
    if credit in CREDIT_ADJUSTMENTS:
        avg = CREDIT_ADJUSTMENTS[credit].get("avg_cov", avg)
    if era in ERA_ADJUSTMENTS:
        era_avg = ERA_ADJUSTMENTS[era]["avg_cov"]
        avg = 0.5 * avg + 0.5 * era_avg
    return avg


def get_covlite_prob(deal):
    credit = deal.get("credit_bucket", "")
    era = deal.get("era", "")
    p_credit = CREDIT_ADJUSTMENTS.get(credit, {}).get("covlite_prob", 0.04)
    p_era = ERA_ADJUSTMENTS.get(era, {}).get("covlite_prob", 0.04)
    return 0.5 * p_credit + 0.5 * p_era


def draw_covenant_count(avg, covlite_prob):
    if np.random.random() < covlite_prob:
        return 0
    effective_avg = avg / (1 - covlite_prob)
    shift = effective_avg - 2.17
    w1 = max(0.02, 0.17 - 0.10 * shift)
    w3 = max(0.05, 0.35 + 0.12 * shift)
    w2 = max(0.10, 1.0 - w1 - w3)
    total = w1 + w2 + w3
    w1, w2, w3 = w1/total, w2/total, w3/total
    return np.random.choice([1, 2, 3], p=[w1, w2, w3])


def draw_threshold(cov_type, deal):
    lo, mode, hi = THRESHOLDS[cov_type]
    credit = deal.get("credit_bucket", "")
    if cov_type in ("Interest Coverage", "Fixed Charge Coverage", "DSCR"):
        if credit in ("B", "CCC"):
            mode = mode * 1.3
            hi = hi * 1.1
    if cov_type == "CapEx":
        deal_amt = deal.get("DealAmount", 200e6)
        if pd.notna(deal_amt) and deal_amt > 500e6:
            lo, mode, hi = 30, 60, 150
        elif pd.notna(deal_amt) and deal_amt < 100e6:
            lo, mode, hi = 5, 15, 40
    if cov_type == "EBITDA Floor":
        ebitda = deal.get("ebitda", 100)
        if pd.notna(ebitda) and ebitda > 0:
            lo = max(5, ebitda * 0.4)
            mode = ebitda * 0.6
            hi = ebitda * 0.85
        else:
            lo, mode, hi = 10, 50, 200
    lo, mode, hi = min(lo, mode), mode, max(mode, hi)
    if lo == hi:
        val = mode
    else:
        val = np.random.triangular(lo, mode, hi)
    if cov_type in ("Debt/EBITDA", "Interest Coverage", "Sr Debt/EBITDA",
                     "Fixed Charge Coverage", "Current Ratio", "Debt/TNW", "DSCR"):
        return round(val * 4) / 4
    elif cov_type == "Leverage Ratio":
        return round(val * 20) / 20
    elif cov_type in ("CapEx", "EBITDA Floor"):
        return round(val / 5) * 5
    return round(val, 2)


def generate_package(deal, pkg_label, target_count=None):
    rates = get_adjusted_rates(deal)
    avg = get_target_cov_count(deal)
    covlite_p = get_covlite_prob(deal)
    n_cov = target_count if target_count is not None else draw_covenant_count(avg, covlite_p)
    if n_cov == 0:
        return {"PackageID": deal["PackageID"], "package_label": pkg_label,
                "n_covenants": 0, "is_covlite": 1, "covenants": []}
    drawn = [t for t in TYPES if np.random.random() < rates.get(t, BASE_RATES[t])]
    if len(drawn) > n_cov:
        drawn = list(np.random.choice(drawn, size=n_cov, replace=False))
    elif len(drawn) < n_cov:
        remaining = [t for t in TYPES if t not in drawn]
        weights = np.array([rates.get(t, BASE_RATES[t]) for t in remaining])
        if weights.sum() > 0:
            weights = weights / weights.sum()
            need = min(n_cov - len(drawn), len(remaining))
            extra = np.random.choice(remaining, size=need, replace=False, p=weights)
            drawn.extend(extra)
    covenants = [{"type": t, "threshold": draw_threshold(t, deal)} for t in drawn]
    return {"PackageID": deal["PackageID"], "package_label": pkg_label,
            "n_covenants": len(covenants), "is_covlite": 0, "covenants": covenants}


# ══════════════════════════════════════════════════════════════════════════
# PHASE 1: GENERATION
# ══════════════════════════════════════════════════════════════════════════
print("\n=== PHASE 1: Generating 25 packages per deal ===")

all_packages = []
all_covenants = []

for idx, row in pooled.iterrows():
    deal = row.to_dict()
    pkgs = [generate_package(deal, label) for label in LABELS]

    # Ensure count variation
    counts = [p["n_covenants"] for p in pkgs]
    if len(set(counts)) == 1 and counts[0] > 0:
        lo_count = max(0, counts[0] - 1)
        hi_count = min(3, counts[0] + 1)
        pkgs[0] = generate_package(deal, LABELS[0], target_count=lo_count)
        pkgs[-1] = generate_package(deal, LABELS[-1], target_count=hi_count)

    for pkg in pkgs:
        pkg_row = {
            "PackageID": deal["PackageID"],
            "credit_bucket": deal.get("credit_bucket", ""),
            "industry": deal.get("industry", ""),
            "era": deal.get("era", ""),
            "package_label": pkg["package_label"],
            "n_covenants": pkg["n_covenants"],
            "is_covlite": pkg["is_covlite"],
        }
        for i, cov in enumerate(pkg["covenants"]):
            pkg_row[f"cov{i+1}_type"] = cov["type"]
            pkg_row[f"cov{i+1}_threshold"] = cov["threshold"]
        all_packages.append(pkg_row)

        for cov in pkg["covenants"]:
            all_covenants.append({
                "PackageID": deal["PackageID"],
                "package_label": pkg["package_label"],
                "cov_type": cov["type"],
                "threshold": cov["threshold"],
            })

    if (idx + 1) % 500 == 0:
        print(f"  ... {idx + 1}/{len(pooled)} deals")

pkg_df = pd.DataFrame(all_packages)
cov_df = pd.DataFrame(all_covenants)
print(f"Generated: {len(pkg_df)} packages, {len(cov_df)} covenants")

# Save generation output
pkg_df.to_csv(SYNTH_DIR / "pooled_trackA_packages_25.csv", index=False)
cov_df.to_csv(SYNTH_DIR / "pooled_trackA_covenants_long_25.csv", index=False)

# ══════════════════════════════════════════════════════════════════════════
# PHASE 2: SCORING
# ══════════════════════════════════════════════════════════════════════════
print("\n=== PHASE 2: Scoring realized covenants against synthetic distribution ===")

MAX_TYPES = {"Debt/EBITDA", "Leverage Ratio", "Debt/TNW", "Sr Debt/EBITDA"}
MIN_TYPES = {"Interest Coverage", "Fixed Charge Coverage", "Current Ratio", "DSCR"}
DOLLAR_TYPES = {"CapEx", "EBITDA Floor"}
ALL_STANDARD_TYPES = MAX_TYPES | MIN_TYPES | DOLLAR_TYPES


def compute_tightness(cov_types, thresholds, n_covenants, type_ranges, max_n_cov):
    if max_n_cov == 0:
        return 0.0
    count_score = n_covenants / max_n_cov
    thresh_scores = []
    for ct, th in zip(cov_types, thresholds):
        if pd.isna(th) or ct not in type_ranges:
            continue
        lo, hi = type_ranges[ct]
        if hi == lo:
            thresh_scores.append(0.5)
            continue
        if ct in MAX_TYPES or ct == "CapEx":
            raw = (hi - th) / (hi - lo)
        elif ct in MIN_TYPES or ct == "EBITDA Floor":
            raw = (th - lo) / (hi - lo)
        else:
            continue
        thresh_scores.append(np.clip(raw, 0, 1))
    threshold_score = np.mean(thresh_scores) if thresh_scores else 0.5
    return 0.4 * count_score + 0.6 * threshold_score


# Build threshold ranges from synthetic distribution
type_ranges = {}
for ct in ALL_STANDARD_TYPES:
    vals = cov_df.loc[cov_df["cov_type"] == ct, "threshold"].dropna()
    if len(vals) > 0:
        type_ranges[ct] = (vals.quantile(0.01), vals.quantile(0.99))

max_n_cov_synth = pkg_df["n_covenants"].quantile(0.99)
print(f"Threshold ranges computed. Max synthetic n_cov (p99): {max_n_cov_synth}")

# Score each deal
results = []
n_missing = 0

for _, deal_real in realized_wide.iterrows():
    pid = deal_real["PackageID"]

    # Check if this deal is in our pooled sample
    if pid not in pooled["PackageID"].values:
        continue

    realized_n = deal_real["realized_n_covenants"]
    realized_covlite = deal_real.get("realized_is_covlite", 0)

    # Get realized types and thresholds
    realized_types = []
    realized_thresholds = []
    for j in range(1, 8):
        ct_col = f"cov_type{j}"
        th_col = f"threshold{j}"
        if ct_col in deal_real.index and pd.notna(deal_real.get(ct_col)) and deal_real.get(ct_col) != "":
            realized_types.append(deal_real[ct_col])
            realized_thresholds.append(deal_real.get(th_col, np.nan))

    realized_standard_types = set(ct for ct in realized_types if ct in ALL_STANDARD_TYPES)

    # Get this deal's synthetic packages
    deal_synth = pkg_df[pkg_df["PackageID"] == pid]
    deal_synth_long = cov_df[cov_df["PackageID"] == pid]

    if len(deal_synth) == 0:
        n_missing += 1
        continue

    # Variable 1: Tightness percentile
    realized_tightness = compute_tightness(
        realized_types, realized_thresholds, realized_n,
        type_ranges, max_n_cov_synth)

    synth_tightness_scores = []
    for _, sp in deal_synth.iterrows():
        sp_types = []
        sp_thresholds = []
        for j in range(1, 4):
            ct_col = f"cov{j}_type"
            th_col = f"cov{j}_threshold"
            if ct_col in sp.index and pd.notna(sp.get(ct_col)) and sp.get(ct_col) != "":
                sp_types.append(sp[ct_col])
                sp_thresholds.append(sp.get(th_col, np.nan))
        score = compute_tightness(sp_types, sp_thresholds, sp["n_covenants"],
                                  type_ranges, max_n_cov_synth)
        synth_tightness_scores.append(score)

    synth_tightness_scores = np.array(synth_tightness_scores)
    tightness_pctile = np.mean(synth_tightness_scores <= realized_tightness)

    # Variable 2: Complexity gap
    synth_n_covs = deal_synth["n_covenants"].values
    median_synth_n = np.median(synth_n_covs)
    complexity_gap = realized_n - median_synth_n

    # Variable 3: Standardization (Jaccard)
    synth_type_sets = []
    for lbl in deal_synth["package_label"].unique():
        pkg_covs = deal_synth_long[deal_synth_long["package_label"] == lbl]
        type_set = frozenset(ct for ct in pkg_covs["cov_type"].dropna()
                             if ct in ALL_STANDARD_TYPES)
        synth_type_sets.append(type_set)

    type_set_counts = Counter(synth_type_sets)
    modal_type_set = type_set_counts.most_common(1)[0][0] if type_set_counts else frozenset()

    if len(realized_standard_types) == 0 and len(modal_type_set) == 0:
        jaccard_modal = np.nan
    else:
        union = realized_standard_types | modal_type_set
        intersection = realized_standard_types & modal_type_set
        jaccard_modal = len(intersection) / len(union) if len(union) > 0 else 0.0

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

    results.append({
        "PackageID": pid,
        "realized_n_covenants": realized_n,
        "realized_is_covlite": realized_covlite,
        "realized_tightness_score": round(realized_tightness, 4),
        "tightness_pctile": round(tightness_pctile, 4),
        "complexity_gap": round(complexity_gap, 2),
        "standardization_jaccard_modal": round(jaccard_modal, 4) if not np.isnan(jaccard_modal) else np.nan,
        "standardization_jaccard_avg": round(jaccard_avg, 4) if not np.isnan(jaccard_avg) else np.nan,
        "synth_median_n_cov": round(median_synth_n, 1),
        "modal_type_set": "|".join(sorted(modal_type_set)) if modal_type_set else "",
        "realized_type_set": "|".join(sorted(realized_standard_types)) if realized_standard_types else "",
    })

scores_df = pd.DataFrame(results)
print(f"Scored {len(scores_df)} deals (missing synthetic: {n_missing})")

# Merge with deal characteristics from pooled sample
pooled_chars = pooled[["PackageID", "gvkey", "Company", "industry", "year", "era",
                        "credit_bucket", "AllInDrawn", "DealAmount", "sample"]].copy()
pooled_chars["PackageID"] = pooled_chars["PackageID"].astype(int)
scores_df["PackageID"] = scores_df["PackageID"].astype(int)

deal_scores = scores_df.merge(pooled_chars, on="PackageID", how="left")

# Save
outpath = SYNTH_DIR / "pooled_trackA_deal_scores.csv"
deal_scores.to_csv(outpath, index=False)
print(f"\nSaved: {outpath} ({len(deal_scores)} rows, {len(deal_scores.columns)} columns)")

# ── Summary ──────────────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("TRACK A SUMMARY (Pooled)")
print("=" * 60)
print(f"\nTightness percentile:")
print(deal_scores["tightness_pctile"].describe().to_string())

print(f"\nBy credit bucket:")
for bucket in ["IG", "BB", "B", "CCC"]:
    sub = deal_scores[deal_scores["credit_bucket"] == bucket]
    if len(sub) > 0:
        print(f"  {bucket}: N={len(sub)}, mean_tight={sub['tightness_pctile'].mean():.3f}, "
              f"median_tight={sub['tightness_pctile'].median():.3f}")

valid = deal_scores.dropna(subset=["tightness_pctile", "AllInDrawn"])
valid = valid[valid["AllInDrawn"] > 0]
if len(valid) > 10:
    corr = valid["tightness_pctile"].corr(valid["AllInDrawn"])
    print(f"\nCorr(tightness, AllInDrawn): {corr:.4f} (N={len(valid)})")

print("\nDone.")
