# Alternative Path: Text-Conditioned Counterfactual Covenant Generation

## Objective

Replace the programmatic covenant generator (which draws from hand-calibrated distributions of 10 DealScan financial covenant types) with an LLM-based generator conditioned on **actual loan contract text** from the Ganglmair–Wardlaw EDGAR corpus of ~14,500 syndicated loan agreements.

For each of the 456 sample deals, the LLM reads the covenant sections of 20–50 similar real contracts and generates 25 plausible alternative covenant packages that live in the **full contract space** — including non-financial covenants, negative covenants, restricted payments provisions, debt incurrence tests, asset sale provisions, and cross-default clauses that DealScan does not capture.

## Why This Is Better

The programmatic generator is constrained to the 10 financial covenant types that DealScan tracks. Real loan contracts have covenant sections that run 400+ lines with 60+ structural breakpoints. The difference between a restrictive and a permissive contract is not just "Debt/EBITDA ≤ 3.5x vs. 4.0x" — it's the structure of restricted payments baskets, the tightness of debt incurrence tests, whether there's an equity cure, whether change-of-control provisions have a put at par or a make-whole, etc.

Conditioning on real text means:
- Counterfactuals span the actual contract space, not the DealScan-projected subspace
- The paper directly addresses the known DealScan incompleteness critique
- The 108 sample deals with EDGAR matches provide a built-in validation set (compare LLM-generated alternatives to the deal's own actual contract)
- The AI reviewers see sophisticated use of unstructured data, not just programmatic simulation

## Data Inputs

### EDGAR Contract Corpus
- **Location:** `Ganglmair and Wardlaw - Loan Text Master Data/`
- **`publicly_filed_contracts.zip`** — 1.3 GB zip containing the full text of ~14,500 loan contracts as `.txt` files. The zip stays in memory; individual contracts are accessed by their filepath key.
- **`main_control_file.json`** — 23 MB JSON dict keyed by filepath. Each entry contains:
  - `company`, `year`, `month`, `day` — borrower and date
  - `packageid` — DealScan link (all 14,526 entries have this)
  - `gvkey` — Compustat link (14,080 entries)
  - `total_amount`, `deal_purpose`, `num_banks`, `number_of_facilities`
  - `all_in_drawn_spreads`, `maturities_in_months`, `loan_types`
  - `rated`, `junk`, `assets`, `firm_age_in_years`, `financing_hhi`
  - `covenant_section` — dict mapping section number → `{top_line, bottom_line}` (12,149 contracts have this)
  - `default_section` — same structure (12,024 contracts)
  - `facility_info` — list of facility-level details
- **`breakpoint_file.json`** — 71 MB JSON dict keyed by filepath. Each entry contains:
  - `covenant_section` → dict mapping section number → `{breakpoints: [{line, depth}, ...]}`
  - `default_section` → same structure
  - Breakpoints encode the hierarchical agenda structure (nesting depth 1–7, median max depth 3–4)

### Sample Deals
- **`sample_500_deals.csv`** — 456 deals with PackageID, gvkey, industry, credit_bucket, era, DealAmount, AllInDrawn, etc.

## Pipeline

### Step 1: Build Similarity Index (~1 hour)

For each of the 456 sample deals, find the 20–50 most similar contracts in the EDGAR corpus.

**Script:** `10_build_similarity_index.py`

**Similarity matching criteria** (in priority order):
1. **Industry** — same 2-digit SIC (required match)
2. **Era** — same era bucket: Pre-2005, 2005–2012, Post-2012 (required match)
3. **Credit quality** — same credit bucket or adjacent (IG-like ↔ BB-like, BB-like ↔ B-like, etc.)
4. **Deal size** — within 0.5× to 2.0× of target deal amount
5. **Loan type** — prefer same type (revolver, term loan)
6. **Secured status** — prefer same

**Algorithm:**
1. Load `main_control_file.json` into a pandas DataFrame (14,526 rows)
2. For each of 456 sample deals:
   a. Filter EDGAR corpus to same 2-digit SIC and era → candidate set
   b. Score candidates on credit proximity (0/1/2 bucket distance), log-size distance, type match, secured match
   c. Rank by composite score, take top 50 (or all available if <50)
   d. Require that selected contracts have `covenant_section` defined (non-null)
3. Record for each sample deal: list of matched EDGAR filepaths and their similarity scores

**Output:** `similarity_index.json` — dict keyed by PackageID → list of {filepath, similarity_score, year, company, total_amount, credit_proxy}

**Expected yield:** Most deals should match 20–50 contracts. Thin cells will be deals in unusual industries (mining, telecom) in early eras.

**Explicit fallback rules for thin cells:**
1. If < 10 matches at 2-digit SIC + same era → relax to 1-digit SIC, keep era
2. If still < 10 → drop era constraint, keep 2-digit SIC
3. If still < 10 → relax both to 1-digit SIC + adjacent era (±1 bucket)
4. If still < 10 → use all available contracts at 1-digit SIC (flag deal as "thin-cell" in output)
5. **Minimum 5 contracts required.** If fewer than 5 after all relaxations, exclude deal from text-conditioned generation and fall back to programmatic generator for that deal.

### Step 2: Extract Covenant Section Text (~30 minutes)

For each matched contract, extract the raw text of the covenant section.

**Script:** `11_extract_covenant_text.py`

**Algorithm:**
1. Load `publicly_filed_contracts.zip` into memory as a `ZipFile` object (the user reports this is fast)
2. Load `main_control_file.json` for the line-number boundaries
3. Load `breakpoint_file.json` for the agenda structure
4. For each contract filepath in the similarity index:
   a. Read the text file from the zip
   b. Split into lines
   c. Extract lines `top_line` through `bottom_line` for each covenant section
   d. Extract lines for `default_section` (events of default provide additional context on covenant enforcement)
   e. Optionally annotate with breakpoint structure (indent levels, section boundaries)
5. Store extracted text in a dict keyed by filepath

**Note on financial covenant coverage:** A 500-contract validation confirmed that ~90% of contracts with covenant sections contain financial ratio language within the identified `covenant_section` boundaries. The remaining ~10% are genuinely covenant-lite or ratio-free (large IG borrowers, small single-lender deals). Full-document scans of contracts lacking ratio language found no evidence of misidentified financial covenant articles. The section boundaries are reliable.

**Output:** `covenant_texts.json` — dict keyed by filepath → {covenant_text: str, default_text: str, n_lines: int, n_breakpoints: int, max_depth: int, sections: [{label, start_line, end_line, depth}]}

**Note on size:** 50 contracts × 400 lines average = 20,000 lines per deal. At ~80 chars/line, that's ~1.6 MB of text per deal. This fits comfortably in the context window of Claude/GPT-4 class models (the covenant sections, not all 50 at once — see Step 3 prompt design).

### Step 3: Design the Generation Prompt (~3 hours, iterative)

This is the hardest part. The prompt must:
- Ground the LLM in what real covenant packages look like for deals like the target
- Ask it to generate **variation**, not just copy one contract
- Produce structured output that can be parsed programmatically
- Cover financial covenants WITH thresholds, plus non-financial covenants with enough specificity to compute a tightness/complexity score

**Script:** `12_generate_counterfactuals.py`

**Prompt architecture (per deal):**

```
SYSTEM: You are an expert in syndicated loan contract design. You will be shown
the covenant sections from {N} actual loan agreements for borrowers similar to
a target borrower. Your task is to generate 25 plausible alternative covenant
packages for the target deal.

CONTEXT — TARGET DEAL:
  Borrower: {company} ({industry}, {sic})
  Deal: ${amount}M {loan_type}, {maturity} months, {secured_str}
  Spread: {spread}bps over LIBOR/SOFR
  Credit quality: {credit_bucket}
  Year: {year}
  Lenders: {n_lenders}
  Purpose: {deal_purpose}

CONTEXT — SIMILAR REAL CONTRACTS:
Below are the covenant sections from {N} actual syndicated loan agreements for
borrowers in the same industry ({sic_desc}), similar credit quality, and similar
era ({era}). These represent the actual range of covenant structures that lenders
and borrowers negotiated for deals like the target.

--- CONTRACT 1: {company_1} ({year_1}, ${amount_1}M, {spread_1}bps) ---
{covenant_text_1}

--- CONTRACT 2: {company_2} ({year_2}, ${amount_2}M, {spread_2}bps) ---
{covenant_text_2}

[... up to CONTRACT N ...]

TASK:
Generate 25 distinct, plausible covenant packages that could have been
negotiated for the target deal. Each package should:

1. Draw from the range of structures you see in the real contracts above
2. Vary meaningfully from each other — different combinations of covenants,
   different threshold levels, different non-financial restrictions
3. Span the restrictiveness spectrum from permissive (few covenants, loose
   thresholds, broad baskets) to restrictive (many covenants, tight thresholds,
   narrow exceptions)
4. Be economically plausible given the target borrower's characteristics

For EACH package, output in this exact format:

## Package [A-Y]
**Restrictiveness: [1-5]** (1=most permissive, 5=most restrictive)

### Financial Covenants
- [Type]: [threshold] ([maintenance/incurrence])
  (e.g., "Max Debt/EBITDA: 4.50x (maintenance, tested quarterly)")

### Negative Covenants
- [Brief description of each restriction and its key parameters]
  (e.g., "Restricted Payments: up to $25M annually plus 50% of cumulative
  excess cash flow; no dividend if leverage > 3.5x")

### Affirmative Covenants
- [Brief description of notable affirmative covenants beyond standard]

### Events of Default
- [List any non-standard default triggers]

### Summary
- Total financial covenants: [N]
- Total negative covenant provisions: [N]
- Key distinguishing feature: [1 sentence]
```

**Context window management:**
- A single deal's prompt with 50 contracts × 400 lines = ~1.6M characters. This exceeds most context windows.
- **Solution:** Include 5–10 full covenant sections (the closest matches) plus summary statistics for the remaining 40–45 (covenant count, types present, section length, key threshold ranges). This keeps the prompt under 100K tokens.
- Alternatively, use a two-stage approach: (1) Summarize all 50 contracts into a "covenant landscape" description, (2) Generate packages conditioned on the landscape + 5 full examples.

**Prompt iteration plan:**
1. Test on 3 deals (one IG, one BB, one B/CCC) with 5 full contract contexts
2. Expert review: Do the generated packages look like things a real lender would propose?
3. Adjust: More/fewer real contracts in context? More/less specific output format? Do non-financial covenants add value or just noise?
4. Test again on 5 more deals
5. Finalize prompt

### Step 4: Run Full Generation (~4 hours, can run overnight)

**Script:** `12_generate_counterfactuals.py` (same script, production mode)

**API configuration:**
- Model: Claude 3.5 Sonnet or GPT-4o (fastest with adequate quality for structured output)
- Temperature: 0.8–1.0 (need diversity across 25 packages)
- Max output tokens: ~4000 per package × 25 = ~100K (may need to batch 5 packages per call)
- Rate limiting: respect API limits, implement retry with exponential backoff
- **Cost estimate:** 456 deals × ~150K input tokens × ~25K output tokens ≈ 70M input + 11M output tokens. At Sonnet pricing (~$3/$15 per M tokens): ~$375. At GPT-4o pricing: similar.

**Batching strategy:**
- Generate 5 packages per API call (A–E, F–J, K–O, P–T, U–Y) = 5 calls per deal
- Total: 456 × 5 = 2,280 API calls
- At ~30 sec/call with parallel requests: ~4 hours with 5 concurrent requests

**Error handling:**
- Parse each response immediately; retry on parse failure (malformed output)
- Log raw responses for debugging
- Save intermediate results every 50 deals

### Step 5: Parse and Validate Output (~2 hours)

**Script:** `13_parse_and_validate.py`

**Parsing:**
1. Extract structured fields from each generated package:
   - Financial covenants: list of (type, threshold, maintenance/incurrence)
   - Negative covenants: count and brief descriptions
   - Restrictiveness score (LLM-assigned)
   - Total provisions count
2. Handle parse failures: flag and log; exclude from analysis or re-generate

**Validation checks:**
1. **Coverage:** Do all 456 deals have 25 packages? Flag incomplete deals.
2. **Diversity:** Pairwise Jaccard similarity within each deal's 25 packages (target ≤ 0.30 for financial covenants)
3. **Restrictiveness spread:** Do packages span 1–5 within each deal?
4. **Calibration against DealScan:** Compare generated financial covenant type frequencies to DealScan population rates
5. **Calibration against EDGAR:** For the 108 deals with EDGAR matches, compare generated covenant section characteristics (provision count, covenant types) to the actual contract
6. **Threshold plausibility:** Are Debt/EBITDA thresholds in the 2–6x range? Are interest coverage thresholds in 1.5–5x? Flag implausible values.

**Output files (all to `Synthetic_Data/`):**

| File | Description |
|---|---|
| `text_generated_packages_25.csv` | Wide format, one row per deal × package. Financial covenants + counts. |
| `text_generated_covenants_long.csv` | Long format, one row per covenant (financial only, for comparability) |
| `text_generated_provisions_long.csv` | Long format, one row per provision (financial + non-financial) |
| `text_generated_raw/` | Directory of raw LLM responses, one JSON per deal |
| `TEXT_GENERATION_REPORT.md` | Validation report: coverage, diversity, calibration, edge cases |

## Scoring

Once text-conditioned packages are generated, the same scoring logic from `STEP1_SCORING_PROMPT.md` applies — compute tightness percentile, complexity gap, and standardization index by comparing the realized DealScan package to the text-conditioned synthetic distribution.

The key difference: the standardization index now captures similarity to the modal **full** covenant package (including non-financial provisions), not just the DealScan financial covenant subset.

## Timeline

| Task | Time | Can parallelize? |
|---|---|---|
| Step 1: Similarity index | 1 hr | Independent |
| Step 2: Extract covenant text | 30 min | Depends on Step 1 |
| Step 3: Prompt design + testing | 3–4 hrs | Depends on Step 2 |
| Step 4: Full generation | 4 hrs | Depends on Step 3; can run overnight |
| Step 5: Parse + validate | 2 hrs | Depends on Step 4 |
| **Total** | **~11 hrs** | Steps 1–2 today, Step 3 tonight, Step 4 overnight, Step 5 tomorrow AM |

## Risk Mitigation

- **If LLM output quality is poor:** Fall back to the programmatic 25-package generator (already done). Use text-conditioned generation as a robustness check only.
- **If API costs are too high:** Reduce to 10 packages per deal (1,140 calls) or subsample to 200 deals.
- **If parsing is too noisy:** Restrict analysis to financial covenants only (which have structured output), dropping non-financial provisions. This still gives you the EDGAR-context advantage over pure DealScan calibration.
- **The programmatic generator is already done.** This path is purely additive. If it works, it's the main specification. If it doesn't, you lose a day and still have a paper.

## Key Decision Points

1. **After Step 3 (prompt testing on 8 deals):** Are generated packages plausible? Do non-financial covenants add meaningful variation? → Decide whether to proceed to full generation.
2. **After Step 5 (validation):** Does the text-conditioned generation calibrate better than the programmatic generator? → Decide which is the main specification.
