"""
13_parse_and_validate.py
Parse Track B (text-conditioned) LLM output into structured CSVs.
Harmonize 249 unique covenant type strings → 10 standard DealScan categories + Other.
Compute Track B versions of the three state variables.

Outputs:
  - trackB_covenants_long.csv   (one row per covenant)
  - trackB_packages_wide.csv    (one row per package)
  - trackB_deal_scores.csv      (one row per deal, with state variables)
  - TYPE_HARMONIZATION_REPORT.md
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
RAW_DIR = SYNTH_DIR / "text_generated_raw"

# ── Standard DealScan categories ────────────────────────────────────────

STANDARD_TYPES = [
    "Debt/EBITDA", "Interest Coverage", "Fixed Charge Coverage",
    "Leverage Ratio", "CapEx", "Debt/TNW", "Current Ratio",
    "DSCR", "Sr Debt/EBITDA", "EBITDA Floor", "Other"
]

# Direction: MAX types → lower threshold = tighter
#            MIN types → higher threshold = tighter
MAX_TYPES = {"Debt/EBITDA", "Leverage Ratio", "Debt/TNW", "Sr Debt/EBITDA"}
MIN_TYPES = {"Interest Coverage", "Fixed Charge Coverage", "Current Ratio", "DSCR"}
DOLLAR_TYPES_LOWER = {"CapEx"}       # lower = tighter
DOLLAR_TYPES_HIGHER = {"EBITDA Floor"}  # higher = tighter

# ── Type harmonization map ──────────────────────────────────────────────
# Keyword-based matching. Order matters — first match wins.

TYPE_RULES = [
    # Sr Debt/EBITDA (must come before Debt/EBITDA)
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
    # Debt/EBITDA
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
    # Interest Coverage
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
    # Fixed Charge Coverage
    ("Fixed Charge Coverage", [
        r"fixed\s*charge",
        r"ebitda[/ ]\s*fixed\s*charge",
        r"ebitda\s*to\s*fixed\s*charge",
        r"ebitdax\s*to\s*total\s*interest",
        r"ebitdar\s*coverage",
    ]),
    # DSCR (debt service coverage)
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
    # CapEx
    ("CapEx", [
        r"cap\s*ex",
        r"capital\s*expenditure",
    ]),
    # Leverage Ratio (debt/capitalization, debt/assets, debt/equity)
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
    # Debt/TNW (net worth floors — MIN type)
    ("Debt/TNW", [
        r"(?:tangible\s*)?net\s*worth",
        r"consolidated\s*(?:tangible\s*)?net\s*worth",
        r"stockholders.*equity",
        r"common\s*equity",
        r"book\s*net\s*worth",
        r"(?:adjusted\s*)?consolidated\s*net\s*worth",
        r"(?:consolidated\s*)?specified\s*brand",
    ]),
    # Current Ratio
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
    # EBITDA Floor
    ("EBITDA Floor", [
        r"^min\s*ebitda$",
        r"^min\s*consolidated\s*ebitda$",
        r"^min\s*ebitdax$",
        r"ebitda\s*floor",
        r"min\s*monthly\s*revenue",
    ]),
]

# Catch-all patterns for types that are clearly industry-specific / niche
# These go to "Other"
OTHER_PATTERNS = [
    r"non.?performing",
    r"loan\s*loss",
    r"tier\s*1",
    r"risk.?based\s*capital",
    r"regulatory\s*capital",
    r"statutory",
    r"return\s*on",
    r"roa$",
    r"net\s*income",
    r"combined\s*ratio",
    r"housing\s*units",
    r"asset\s*coverage",
    r"unencumbered\s*asset",
    r"total\s*asset\s*value",
    r"pv.?10",
    r"burn",
    r"monthly\s*net\s*loss",
    r"losses$",
    r"variable\s*rate",
    r"subsidiary\s*debt",
    r"total\s*debt$",
    r"secured\s*debt$",
    r"priority\s*indebtedness",
    r"development[/ ]construction",
    r"debt\s*yield",
    r"max\s*(?:monthly\s*)?(?:net\s*)?loss",
    r"capex[/ ](?:depreciation|sales|ebitda)",
    r"capital\s*expenditures[/ ]ebitda",
    r"capital\s*expenditures\s*to\s*ebitda",
]


def harmonize_type(raw_type: str) -> str:
    """Map a raw LLM covenant type string to one of 10 standard categories + Other."""
    s = raw_type.strip()

    # Remove leading Max/Min for matching purposes
    s_lower = s.lower()

    # Check each rule set
    for standard, patterns in TYPE_RULES:
        for pat in patterns:
            if re.search(pat, s_lower):
                return standard

    # Check Other patterns
    for pat in OTHER_PATTERNS:
        if re.search(pat, s_lower):
            return "Other"

    return "Other"


def parse_threshold(threshold_str: str) -> float:
    """Extract numeric value from threshold string like '3.75x', '$200M', '65%'."""
    if not threshold_str or not isinstance(threshold_str, str):
        return np.nan

    s = threshold_str.strip().lower()

    # Try to find a number
    # Handle "$1.5B" → 1500
    if 'b' in s and '$' in s:
        m = re.search(r'[\d.]+', s)
        if m:
            return float(m.group()) * 1000  # convert to $M

    # Handle "$200M" → 200
    if 'm' in s and '$' in s:
        m = re.search(r'[\d.]+', s)
        if m:
            return float(m.group())

    # Handle percentage "65%" → 0.65
    if '%' in s:
        m = re.search(r'[\d.]+', s)
        if m:
            return float(m.group()) / 100

    # Handle "3.75x" → 3.75
    m = re.search(r'[\d.]+', s)
    if m:
        return float(m.group())

    return np.nan


def compute_tightness(deal_row, synth_packages, type_ranges):
    """Compute composite tightness score for a realized deal.
    Same methodology as 05_compute_scores.py but applied to Track B data."""

    realized_n = deal_row.get("realized_n_covenants", 0)
    realized_covs = deal_row.get("realized_covenants", [])

    # Get max covenant count across synthetic packages
    synth_counts = [p["n_fin_cov"] for p in synth_packages]
    max_n = max(synth_counts) if synth_counts else 1

    # Count component: realized / max synthetic
    count_comp = realized_n / max_n if max_n > 0 else 0

    # Threshold component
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
            # Lower threshold = tighter → invert
            score = (hi - th) / (hi - lo)
        elif ctype in MIN_TYPES:
            # Higher threshold = tighter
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
    # ── Load all responses ──────────────────────────────────────────────
    response_files = sorted(glob.glob(str(RAW_DIR / "response_*.json")))
    print(f"Loading {len(response_files)} response files...")

    all_covenants = []  # long format
    all_packages = []   # wide format
    type_map_log = Counter()  # raw_type → std_type counts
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
            n_neg = len(neg_covs)

            pkg_row = {
                "PackageID": pid,
                "company": company,
                "package_label": label,
                "restrictiveness": restrictiveness,
                "n_fin_cov": len(fin_covs),
                "n_neg_cov": n_neg,
                "key_feature": pkg.get("key_feature", ""),
            }

            # Process financial covenants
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
                    "PackageID": pid,
                    "company": company,
                    "package_label": label,
                    "restrictiveness": restrictiveness,
                    "cov_num": i + 1,
                    "raw_type": raw_type,
                    "std_type": std_type,
                    "threshold_raw": threshold_raw,
                    "threshold_num": threshold_num,
                    "test": c.get("test", ""),
                })

                std_types_in_pkg.append(std_type)

                # Add to wide format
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

    # ── Save long and wide CSVs ─────────────────────────────────────────
    cov_df.to_csv(SYNTH_DIR / "trackB_covenants_long.csv", index=False)
    pkg_df.to_csv(SYNTH_DIR / "trackB_packages_wide.csv", index=False)
    print(f"  Saved trackB_covenants_long.csv and trackB_packages_wide.csv")

    # ── Type harmonization report ────────────────────────────────────────
    # Compute mapping stats
    mapped_count = len(cov_df[cov_df.std_type != "Other"])
    other_count = len(cov_df[cov_df.std_type == "Other"])
    total_covs = len(cov_df)

    std_dist = cov_df.std_type.value_counts()

    report = []
    report.append("# Track B: Type Harmonization Report\n")
    report.append(f"Total financial covenants: {total_covs}")
    report.append(f"Mapped to standard types: {mapped_count} ({100*mapped_count/total_covs:.1f}%)")
    report.append(f"Classified as Other: {other_count} ({100*other_count/total_covs:.1f}%)\n")

    report.append("## Standard Type Distribution\n")
    report.append("| Type | Count | Pct |")
    report.append("|---|---|---|")
    for t in STANDARD_TYPES:
        c = std_dist.get(t, 0)
        report.append(f"| {t} | {c} | {100*c/total_covs:.1f}% |")

    if unmapped:
        report.append("\n## Unmapped Types (classified as Other)\n")
        report.append("| Raw Type | Count |")
        report.append("|---|---|")
        for t, c in unmapped.most_common(30):
            report.append(f"| {t} | {c} |")
        if len(unmapped) > 30:
            report.append(f"| ... | ({len(unmapped) - 30} more) |")

    report_text = "\n".join(report)
    with open(SYNTH_DIR / "TYPE_HARMONIZATION_REPORT.md", "w") as f:
        f.write(report_text)
    print(f"  Saved TYPE_HARMONIZATION_REPORT.md")

    # ── Compute Track B state variables ──────────────────────────────────
    print("\nComputing Track B state variables...")

    # Load realized covenants
    realized_wide = pd.read_csv(SYNTH_DIR / "realized_covenants_wide.csv")
    realized_long = pd.read_csv(SYNTH_DIR / "realized_covenants_long.csv")

    # Load sample deals for characteristics
    sample = pd.read_csv(SYNTH_DIR / "sample_500_deals.csv")

    # Build type ranges from Track B synthetic data (1st-99th percentile)
    type_ranges = {}
    for std_type in STANDARD_TYPES:
        if std_type == "Other":
            continue
        subset = cov_df[cov_df.std_type == std_type]["threshold_num"].dropna()
        if len(subset) >= 5:
            type_ranges[std_type] = (subset.quantile(0.01), subset.quantile(0.99))

    # For each deal, compute state variables
    scores = []
    for _, deal in realized_wide.iterrows():
        pid = deal["PackageID"]

        # Get realized covenants with harmonized types
        deal_realized = realized_long[realized_long.PackageID == pid]
        realized_covs = []
        for _, row in deal_realized.iterrows():
            realized_covs.append({
                "std_type": row["cov_type"],  # already harmonized in DealScan
                "threshold_num": row["threshold"],
            })

        deal_info = {
            "realized_n_covenants": deal["realized_n_covenants"],
            "realized_covenants": realized_covs,
        }

        # Get this deal's synthetic packages from Track B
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
            sp_info = {
                "realized_n_covenants": sp["n_fin_cov"],
                "realized_covenants": sp_covs,
            }
            synth_tightness_scores.append(
                compute_tightness(sp_info, synth_packages, type_ranges))

        # Percentile: fraction of synthetic scores ≤ realized
        n_below = sum(1 for s in synth_tightness_scores if s <= realized_tightness)
        tightness_pctile = n_below / len(synth_tightness_scores) if synth_tightness_scores else np.nan

        # 2. Complexity gap
        synth_median_n = np.median([p["n_fin_cov"] for p in synth_packages])
        complexity_gap = deal["realized_n_covenants"] - synth_median_n

        # 3. Standardization (Jaccard)
        realized_types = set(deal_realized["cov_type"].dropna().unique())
        # Modal type set
        type_sets = [frozenset(sp.get("type_set", "").split("|")) - {""} for sp in synth_packages]
        type_set_counts = Counter(type_sets)
        modal_set = type_set_counts.most_common(1)[0][0] if type_set_counts else frozenset()

        if len(realized_types | modal_set) > 0:
            jaccard_modal = len(realized_types & modal_set) / len(realized_types | modal_set)
        else:
            jaccard_modal = 1.0  # both empty = perfect match (cov-lite)

        # Average Jaccard across all 5 packages
        jaccards = []
        for ts in type_sets:
            union = realized_types | ts
            if len(union) > 0:
                jaccards.append(len(realized_types & ts) / len(union))
            else:
                jaccards.append(1.0)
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

    # Merge in deal characteristics
    if "PackageID" in sample.columns:
        scores_df = scores_df.merge(
            sample[["PackageID", "gvkey", "Company", "industry", "year",
                     "era", "credit_bucket", "AllInDrawn", "DealAmount"]],
            on="PackageID", how="left"
        )

    scores_df.to_csv(SYNTH_DIR / "trackB_deal_scores.csv", index=False)
    print(f"  Saved trackB_deal_scores.csv ({len(scores_df)} rows)")

    # ── Summary statistics ──────────────────────────────────────────────
    print(f"\n{'='*60}")
    print("TRACK B SCORING SUMMARY")
    print(f"{'='*60}")
    print(f"  Deals scored: {len(scores_df)}")
    print(f"\n  Tightness percentile:")
    print(f"    mean={scores_df.tightness_pctile.mean():.3f}, "
          f"median={scores_df.tightness_pctile.median():.3f}, "
          f"std={scores_df.tightness_pctile.std():.3f}")
    print(f"\n  Complexity gap (realized - synth median):")
    print(f"    mean={scores_df.complexity_gap.mean():.3f}, "
          f"median={scores_df.complexity_gap.median():.3f}")
    print(f"\n  Standardization Jaccard (modal):")
    print(f"    mean={scores_df.standardization_jaccard_modal.mean():.3f}, "
          f"median={scores_df.standardization_jaccard_modal.median():.3f}")
    print(f"\n  Standardization Jaccard (avg):")
    print(f"    mean={scores_df.standardization_jaccard_avg.mean():.3f}, "
          f"median={scores_df.standardization_jaccard_avg.median():.3f}")

    # Correlation with spread
    valid = scores_df.dropna(subset=["tightness_pctile", "AllInDrawn"])
    if len(valid) > 10:
        corr = valid["tightness_pctile"].corr(valid["AllInDrawn"])
        print(f"\n  Tightness-spread correlation: {corr:.3f}")

    # Cov-lite comparison
    covlite = scores_df[scores_df.realized_is_covlite == 1]
    noncovlite = scores_df[scores_df.realized_is_covlite == 0]
    if len(covlite) > 0 and len(noncovlite) > 0:
        print(f"\n  Cov-lite deals (n={len(covlite)}):")
        print(f"    tightness_pctile: {covlite.tightness_pctile.mean():.3f}")
        print(f"    jaccard_modal: {covlite.standardization_jaccard_modal.mean():.3f}")
        print(f"  Non-cov-lite deals (n={len(noncovlite)}):")
        print(f"    tightness_pctile: {noncovlite.tightness_pctile.mean():.3f}")
        print(f"    jaccard_modal: {noncovlite.standardization_jaccard_modal.mean():.3f}")


if __name__ == "__main__":
    main()
