"""
10b_build_expansion_similarity_index.py

Build a similarity index for expansion sample deals → EDGAR contracts.
Same matching logic as 10_build_similarity_index.py.

Input:  expansion_500_deals.csv, main_control_file.json
Output: expansion_similarity_index.json
"""

import json
import pandas as pd
import numpy as np
from pathlib import Path
from collections import defaultdict
import logging

logging.basicConfig(level=logging.INFO, format='%(message)s')
logger = logging.getLogger(__name__)

# Paths — resolve relative to this script's location
BASE_DIR = Path(__file__).resolve().parent.parent
SYNTH_DIR = BASE_DIR / "synthetic_data"
CORPUS_DIR = BASE_DIR.parent / "03_EDGAR_Corpus"

EXPANSION_DEALS_PATH = Path("/tmp/expansion/expansion_500_deals.csv")
EDGAR_METADATA_PATH = CORPUS_DIR / "main_control_file.json"
OUTPUT_PATH = SYNTH_DIR / "expansion_similarity_index.json"

# Also load original sample for SIC enrichment
ORIGINAL_SAMPLE_PATH = SYNTH_DIR / "sample_500_deals.csv"

# ============================================================================
# 1. LOAD DATA
# ============================================================================
logger.info("Loading expansion sample deals...")
expansion_deals = pd.read_csv(EXPANSION_DEALS_PATH)
logger.info(f"  Loaded {len(expansion_deals)} expansion deals")

logger.info("Loading original sample for SIC reference...")
original_sample = pd.read_csv(ORIGINAL_SAMPLE_PATH)
logger.info(f"  Loaded {len(original_sample)} original deals")

# Combine for SIC lookup
all_deals = pd.concat([original_sample, expansion_deals], ignore_index=True)

logger.info("Loading EDGAR corpus metadata...")
with open(EDGAR_METADATA_PATH, 'r') as f:
    edgar_data = json.load(f)
logger.info(f"  Loaded {len(edgar_data)} EDGAR contracts")

# ============================================================================
# 2. BUILD EDGAR DATAFRAME
# ============================================================================
logger.info("Building EDGAR DataFrame...")
edgar_records = []
for filepath, entry in edgar_data.items():
    has_covenant = (
        entry.get('covenant_section') and
        any(v.get('top_line') is not None and v.get('bottom_line') is not None
            for v in entry['covenant_section'].values())
    )

    if not has_covenant:
        continue

    rated = entry.get('rated')
    junk = entry.get('junk')
    if rated == 1 and junk == 0:
        credit_bucket = 'IG-like'
    elif rated == 1 and junk == 1:
        credit_bucket = 'BB-like'
    elif rated == 0:
        credit_bucket = 'Unrated'
    else:
        credit_bucket = None

    year = entry.get('year')
    if year and year < 2005:
        era = 'Pre-2005'
    elif year and year < 2013:
        era = '2005-2012'
    else:
        era = 'Post-2012'

    edgar_records.append({
        'filepath': filepath,
        'company': entry.get('company'),
        'year': year,
        'era': era,
        'packageid': entry.get('packageid'),
        'gvkey': entry.get('gvkey'),
        'total_amount': entry.get('total_amount'),
        'credit_bucket': credit_bucket,
        'rated': rated,
        'junk': junk,
        'loan_types': entry.get('loan_types', []),
        'all_in_drawn_spreads': entry.get('all_in_drawn_spreads', []),
        'deal_purpose': entry.get('deal_purpose'),
        'assets': entry.get('assets'),
    })

edgar_df = pd.DataFrame(edgar_records)
logger.info(f"  EDGAR DataFrame: {len(edgar_df)} contracts with covenant sections")

# ============================================================================
# 3. ENRICH WITH SIC CODES
# ============================================================================
logger.info("Enriching with SIC codes...")

