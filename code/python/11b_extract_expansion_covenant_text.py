"""
11b_extract_expansion_covenant_text.py

Extract covenant text for expansion sample's EDGAR matches.
Reuses existing covenant_texts.json entries where available,
only extracts NEW filepaths from the zip.

Merges results into a combined covenant_texts_combined.json
that 12_generate_counterfactuals.py can load.
"""

import json
import zipfile
from pathlib import Path
from collections import defaultdict
import statistics

BASE_DIR = Path(__file__).parent.parent
SYNTHETIC_DATA_DIR = BASE_DIR / "synthetic_data"
CORPUS_DIR = BASE_DIR.parent / "03_EDGAR_Corpus"

EXPANSION_SIM_INDEX_PATH = SYNTHETIC_DATA_DIR / "expansion_similarity_index.json"
EXISTING_COV_TEXTS_PATH = SYNTHETIC_DATA_DIR / "covenant_texts.json"
CONTROL_FILE_PATH = CORPUS_DIR / "main_control_file.json"
ZIP_PATH = CORPUS_DIR / "publicly_filed_contracts.zip"
OUTPUT_PATH = SYNTHETIC_DATA_DIR / "expansion_covenant_texts.json"
COMBINED_OUTPUT_PATH = SYNTHETIC_DATA_DIR / "covenant_texts_combined.json"

print("=" * 80)
print("STEP 11b: Extract Expansion Covenant Text from EDGAR Corpus")
print("=" * 80)

# Load expansion similarity index
print("\nLoading expansion_similarity_index.json...")
with open(EXPANSION_SIM_INDEX_PATH) as f:
    sim_index = json.load(f)
print(f"  Loaded {len(sim_index)} PackageIDs")

# Collect all unique filepaths needed
all_filepaths = set()
for deal_matches in sim_index.values():
    for match in deal_matches:
        if 'filepath' in match:
            all_filepaths.add(match['filepath'])
print(f"  Found {len(all_filepaths)} unique filepaths needed")

# Load existing covenant texts
print("\nLoading existing covenant_texts.json...")
with open(EXISTING_COV_TEXTS_PATH) as f:
    existing_texts = json.load(f)
print(f"  Existing entries: {len(existing_texts)}")

# Determine which filepaths are new
already_extracted = set(existing_texts.keys())
new_filepaths = all_filepaths - already_extracted
reusable = all_filepaths & already_extracted
print(f"  Reusable (already extracted): {len(reusable)}")
print(f"  New (need extraction): {len(new_filepaths)}")

if len(new_filepaths) == 0:
    print("\nAll filepaths already extracted! Creating combined output...")
    # Just combine — filter existing to what we need
    combined = dict(existing_texts)  # keep all existing
    with open(COMBINED_OUTPUT_PATH, 'w') as f:
        json.dump(combined, f, indent=2)
    print(f"Saved combined output: {len(combined)} entries → {COMBINED_OUTPUT_PATH}")
    print("Done.")
    exit(0)

# Load control file
print("\nLoading main_control_file.json...")
with open(CONTROL_FILE_PATH) as f:
    control_file = json.load(f)
print(f"  Loaded metadata for {len(control_file)} contracts")

# Extract new filepaths from zip
print(f"\nExtracting {len(new_filepaths)} new covenant sections from ZIP...")
new_covenant_texts = {}
missing_filepaths = []
failed_extracts = []

with zipfile.ZipFile(ZIP_PATH, 'r') as z:
    for i, filepath in enumerate(sorted(new_filepaths)):
        if (i + 1) % 100 == 0:
            print(f"  Progress: {i + 1}/{len(new_filepaths)}")

        if filepath not in control_file:
            missing_filepaths.append(filepath)
            continue

        metadata = control_file[filepath]

        try:
            text_content = z.read(filepath).decode('utf-8', errors='ignore')
            lines = text_content.split('\n')

            # Extract covenant sections
            covenant_text_parts = []
            covenant_line_count = 0

            cov_section = metadata.get('covenant_section')
            if cov_section and isinstance(cov_section, dict):
                for section_key in sorted(cov_section.keys()):
                    section_info = cov_section[section_key]
                    if section_info is not None:
                        top_line = section_info.get('top_line')
                        bottom_line = section_info.get('bottom_line')

                        if top_line is not None and bottom_line is not None:
                            extracted_lines = lines[top_line - 1 : bottom_line]
                            covenant_text_parts.append('\n'.join(extracted_lines))
                            covenant_line_count += len(extracted_lines)

            covenant_text = '\n\n'.join(covenant_text_parts)

            # Extract default sections
            default_text_parts = []
            default_line_count = 0

            default_section = metadata.get('default_section')
            if default_section and isinstance(default_section, dict):
                for section_key in sorted(default_section.keys()):
                    section_info = default_section[section_key]
                    if section_info is not None:
                        top_line = section_info.get('top_line')
                        bottom_line = section_info.get('bottom_line')

                        if top_line is not None and bottom_line is not None:
                            extracted_lines = lines[top_line - 1 : bottom_line]
                            default_text_parts.append('\n'.join(extracted_lines))
                            default_line_count += len(extracted_lines)

            default_text = '\n\n'.join(default_text_parts)

            new_covenant_texts[filepath] = {
                'covenant_text': covenant_text,
                'default_text': default_text,
                'n_covenant_lines': covenant_line_count,
                'n_default_lines': default_line_count,
                'company': metadata.get('company'),
                'year': metadata.get('year'),
            }

        except Exception as e:
            failed_extracts.append((filepath, str(e)))

print(f"\nNew extraction complete.")
print(f"  Successfully extracted: {len(new_covenant_texts)}")
print(f"  Missing from metadata: {len(missing_filepaths)}")
print(f"  Failed to extract: {len(failed_extracts)}")

# Save new extractions
print(f"\nSaving new extractions to {OUTPUT_PATH}...")
with open(OUTPUT_PATH, 'w') as f:
    json.dump(new_covenant_texts, f, indent=2)
print(f"  Saved {len(new_covenant_texts)} new entries")

# Create combined output (existing + new)
print(f"\nCreating combined covenant texts...")
combined = dict(existing_texts)
combined.update(new_covenant_texts)
with open(COMBINED_OUTPUT_PATH, 'w') as f:
    json.dump(combined, f, indent=2)
print(f"  Combined total: {len(combined)} entries → {COMBINED_OUTPUT_PATH}")

# Summary stats for new extractions
if new_covenant_texts:
    cov_lengths = [v['n_covenant_lines'] for v in new_covenant_texts.values() if v['n_covenant_lines'] > 0]
    if cov_lengths:
        print(f"\nNew extraction stats:")
        print(f"  Covenant sections with content: {len(cov_lengths)}")
        print(f"  Median length (lines): {statistics.median(cov_lengths):.0f}")
        print(f"  Mean length (lines): {statistics.mean(cov_lengths):.1f}")
        print(f"  Min / Max: {min(cov_lengths)} / {max(cov_lengths)}")

print(f"\n✓ Done. Combined covenant texts ready for generation.")
