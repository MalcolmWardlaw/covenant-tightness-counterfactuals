"""
Extract covenant and default section text from EDGAR corpus.

Loads similarity_index.json to identify which contracts to extract,
uses main_control_file.json for line boundaries,
and extracts text from the zipped contract files.
"""

import json
import zipfile
from pathlib import Path
from collections import defaultdict
import statistics

# Paths
BASE_DIR = Path(__file__).parent.parent
SYNTHETIC_DATA_DIR = BASE_DIR / "synthetic_data"
CORPUS_DIR = BASE_DIR.parent / "03_EDGAR_Corpus"

SIM_INDEX_PATH = SYNTHETIC_DATA_DIR / "similarity_index.json"
CONTROL_FILE_PATH = CORPUS_DIR / "main_control_file.json"
ZIP_PATH = CORPUS_DIR / "publicly_filed_contracts.zip"
OUTPUT_PATH = SYNTHETIC_DATA_DIR / "covenant_texts.json"

print("=" * 80)
print("STEP 11: Extract Covenant Section Text from EDGAR Corpus")
print("=" * 80)

# Load similarity index
print("\nLoading similarity_index.json...")
with open(SIM_INDEX_PATH) as f:
    sim_index = json.load(f)

print(f"  Loaded {len(sim_index)} PackageIDs")

# Collect all unique filepaths
all_filepaths = set()
for deal_matches in sim_index.values():
    for match in deal_matches:
        if 'filepath' in match:
            all_filepaths.add(match['filepath'])

print(f"  Found {len(all_filepaths)} unique filepaths to extract")

# Load control file
print("\nLoading main_control_file.json...")
with open(CONTROL_FILE_PATH) as f:
    control_file = json.load(f)

print(f"  Loaded metadata for {len(control_file)} contracts")

# Open zip and extract text
print("\nOpening ZIP file and extracting covenant sections...")
covenant_texts = {}
missing_filepaths = []
failed_extracts = []

with zipfile.ZipFile(ZIP_PATH, 'r') as z:
    for i, filepath in enumerate(sorted(all_filepaths)):
        if (i + 1) % 100 == 0:
            print(f"  Progress: {i + 1}/{len(all_filepaths)}")
        
        # Get metadata for this file
        if filepath not in control_file:
            missing_filepaths.append(filepath)
            continue
        
        metadata = control_file[filepath]
        
        try:
            # Read text from zip
            text_content = z.read(filepath).decode('utf-8', errors='ignore')
            lines = text_content.split('\n')
            
            # Extract covenant sections
            covenant_text_parts = []
            covenant_line_count = 0
            
            cov_section = metadata.get('covenant_section')
            if cov_section and isinstance(cov_section, dict):
                # covenant_section can have multiple sections ("1", "2", etc.)
                for section_key in sorted(cov_section.keys()):
                    section_info = cov_section[section_key]
                    if section_info is not None:
                        top_line = section_info.get('top_line')
                        bottom_line = section_info.get('bottom_line')
                        
                        if top_line is not None and bottom_line is not None:
                            # Lines are 1-indexed; convert to 0-indexed
                            extracted_lines = lines[top_line - 1 : bottom_line]
                            covenant_text_parts.append('\n'.join(extracted_lines))
                            covenant_line_count += len(extracted_lines)
            
            covenant_text = '\n\n'.join(covenant_text_parts)
            
            # Extract default sections (same logic)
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
            
            # Store in output dict
            covenant_texts[filepath] = {
                'covenant_text': covenant_text,
                'default_text': default_text,
                'n_covenant_lines': covenant_line_count,
                'n_default_lines': default_line_count,
                'company': metadata.get('company'),
                'year': metadata.get('year'),
            }
            
        except Exception as e:
            failed_extracts.append((filepath, str(e)))

print(f"\nExtraction complete.")
print(f"  Successfully extracted: {len(covenant_texts)}")
print(f"  Missing from metadata: {len(missing_filepaths)}")
print(f"  Failed to extract: {len(failed_extracts)}")

if failed_extracts:
    print(f"\n  First 5 failures:")
    for fp, err in failed_extracts[:5]:
        print(f"    {fp}: {err[:100]}")

if missing_filepaths:
    print(f"\n  First 5 missing from metadata:")
    for fp in missing_filepaths[:5]:
        print(f"    {fp}")

# Compute summary statistics
covenant_lengths = [v['n_covenant_lines'] for v in covenant_texts.values() if v['n_covenant_lines'] > 0]
default_lengths = [v['n_default_lines'] for v in covenant_texts.values() if v['n_default_lines'] > 0]

print(f"\n" + "=" * 80)
print("Summary Statistics")
print("=" * 80)
print(f"Total unique filepaths needed:          {len(all_filepaths)}")
print(f"Successfully extracted:                  {len(covenant_texts)}")
print(f"Missing from metadata:                   {len(missing_filepaths)}")
print(f"Failed to extract:                       {len(failed_extracts)}")
print()
print(f"Covenant sections with content:          {len(covenant_lengths)}")
if covenant_lengths:
    print(f"  Median length (lines):                 {statistics.median(covenant_lengths):.0f}")
    print(f"  Mean length (lines):                   {statistics.mean(covenant_lengths):.1f}")
    print(f"  Min / Max:                             {min(covenant_lengths)} / {max(covenant_lengths)}")
print()
print(f"Default sections with content:          {len(default_lengths)}")
if default_lengths:
    print(f"  Median length (lines):                 {statistics.median(default_lengths):.0f}")
    print(f"  Mean length (lines):                   {statistics.mean(default_lengths):.1f}")
    print(f"  Min / Max:                             {min(default_lengths)} / {max(default_lengths)}")

# Save to JSON
print(f"\nSaving to {OUTPUT_PATH}...")
with open(OUTPUT_PATH, 'w') as f:
    json.dump(covenant_texts, f, indent=2)

print(f"Done. Saved {len(covenant_texts)} contract records.")

