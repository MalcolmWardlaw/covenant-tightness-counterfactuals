"""
13b_parse_and_validate_expansion.py
Parse expansion Track B output, compute scores, then pool with original sample.

Outputs:
  - expansion_trackB_covenants_long.csv
  - expansion_trackB_packages_wide.csv
  - expansion_trackB_deal_scores.csv
  - pooled_trackB_deal_scores.csv  (original 456 + expansion 453)
  - EXPANSION_TYPE_HARMONIZATION_REPORT.md
"""

import json
import glob
import re
import pandas as pd
import numpy as np
from pathlib import Path
from collections import Counter

PROJ_DIR = Path(__file__).resolve().parent.parent
SYNTH_DIR = PROJ_DIR / "synthetic_data"
RAW_DIR = SYNTH_DIR / "expansion_text_generated_raw"

# Import all type harmonization logic from 13
# (Duplicated here for standalone execution)

STANDARD_TYPES = [
    "Debt/EBITDA", "Interest Coverage", "Fixed Charge Coverage",
    "Leverage Ratio", "CapEx", "Debt/TNW", "Current Ratio",
    "DSCR", "Sr Debt/EBITDA", "EBITDA Floor", "Other"
]

MAX_TYPES = {"Debt/EBITDA", "Leverage Ratio", "Debt/TNW", "Sr Debt/EBITDA"}
MIN_TYPES = {"Interest Coverage", "Fixed Charge Coverage", "Current Ratio", "DSCR"}
DOLLAR_TYPES_LOWER = {"CapEx"}
DOLLAR_TYPES_HIGHER = {"EBITDA Floor"}

