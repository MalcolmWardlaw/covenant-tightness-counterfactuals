"""
12_generate_counterfactuals.py

Text-conditioned counterfactual covenant generation.
Uses EDGAR corpus covenant sections to condition LLM generation.

Modes:
  --pilot   : Generate for 3 pilot deals only (for prompt testing)
  --full    : Generate for all 456 deals (production run)

Usage:
  python 12_generate_counterfactuals.py --pilot
  python 12_generate_counterfactuals.py --full
"""

import json
import argparse
import pandas as pd
import numpy as np
import time
import os
from pathlib import Path
from datetime import datetime

PROJ_DIR = Path(__file__).resolve().parent.parent
SYNTH_DIR = PROJ_DIR / "synthetic_data"
RAW_DIR = SYNTH_DIR / "text_generated_raw"
RAW_DIR.mkdir(exist_ok=True)


def load_data():
    """Load all required data files."""
    sample = pd.read_csv(SYNTH_DIR / "sample_500_deals.csv")
    sim_index = json.load(open(SYNTH_DIR / "similarity_index.json"))
    cov_texts = json.load(open(SYNTH_DIR / "covenant_texts.json"))
    return sample, sim_index, cov_texts


def build_prompt(deal_row, matches, cov_texts, n_full=5, n_summary=20):
    """
    Build the generation prompt for a single deal.

    Args:
        deal_row: pandas Series with deal characteristics
        matches: list of match dicts from similarity_index
        cov_texts: dict of covenant texts keyed by filepath
        n_full: number of full covenant sections to include
        n_summary: number of additional contracts to summarize
    """
    pid = int(deal_row["PackageID"])
    company = deal_row.get("Company", "Unknown")
    industry = deal_row.get("industry", "Unknown")
    year = int(deal_row.get("year", 0))
    era = deal_row.get("era", "Unknown")
    credit = deal_row.get("credit_bucket", "Unknown")
    spread = deal_row.get("AllInDrawn", 0)
    amount = deal_row.get("DealAmount", 0)
    amount_m = amount / 1e6 if amount > 1000 else amount  # handle if already in $M

    # Select contracts with covenant text, sorted by similarity
    valid_matches = [
        m for m in matches
        if m["filepath"] in cov_texts
        and cov_texts[m["filepath"]].get("covenant_text")
    ]

    if len(valid_matches) < 5:
        return None, f"Only {len(valid_matches)} valid matches (need ≥5)"

    full_contracts = valid_matches[:n_full]
    summary_contracts = valid_matches[n_full:n_full + n_summary]

    # Build the SYSTEM message
    system_msg = (
        "You are an expert in syndicated loan contract design with deep knowledge "
        "of covenant structures, restricted payments baskets, debt incurrence tests, "
        "and financial maintenance covenants. You will be shown the covenant sections "
        f"from {len(full_contracts)} actual loan agreements for borrowers similar to "
        "a target borrower. Your task is to generate 5 plausible alternative covenant "
        "packages for the target deal."
    )

    # Build CONTEXT — TARGET DEAL
    target_context = f"""CONTEXT — TARGET DEAL:
  Borrower: {company} ({industry})
  Deal: ${amount_m:.0f}M, {spread:.0f}bps over LIBOR
  Credit quality: {credit}
  Year: {year}
  Era: {era}
"""

    # Build CONTEXT — SIMILAR REAL CONTRACTS (full text)
    contract_sections = []
    for i, m in enumerate(full_contracts, 1):
        fp = m["filepath"]
        ct = cov_texts[fp]
        text = ct["covenant_text"]
        # Truncate very long sections to ~300 lines
        lines = text.split("\n")
        if len(lines) > 300:
            text = "\n".join(lines[:300]) + f"\n[... truncated, {len(lines)} total lines ...]"
        n_lines = ct.get("n_covenant_lines", len(lines))

        ta = m.get('total_amount', 0)
        ta_m = ta / 1e6 if ta > 100000 else ta  # convert raw dollars to $M
        contract_sections.append(
            f"--- CONTRACT {i}: {m['company']} ({m['year']}, "
            f"${ta_m:.0f}M) ---\n"
            f"[{n_lines} lines, covenant section]\n\n"
            f"{text}"
        )

    contracts_text = "\n\n".join(contract_sections)

    # Build summary of additional contracts
    summary_text = ""
    if summary_contracts:
        summary_lines = []
        for m in summary_contracts:
            fp = m["filepath"]
            ct = cov_texts[fp]
            n_lines = ct.get("n_covenant_lines", 0)
            s_ta = m.get('total_amount', 0)
            s_ta_m = s_ta / 1e6 if s_ta > 100000 else s_ta
            summary_lines.append(
                f"  - {m['company']} ({m['year']}, ${s_ta_m:.0f}M): "
                f"{n_lines} covenant lines"
            )
        summary_text = (
            f"\n\nADDITIONAL SIMILAR CONTRACTS (summary only, {len(summary_contracts)} contracts):\n"
            + "\n".join(summary_lines)
        )

    # Build TASK
    task = """TASK:
Generate 5 distinct, plausible covenant packages that could have been
negotiated for the target deal. Each package should:

1. Draw from the range of structures you see in the real contracts above
2. Vary meaningfully from each other — different combinations of covenants,
   different threshold levels, different non-financial restrictions
3. Span the restrictiveness spectrum from permissive (few covenants, loose
   thresholds, broad baskets) to restrictive (many covenants, tight thresholds,
   narrow exceptions)
4. Be economically plausible given the target borrower's characteristics

For EACH package, output in this EXACT JSON format:

```json
[
  {
    "package_label": "A",
    "restrictiveness": 1,
    "financial_covenants": [
      {"type": "Max Debt/EBITDA", "threshold": "4.50x", "test": "maintenance, quarterly"},
      {"type": "Min Interest Coverage", "threshold": "2.50x", "test": "maintenance, quarterly"}
    ],
    "negative_covenants": [
      {"provision": "Restricted Payments", "description": "up to $25M annually plus 50% of cumulative excess cash flow"},
      {"provision": "Debt Incurrence", "description": "permitted if pro forma leverage < 4.0x"}
    ],
    "affirmative_covenants": ["Financial reporting quarterly", "Maintain insurance"],
    "events_of_default": ["Cross-default at $10M threshold", "Change of control put at 101"],
    "total_financial_covenants": 2,
    "total_negative_provisions": 2,
    "key_feature": "Permissive package with standard two-covenant structure and broad baskets"
  },
  ...
]
```

IMPORTANT:
- Restrictiveness scale: 1=most permissive, 5=most restrictive
- Include one cov-lite package (0 financial covenants) if appropriate for this credit quality
- Financial covenant thresholds must be specific numbers, not ranges
- For each financial covenant, specify type (Max/Min + ratio name), threshold, and test type
- Output ONLY the JSON array, no other text
"""

    # Assemble full prompt
    user_msg = (
        f"{target_context}\n"
        f"CONTEXT — SIMILAR REAL CONTRACTS:\n"
        f"Below are the covenant sections from {len(full_contracts)} actual syndicated "
        f"loan agreements for borrowers in the same industry ({industry}), similar "
        f"credit quality, and similar era ({era}).\n\n"
        f"{contracts_text}"
        f"{summary_text}\n\n"
        f"{task}"
    )

    return {
        "system": system_msg,
        "user": user_msg,
        "metadata": {
            "PackageID": pid,
            "company": company,
            "n_full_contracts": len(full_contracts),
            "n_summary_contracts": len(summary_contracts),
            "prompt_chars": len(system_msg) + len(user_msg),
        }
    }, None