# Build gvkey -> SIC mapping from ALL deals (original + expansion)
gvkey_to_sic = all_deals[['gvkey', 'PrimarySICCode']].drop_duplicates()
gvkey_to_sic = gvkey_to_sic[gvkey_to_sic['PrimarySICCode'].notna()]
gvkey_to_sic_dict = dict(zip(gvkey_to_sic['gvkey'], gvkey_to_sic['PrimarySICCode']))

edgar_df['sic2'] = edgar_df['gvkey'].map(
    lambda x: int(gvkey_to_sic_dict.get(x, np.nan) // 100)
    if (x in gvkey_to_sic_dict and pd.notna(gvkey_to_sic_dict.get(x)))
    else np.nan
)

expansion_deals['sic2'] = expansion_deals['PrimarySICCode'].apply(
    lambda x: int(x // 100) if pd.notna(x) else np.nan
)
expansion_deals['sic1'] = expansion_deals['PrimarySICCode'].apply(
    lambda x: int(x // 1000) if pd.notna(x) else np.nan
)

edgar_df['sic1'] = edgar_df['sic2'].apply(
    lambda x: int(x // 10) if pd.notna(x) else np.nan
)

logger.info(f"  Expansion deals with SIC: {expansion_deals['sic2'].notna().sum()} / {len(expansion_deals)}")
logger.info(f"  EDGAR contracts with SIC: {edgar_df['sic2'].notna().sum()} / {len(edgar_df)}")

# ============================================================================
# 4. MATCHING FUNCTIONS (identical to 10_build_similarity_index.py)
# ============================================================================
def credit_distance(c1, c2):
    order = ['CCC-like', 'B-like', 'BB-like', 'IG-like', 'Unrated']
    try:
        idx1 = order.index(c1) if c1 else -1
        idx2 = order.index(c2) if c2 else -1
        if idx1 == -1 or idx2 == -1:
            return 3
        return abs(idx1 - idx2)
    except:
        return 3

def find_matches(sample_row, edgar_df, min_matches=5):
    sic2 = sample_row['sic2']
    sic1 = sample_row['sic1']
    era = sample_row['era']

    era_order = {'Pre-2005': 0, '2005-2012': 1, 'Post-2012': 2}
    era_idx = era_order.get(era, 1)
    adjacent_eras = [
        k for k in era_order.keys() if abs(era_order[k] - era_idx) <= 1
    ]

    if pd.notna(sic2):
        mask = (edgar_df['sic2'] == sic2) & (edgar_df['era'] == era)
        candidates = edgar_df[mask].copy()
        if len(candidates) >= min_matches:
            return candidates, 'exact'

    if pd.notna(sic1):
        mask = (edgar_df['sic1'] == sic1) & (edgar_df['era'] == era)
        candidates = edgar_df[mask].copy()
        if len(candidates) >= min_matches:
            return candidates, 'sic1_era'

    if pd.notna(sic2):
        mask = edgar_df['sic2'] == sic2
        candidates = edgar_df[mask].copy()
        if len(candidates) >= min_matches:
            return candidates, 'sic2_noera'

    if pd.notna(sic1):
        mask = (edgar_df['sic1'] == sic1) & (edgar_df['era'].isin(adjacent_eras))
        candidates = edgar_df[mask].copy()
        if len(candidates) >= min_matches:
            return candidates, 'sic1_adjacent'

    if pd.notna(sic1):
        mask = edgar_df['sic1'] == sic1
        candidates = edgar_df[mask].copy()
        if len(candidates) >= min_matches:
            return candidates, 'sic1_all'

    candidates = edgar_df.copy()
    return candidates, 'insufficient'

def score_candidates(sample_row, candidates, max_matches=50):
    if len(candidates) == 0:
        return []

    candidates = candidates.copy()

    amount = sample_row['DealAmount']
    credit = sample_row['credit_bucket']
    loan_type = sample_row['LoanType']

    candidates['sim_score'] = 0.0

    candidates['credit_dist'] = candidates['credit_bucket'].apply(
        lambda c: credit_distance(credit, c)
    )
    candidates['sim_score'] += candidates['credit_dist'] * 1.0

    candidates['log_amount'] = candidates['total_amount'].apply(
        lambda x: np.log(max(x, 1)) if pd.notna(x) else np.nan
    )
    log_amount_sample = np.log(max(amount, 1))
    candidates['size_dist'] = (candidates['log_amount'] - log_amount_sample).abs()
    candidates['sim_score'] += candidates['size_dist'] * 0.5

    if pd.notna(loan_type):
        loan_type_lower = str(loan_type).lower()
        def loan_match_bonus(loan_list):
            if not loan_list:
                return 0
            loan_list_lower = [str(x).lower() for x in loan_list]
            if any(loan_type_lower in lt for lt in loan_list_lower):
                return -0.5
            return 0
        candidates['sim_score'] += candidates['loan_types'].apply(loan_match_bonus)

    candidates = candidates.sort_values('sim_score')
    return candidates.head(max_matches)

# ============================================================================
# 5. BUILD SIMILARITY INDEX
# ============================================================================
logger.info("\nMatching expansion deals to EDGAR contracts...")

similarity_index = {}
match_stats = defaultdict(int)
match_counts = []

for idx, sample_row in expansion_deals.iterrows():
    pkg_id = str(sample_row['PackageID'])

    candidates, match_level = find_matches(sample_row, edgar_df)

    if len(candidates) == 0:
        similarity_index[pkg_id] = []
        match_stats['insufficient_data'] += 1
        continue

    scored = score_candidates(sample_row, candidates)

    matches = []
    for _, cand in scored.iterrows():
        matches.append({
            'filepath': cand['filepath'],
            'similarity_score': float(cand['sim_score']),
            'year': int(cand['year']) if pd.notna(cand['year']) else None,
            'company': cand['company'],
            'total_amount': float(cand['total_amount']) if pd.notna(cand['total_amount']) else None,
            'credit_bucket': cand['credit_bucket'],
            'era': cand['era'],
            'match_level': match_level,
        })

    similarity_index[pkg_id] = matches
    match_stats[match_level] += 1
    match_counts.append(len(matches))

# ============================================================================
# 6. SAVE OUTPUT
# ============================================================================
logger.info("\nSaving expansion similarity index...")
with open(OUTPUT_PATH, 'w') as f:
    json.dump(similarity_index, f, indent=2)
logger.info(f"  Saved to {OUTPUT_PATH}")

# ============================================================================
# 7. SUMMARY
# ============================================================================
logger.info("\n" + "="*70)
logger.info("EXPANSION SIMILARITY INDEX SUMMARY")
logger.info("="*70)

logger.info(f"\nTotal expansion deals: {len(expansion_deals)}")
logger.info(f"Deals with matches: {len([v for v in similarity_index.values() if v])}")
logger.info(f"Deals without matches: {len([v for v in similarity_index.values() if not v])}")

logger.info(f"\nMatch level distribution:")
for level in ['exact', 'sic1_era', 'sic2_noera', 'sic1_adjacent', 'sic1_all', 'insufficient', 'insufficient_data']:
    count = match_stats[level]
    pct = 100.0 * count / len(expansion_deals) if len(expansion_deals) > 0 else 0
    logger.info(f"  {level:20s}: {count:4d} ({pct:5.1f}%)")

logger.info(f"\nMatches per deal (top-50 limit):")
if match_counts:
    logger.info(f"  Mean: {np.mean(match_counts):.1f}")
    logger.info(f"  Median: {np.median(match_counts):.1f}")
    logger.info(f"  Min: {np.min(match_counts)}")
    logger.info(f"  Max: {np.max(match_counts)}")

# Collect all unique filepaths (for reporting)
all_fps = set()
for matches in similarity_index.values():
    for m in matches:
        all_fps.add(m['filepath'])
logger.info(f"\nTotal unique EDGAR filepaths referenced: {len(all_fps)}")

logger.info("\n✓ Expansion similarity index built successfully.")