TYPE_RULES = [
    ("Sr Debt/EBITDA", [
        r"senior\s*(secured\s*)?debt[/ ]ebitda",
        r"senior\s*(secured\s*)?leverage",
        r"senior\s*debt[/ ]ebitda",
        r"senior\s*debt\s*to\s*ebitda",
        r"first\s*lien.*leverage",
        r"first\s*lien.*debt[/ ]ebitda",
        r"max\s*senior\s*debt[/ ]",
        r"net\s*first\s*lien",
        r"senior\s*secured\s*leverage",
    ]),
    ("Debt/EBITDA", [
        r"(?:total\s*)?debt[/ ]ebitda",
        r"(?:total\s*)?debt\s*to\s*ebitda",
        r"(?:total\s*)?leverage\s*ratio",
        r"(?:total\s*)?(?:net\s*)?leverage$",
        r"max\s*(?:total\s*)?leverage",
        r"consolidated\s*leverage",
        r"(?:total\s*)?debt[/ ]ebitdax",
        r"(?:total\s*)?debt\s*to\s*ebitdax",
        r"net\s*leverage\s*ratio",
        r"net\s*leverage$",
        r"total\s*net\s*leverage",
        r"adjusted\s*(?:total\s*)?debt[/ ]",
        r"funded\s*debt[/ ]",
        r"consolidated\s*(?:adjusted\s*)?funded\s*debt",
        r"lease-adjusted\s*debt[/ ]ebitdar",
        r"adjusted\s*debt[/ ]ebitdar",
        r"net\s*debt\s*to\s*ebitdar",
    ]),
    ("Interest Coverage", [
        r"interest\s*coverage",
        r"ebitda[/ ]\s*interest",
        r"ebitda\s*to\s*interest",
        r"ebitdax[/ ]\s*interest",
        r"ebitdax\s*to\s*interest",
        r"ebitdax[/ ]\s*cash\s*interest",
        r"ebit\s*interest\s*coverage",
        r"ebitda[/ ]cash\s*interest",
        r"interest\s*coverage\s*ratio",
    ]),
    ("Fixed Charge Coverage", [
        r"fixed\s*charge",
        r"ebitda[/ ]\s*fixed\s*charge",
        r"ebitda\s*to\s*fixed\s*charge",
        r"ebitdax\s*to\s*total\s*interest",
        r"ebitdar\s*coverage",
    ]),
    ("DSCR", [
        r"debt\s*service\s*coverage",
        r"ebitda[/ ]\s*debt\s*service",
        r"ebitda\s*to\s*debt\s*service",
        r"cash\s*flow\s*coverage",
        r"adjusted\s*cash\s*flow[/ ]debt\s*service",
        r"ebitda\s*coverage\s*ratio",
        r"ebitda\s*coverage$",
        r"coverage\s*ratio$",
        r"contracted\s*cash\s*flow",
        r"unencumbered\s*(?:noi\s*)?coverage",
        r"unencumbered\s*cash\s*flow",
        r"aircraft\s*lease\s*coverage",
        r"distribution\s*coverage",
        r"collateral\s*coverage",
        r"b-piece\s*cash\s*flow",
    ]),
    ("CapEx", [
        r"cap\s*ex",
        r"capital\s*expenditure",
    ]),
    ("Leverage Ratio", [
        r"debt[/ ]\s*(?:total\s*)?capitalization",
        r"debt\s*to\s*(?:total\s*)?capitalization",
        r"debt[/ ]\s*(?:total\s*)?capital$",
        r"debt\s*to\s*(?:total\s*)?capital$",
        r"debt[/ ]\s*(?:total\s*)?assets",
        r"debt\s*to\s*(?:total\s*)?assets",
        r"debt[/ ]\s*equity",
        r"debt\s*to\s*equity",
        r"debt\s*to\s*capitalization\s*value",
        r"capitalization\s*ratio",
        r"capital\s*ratio$",
        r"consolidated\s*debt[/ ]",
        r"consolidated\s*(?:total\s*)?debt\s*to\s*(?:total\s*)?capitalization",
        r"priority\s*debt",
        r"secured\s*debt[/ ]",
        r"secured\s*(?:debt\s*)?ratio",
        r"secured\s*indebtedness",
        r"total\s*(?:senior\s*)?liabilities[/ ]tangible",
        r"total\s*debt[/ ]\s*(?:total\s*)?asset",
        r"total\s*debt\s*to\s*(?:total\s*)?asset",
        r"total\s*debt[/ ]\s*(?:gross\s*)?asset\s*value",
        r"total\s*debt\s*to\s*(?:gross\s*)?asset\s*value",
        r"total\s*debt[/ ]\s*(?:total\s*)?stockholders",
        r"total\s*debt[/ ]\s*(?:total\s*)?equity",
        r"total\s*debt\s*to\s*(?:total\s*)?equity",
        r"total\s*debt\s*to\s*(?:eligible\s*)?assets",
        r"total\s*debt\s*(?:and\s*guarantees\s*)?to\s*net\s*worth",
        r"total\s*indebtedness[/ ]gross",
        r"unsecured\s*debt[/ ]unencumbered",
        r"equity[/ ]total\s*capitalization",
        r"double\s*leverage",
        r"debt[/ ]reserve\s*value",
        r"principal\s*debt\s*to\s*borrowing",
        r"servicing\s*advance",
        r"(?:total\s*)?debt[/ ]\s*(?:total\s*)?capital\s*ratio",
        r"debt\s*to\s*total\s*capital",
        r"(?:total\s*)?debt\s*to\s*tangible\s*(?:net\s*)?(?:worth|equity|assets)",
        r"debt[/ ]tangible",
        r"debt\s*to\s*net\s*worth",
    ]),
    ("Debt/TNW", [
        r"(?:tangible\s*)?net\s*worth",
        r"consolidated\s*(?:tangible\s*)?net\s*worth",
        r"stockholders.*equity",
        r"common\s*equity",
        r"book\s*net\s*worth",
        r"(?:adjusted\s*)?consolidated\s*net\s*worth",
        r"(?:consolidated\s*)?specified\s*brand",
    ]),
    ("Current Ratio", [
        r"current\s*ratio",
        r"working\s*capital",
        r"quick\s*ratio",
        r"liquidity$",
        r"(?:adjusted\s*)?liquidity\s*ratio",
        r"cash[/ ]current\s*liabilities",
        r"availability$",
        r"cash\s*and\s*(?:marketable\s*securities|equivalents)",
        r"min\s*cash$",
    ]),
    ("EBITDA Floor", [
        r"^min\s*ebitda$",
        r"^min\s*consolidated\s*ebitda$",
        r"^min\s*ebitdax$",
        r"ebitda\s*floor",
        r"min\s*monthly\s*revenue",
    ]),
]