def estimate_tokens(prompt_dict):
    """Rough token estimate (~4 chars per token)."""
    total_chars = len(prompt_dict["system"]) + len(prompt_dict["user"])
    return total_chars // 4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true", help="Run on 3 pilot deals only")
    parser.add_argument("--full", action="store_true", help="Run on all 456 deals")
    parser.add_argument("--dry-run", action="store_true", help="Build prompts but don't call API")
    args = parser.parse_args()

    sample, sim_index, cov_texts = load_data()

    if args.pilot:
        # Three pilot deals: one IG, one BB, one B
        pilot_pids = [28345, 28013, 31593]
        deals = sample[sample["PackageID"].isin(pilot_pids)]
        print(f"PILOT MODE: {len(deals)} deals")
    elif args.full:
        deals = sample
        print(f"FULL MODE: {len(deals)} deals")
    else:
        print("Specify --pilot or --full")
        return

    prompts = []
    errors = []

    for _, deal in deals.iterrows():
        pid = str(int(deal["PackageID"]))
        matches = sim_index.get(pid, [])

        prompt, err = build_prompt(deal, matches, cov_texts)
        if err:
            errors.append({"PackageID": pid, "error": err})
            continue

        tokens = estimate_tokens(prompt)
        prompts.append({
            "prompt": prompt,
            "pid": pid,
            "tokens": tokens,
        })

    print(f"\nBuilt {len(prompts)} prompts, {len(errors)} errors")

    # Token statistics
    if prompts:
        token_counts = [p["tokens"] for p in prompts]
        print(f"Token estimates: min={min(token_counts)}, median={np.median(token_counts):.0f}, "
              f"max={max(token_counts)}, total={sum(token_counts)}")

    if errors:
        print(f"\nErrors:")
        for e in errors:
            print(f"  PackageID {e['PackageID']}: {e['error']}")

    if args.dry_run or not (args.pilot or args.full):
        # Save prompts for inspection
        for p in prompts:
            outpath = RAW_DIR / f"prompt_{p['pid']}.json"
            with open(outpath, "w") as f:
                json.dump(p["prompt"], f, indent=2)
            print(f"  Saved prompt: {outpath} ({p['tokens']} tokens)")
        return

    # ── API Generation Loop ──────────────────────────────────────────────
    try:
        import anthropic
    except ImportError:
        print("ERROR: anthropic package not installed. Run: pip install anthropic")
        return

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("ERROR: ANTHROPIC_API_KEY not set.")
        return

    client = anthropic.Anthropic(api_key=api_key)
    model = "claude-sonnet-4-20250514"
    max_retries = 3

    results_dir = RAW_DIR
    results_dir.mkdir(exist_ok=True)

    completed = 0
    failed = []
    total_input_tokens = 0
    total_output_tokens = 0

    print(f"\n{'='*60}")
    print(f"GENERATING COUNTERFACTUALS: {len(prompts)} deals")
    print(f"Model: {model}")
    print(f"{'='*60}\n")

    for i, p in enumerate(prompts):
        pid = p["pid"]
        prompt = p["prompt"]

        # Check if already generated
        outpath = results_dir / f"response_{pid}.json"
        if outpath.exists():
            print(f"  [{i+1}/{len(prompts)}] PackageID {pid}: already exists, skipping")
            completed += 1
            continue

        # Save prompt for reference
        prompt_path = results_dir / f"prompt_{pid}.json"
        with open(prompt_path, "w") as f:
            json.dump(prompt, f, indent=2)

        for attempt in range(max_retries):
            try:
                print(f"  [{i+1}/{len(prompts)}] PackageID {pid} "
                      f"({prompt['metadata']['company']}): calling API "
                      f"(attempt {attempt+1})...", end=" ", flush=True)

                response = client.messages.create(
                    model=model,
                    max_tokens=8192,
                    temperature=0.9,
                    system=prompt["system"],
                    messages=[{"role": "user", "content": prompt["user"]}],
                )

                # Extract response text
                response_text = response.content[0].text
                input_tok = response.usage.input_tokens
                output_tok = response.usage.output_tokens
                total_input_tokens += input_tok
                total_output_tokens += output_tok

                # Try to parse JSON from response
                # Strip markdown code fences if present
                clean = response_text.strip()
                if clean.startswith("```"):
                    # Remove opening fence
                    first_newline = clean.index("\n")
                    clean = clean[first_newline+1:]
                if clean.endswith("```"):
                    clean = clean[:-3].strip()

                try:
                    parsed = json.loads(clean)
                    parse_ok = True
                except json.JSONDecodeError:
                    parsed = None
                    parse_ok = False

                # Save result
                result = {
                    "PackageID": pid,
                    "company": prompt["metadata"]["company"],
                    "model": model,
                    "input_tokens": input_tok,
                    "output_tokens": output_tok,
                    "parse_ok": parse_ok,
                    "n_packages": len(parsed) if parsed else 0,
                    "raw_response": response_text,
                    "parsed": parsed,
                    "timestamp": datetime.now().isoformat(),
                }

                with open(outpath, "w") as f:
                    json.dump(result, f, indent=2)

                print(f"OK ({input_tok}+{output_tok} tokens, "
                      f"{result['n_packages']} packages, "
                      f"parse={'ok' if parse_ok else 'FAIL'})")
                completed += 1
                break  # success

            except anthropic.RateLimitError:
                wait = 30 * (attempt + 1)
                print(f"rate limited, waiting {wait}s...")
                time.sleep(wait)

            except anthropic.APIError as e:
                print(f"API error: {e}")
                if attempt == max_retries - 1:
                    failed.append({"PackageID": pid, "error": str(e)})

            except Exception as e:
                print(f"error: {e}")
                if attempt == max_retries - 1:
                    failed.append({"PackageID": pid, "error": str(e)})

        # Small delay between calls
        if i < len(prompts) - 1:
            time.sleep(1)

        # Periodic checkpoint
        if (i + 1) % 50 == 0:
            print(f"\n  --- Checkpoint: {completed}/{i+1} done, "
                  f"{total_input_tokens}+{total_output_tokens} tokens ---\n")

    # ── Summary ──────────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"GENERATION COMPLETE")
    print(f"{'='*60}")
    print(f"  Completed: {completed}/{len(prompts)}")
    print(f"  Failed: {len(failed)}")
    print(f"  Total tokens: {total_input_tokens:,} input + {total_output_tokens:,} output")

    # Estimate cost (Sonnet pricing: $3/M input, $15/M output)
    cost_in = total_input_tokens * 3 / 1e6
    cost_out = total_output_tokens * 15 / 1e6
    print(f"  Estimated cost: ${cost_in + cost_out:.2f} "
          f"(${cost_in:.2f} input + ${cost_out:.2f} output)")

    if failed:
        print(f"\n  Failed deals:")
        for f_item in failed:
            print(f"    PackageID {f_item['PackageID']}: {f_item['error']}")

    print(f"\n  Results saved to: {results_dir}")


if __name__ == "__main__":
    main()