OTHER_PATTERNS = [
    r"non.?performing", r"loan\s*loss", r"tier\s*1", r"risk.?based\s*capital",
    r"regulatory\s*capital", r"statutory", r"return\s*on", r"roa$", r"net\s*income",
    r"combined\s*ratio", r"housing\s*units", r"asset\s*coverage",
    r"unencumbered\s*asset", r"total\s*asset\s*value", r"pv.?10", r"burn",
    r"monthly\s*net\s*loss", r"losses$", r"variable\s*rate", r"subsidiary\s*debt",
    r"total\s*debt$", r"secured\s*debt$", r"priority\s*indebtedness",
    r"development[/ ]construction", r"debt\s*yield", r"max\s*(?:monthly\s*)?(?:net\s*)?loss",
    r"capex[/ ](?:depreciation|sales|ebitda)", r"capital\s*expenditures[/ ]ebitda",
    r"capital\s*expenditures\s*to\s*ebitda",
]


def harmonize_type(raw_type: str) -> str:
    s_lower = raw_type.strip().lower()
    for standard, patterns in TYPE_RULES:
        for pat in patterns:
            if re.search(pat, s_lower):
                return standard
    for pat in OTHER_PATTERNS:
        if re.search(pat, s_lower):
            return "Other"
    return "Other"


def parse_threshold(threshold_str: str) -> float:
    if not threshold_str or not isinstance(threshold_str, str):
        return np.nan
    s = threshold_str.strip().lower()
    if 'b' in s and '$' in s:
        m = re.search(r'[\d.]+', s)
        if m: return float(m.group()) * 1000
    if 'm' in s and '$' in s:
        m = re.search(r'[\d.]+', s)
        if m: return float(m.group())
    if '%' in s:
        m = re.search(r'[\d.]+', s)
        if m: return float(m.group()) / 100
    m = re.search(r'[\d.]+', s)
    if m: return float(m.group())
    return np.nan


def compute_tightness(deal_row, synth_packages, type_ranges):
    realized_n = deal_row.get("realized_n_covenants", 0)
    realized_covs = deal_row.get("realized_covenants", [])
    synth_counts = [p["n_fin_cov"] for p in synth_packages]
    max_n = max(synth_counts) if synth_counts else 1
    count_comp = realized_n / max_n if max_n > 0 else 0

    threshold_scores = []
    for cov in realized_covs:
        ctype = cov["std_type"]
        th = cov["threshold_num"]
        if pd.isna(th) or ctype == "Other" or ctype not in type_ranges:
            continue
        lo, hi = type_ranges[ctype]
        if hi == lo:
            continue
        if ctype in MAX_TYPES:
            score = (hi - th) / (hi - lo)
        elif ctype in MIN_TYPES:
            score = (th - lo) / (hi - lo)
        elif ctype in DOLLAR_TYPES_LOWER:
            score = (hi - th) / (hi - lo)
        elif ctype in DOLLAR_TYPES_HIGHER:
            score = (th - lo) / (hi - lo)
        else:
            continue
        threshold_scores.append(np.clip(score, 0, 1))

    threshold_comp = np.mean(threshold_scores) if threshold_scores else 0
    return 0.4 * count_comp + 0.6 * threshold_comp


def main():
    print("=" * 70)
    print("13b: PARSE EXPANSION TRACK B + POOL WITH ORIGINAL")
    print("=" * 70)

    # ── Load expansion responses ────────────────────────────────────────
    response_files = sorted(glob.glob(str(RAW_DIR / "response_*")))
    print(f"\nLoading {len(response_files)} expansion response files...")

    all_covenants = []
    all_packages = []
    type_map_log = Counter()
    unmapped = Counter()

    for rf in response_files:
        with open(rf) as f:
            r = json.load(f)
        pid = int(r["PackageID"])
        company = r.get("company", "")
        if not r["parse_ok"]:
            print(f"  SKIP {pid}: parse failed")
            continue
        for pkg in r["parsed"]:
            label = pkg.get("package_label", "?")
            restrictiveness = pkg.get("restrictiveness", 0)
            fin_covs = pkg.get("financial_covenants", [])
            neg_covs = pkg.get("negative_covenants", [])
            pkg_row = {
                "PackageID": pid, "company": company,
                "package_label": label, "restrictiveness": restrictiveness,
                "n_fin_cov": len(fin_covs), "n_neg_cov": len(neg_covs),
                "key_feature": pkg.get("key_feature", ""),
            }
            std_types_in_pkg = []
            for i, c in enumerate(fin_covs):
                raw_type = c.get("type", "unknown")
                std_type = harmonize_type(raw_type)
                threshold_raw = c.get("threshold", "")
                threshold_num = parse_threshold(threshold_raw)
                type_map_log[(raw_type, std_type)] += 1
                if std_type == "Other":
                    unmapped[raw_type] += 1
                all_covenants.append({
                    "PackageID": pid, "company": company,
                    "package_label": label, "restrictiveness": restrictiveness,
                    "cov_num": i + 1, "raw_type": raw_type, "std_type": std_type,
                    "threshold_raw": threshold_raw, "threshold_num": threshold_num,
                    "test": c.get("test", ""),
                })
                std_types_in_pkg.append(std_type)
                pkg_row[f"cov_type{i+1}"] = std_type
                pkg_row[f"raw_type{i+1}"] = raw_type
                pkg_row[f"threshold{i+1}"] = threshold_num
                pkg_row[f"threshold_raw{i+1}"] = threshold_raw
            pkg_row["type_set"] = "|".join(sorted(set(std_types_in_pkg)))
            all_packages.append(pkg_row)

    cov_df = pd.DataFrame(all_covenants)
    pkg_df = pd.DataFrame(all_packages)
    print(f"  Covenants: {len(cov_df)} rows")
    print(f"  Packages: {len(pkg_df)} rows")
    print(f"  Unique deals: {pkg_df.PackageID.nunique()}")

    # Save expansion CSVs
    cov_df.to_csv(SYNTH_DIR / "expansion_trackB_covenants_long.csv", index=False)
    pkg_df.to_csv(SYNTH_DIR / "expansion_trackB_packages_wide.csv", index=False)
    print(f"  Saved expansion_trackB_covenants_long.csv")
    print(f"  Saved expansion_trackB_packages_wide.csv")

    # ── Type harmonization report ────────────────────────────────────────
    mapped_count = len(cov_df[cov_df.std_type != "Other"])
    other_count = len(cov_df[cov_df.std_type == "Other"])
    total_covs = len(cov_df)
    std_dist = cov_df.std_type.value_counts()

    report = ["# Expansion Track B: Type Harmonization Report\n",
              f"Total financial covenants: {total_covs}",
              f"Mapped to standard types: {mapped_count} ({100*mapped_count/total_covs:.1f}%)",
              f"Classified as Other: {other_count} ({100*other_count/total_covs:.1f}%)\n",
              "## Standard Type Distribution\n",
              "| Type | Count | Pct |", "|---|---|---|"]
    for t in STANDARD_TYPES:
        c = std_dist.get(t, 0)
        report.append(f"| {t} | {c} | {100*c/total_covs:.1f}% |")
    if unmapped:
        report.append("\n## Unmapped Types (classified as Other)\n")
        report.append("| Raw Type | Count |")
        report.append("|---|---|")
        for t, c in unmapped.most_common(30):
            report.append(f"| {t} | {c} |")
    with open(SYNTH_DIR / "EXPANSION_TYPE_HARMONIZATION_REPORT.md", "w") as f:
        f.write("\n".join(report))
    print(f"  Saved EXPANSION_TYPE_HARMONIZATION_REPORT.md")

    # ── Compute expansion Track B state variables ────────────────────────
    print("\nComputing expansion Track B state variables...")

    # Load expansion realized covenants
    realized_wide = pd.read_csv(SYNTH_DIR / "expansion_realized_covenants_wide.csv")
    realized_long = pd.read_csv(SYNTH_DIR / "expansion_realized_covenants_long.csv")
    sample = pd.read_csv(SYNTH_DIR / "expansion_500_deals.csv")

    # Build type ranges from expansion synthetic data
    type_ranges = {}
    for std_type in STANDARD_TYPES:
        if std_type == "Other":
            continue
        subset = cov_df[cov_df.std_type == std_type]["threshold_num"].dropna()
        if len(subset) >= 5:
            type_ranges[std_type] = (subset.quantile(0.01), subset.quantile(0.99))

    print(f"  Type ranges computed for {len(type_ranges)} types")

    scores = []
    for _, deal in realized_wide.iterrows():
        pid = deal["PackageID"]
        deal_realized = realized_long[realized_long.PackageID == pid]
        realized_covs = []
        for _, row in deal_realized.iterrows():
            realized_covs.append({
                "std_type": row["cov_type"],
                "threshold_num": row["threshold"],
            })
        deal_info = {
            "realized_n_covenants": deal["realized_n_covenants"],
            "realized_covenants": realized_covs,
        }

        deal_pkgs = pkg_df[pkg_df.PackageID == pid]
        if len(deal_pkgs) == 0:
            continue
        synth_packages = deal_pkgs.to_dict("records")

        # 1. Tightness
        realized_tightness = compute_tightness(deal_info, synth_packages, type_ranges)
        synth_tightness_scores = []
        for sp in synth_packages:
            sp_covs = []
            for i in range(1, sp["n_fin_cov"] + 1):
                ct = sp.get(f"cov_type{i}")
                th = sp.get(f"threshold{i}")
                if ct and not pd.isna(th):
                    sp_covs.append({"std_type": ct, "threshold_num": th})
            sp_info = {"realized_n_covenants": sp["n_fin_cov"], "realized_covenants": sp_covs}
            synth_tightness_scores.append(compute_tightness(sp_info, synth_packages, type_ranges))

        n_below = sum(1 for s in synth_tightness_scores if s <= realized_tightness)
        tightness_pctile = n_below / len(synth_tightness_scores) if synth_tightness_scores else np.nan

        # 2. Complexity gap
        synth_median_n = np.median([p["n_fin_cov"] for p in synth_packages])
        complexity_gap = deal["realized_n_covenants"] - synth_median_n

        # 3. Standardization (Jaccard)
        realized_types = set(deal_realized["cov_type"].dropna().unique())
        type_sets = [frozenset(sp.get("type_set", "").split("|")) - {""} for sp in synth_packages]
        type_set_counts = Counter(type_sets)
        modal_set = type_set_counts.most_common(1)[0][0] if type_set_counts else frozenset()

        if len(realized_types | modal_set) > 0:
            jaccard_modal = len(realized_types & modal_set) / len(realized_types | modal_set)
        else:
            jaccard_modal = 1.0

        jaccards = []
        for ts in type_sets:
            union = realized_types | ts
            jaccards.append(len(realized_types & ts) / len(union) if len(union) > 0 else 1.0)
        jaccard_avg = np.mean(jaccards)

        scores.append({
            "PackageID": pid,
            "realized_n_covenants": deal["realized_n_covenants"],
            "realized_is_covlite": deal["realized_is_covlite"],
            "realized_tightness_score": realized_tightness,
            "tightness_pctile": tightness_pctile,
            "complexity_gap": complexity_gap,
            "synth_median_n_cov": synth_median_n,
            "standardization_jaccard_modal": jaccard_modal,
            "standardization_jaccard_avg": jaccard_avg,
            "modal_type_set": "|".join(sorted(modal_set)),
            "realized_type_set": "|".join(sorted(realized_types)),
        })

    scores_df = pd.DataFrame(scores)

    # Merge deal characteristics
    merge_cols = [c for c in ["PackageID", "gvkey", "Company", "industry", "year",
                               "era", "credit_bucket", "AllInDrawn", "DealAmount"]
                  if c in sample.columns]
    if merge_cols:
        scores_df = scores_df.merge(sample[merge_cols], on="PackageID", how="left")

    scores_df["sample"] = "expansion"
    scores_df.to_csv(SYNTH_DIR / "expansion_trackB_deal_scores.csv", index=False)
    print(f"  Saved expansion_trackB_deal_scores.csv ({len(scores_df)} rows)")

    # ── Summary statistics ──────────────────────────────────────────────
    print(f"\n{'='*60}")
    print("EXPANSION TRACK B SCORING SUMMARY")
    print(f"{'='*60}")
    print(f"  Deals scored: {len(scores_df)}")
    print(f"\n  Tightness percentile:")
    print(f"    mean={scores_df.tightness_pctile.mean():.3f}, "
          f"median={scores_df.tightness_pctile.median():.3f}, "
          f"std={scores_df.tightness_pctile.std():.3f}")
    print(f"\n  Complexity gap:")
    print(f"    mean={scores_df.complexity_gap.mean():.3f}, "
          f"median={scores_df.complexity_gap.median():.3f}")
    print(f"\n  Standardization Jaccard (modal):")
    print(f"    mean={scores_df.standardization_jaccard_modal.mean():.3f}, "
          f"median={scores_df.standardization_jaccard_modal.median():.3f}")

    valid = scores_df.dropna(subset=["tightness_pctile", "AllInDrawn"])
    if len(valid) > 10:
        corr = valid["tightness_pctile"].corr(valid["AllInDrawn"])
        print(f"\n  Tightness-spread correlation: {corr:.3f}")

    covlite = scores_df[scores_df.realized_is_covlite == 1]
    noncovlite = scores_df[scores_df.realized_is_covlite == 0]
    if len(covlite) > 0 and len(noncovlite) > 0:
        print(f"\n  Cov-lite deals (n={len(covlite)}):")
        print(f"    tightness_pctile: {covlite.tightness_pctile.mean():.3f}")
        print(f"  Non-cov-lite deals (n={len(noncovlite)}):")
        print(f"    tightness_pctile: {noncovlite.tightness_pctile.mean():.3f}")

    # Credit distribution
    if "credit_bucket" in scores_df.columns:
        print(f"\n  Credit distribution:")
        for bucket in ["IG", "BB", "B", "CCC"]:
            n = len(scores_df[scores_df.credit_bucket == bucket])
            print(f"    {bucket}: {n} ({100*n/len(scores_df):.1f}%)")

    # ── Pool with original sample ────────────────────────────────────────
    print(f"\n{'='*60}")
    print("POOLING WITH ORIGINAL SAMPLE")
    print(f"{'='*60}")

    orig_scores = pd.read_csv(SYNTH_DIR / "trackB_deal_scores.csv")
    orig_scores["sample"] = "original"
    print(f"  Original sample: {len(orig_scores)} deals")
    print(f"  Expansion sample: {len(scores_df)} deals")

    # Ensure consistent columns
    common_cols = sorted(set(orig_scores.columns) & set(scores_df.columns))
    pooled = pd.concat([orig_scores[common_cols], scores_df[common_cols]], ignore_index=True)
    pooled.to_csv(SYNTH_DIR / "pooled_trackB_deal_scores.csv", index=False)
    print(f"  Pooled sample: {len(pooled)} deals → pooled_trackB_deal_scores.csv")

    # Pooled summary
    print(f"\n  Pooled tightness:")
    print(f"    mean={pooled.tightness_pctile.mean():.3f}, "
          f"median={pooled.tightness_pctile.median():.3f}")

    if "credit_bucket" in pooled.columns:
        print(f"\n  Pooled credit distribution:")
        for bucket in ["IG", "BB", "B", "CCC"]:
            n = len(pooled[pooled.credit_bucket == bucket])
            print(f"    {bucket}: {n} ({100*n/len(pooled):.1f}%)")

    valid_pooled = pooled.dropna(subset=["tightness_pctile", "AllInDrawn"])
    if len(valid_pooled) > 10:
        corr = valid_pooled["tightness_pctile"].corr(valid_pooled["AllInDrawn"])
        print(f"\n  Pooled tightness-spread correlation: {corr:.3f}")

    print(f"\n{'='*60}")
    print("DONE")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
