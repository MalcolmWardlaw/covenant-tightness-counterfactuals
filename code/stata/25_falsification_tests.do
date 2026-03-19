/*==============================================================================
  25_falsification_tests.do

  Falsification Tests for Tightness Score

  Test 1: Permutation test — shuffle tightness within credit bucket (100 iter)
  Test 2: Placebo — Jaccard standardization instead of tightness
  Test 3: Within-bucket spread variation (demeaned by credit bucket)

  Output: $P/output/table_falsification.txt
==============================================================================*/

clear all
set more off
set seed 20260314

* Path set in config.do

*===============================================================================
* STEP 1: Load and merge (same as 21)
*===============================================================================

import delimited "$P/synthetic_data/pooled_trackB_deal_scores.csv", clear varnames(1)

gen ln_spread = ln(allindrawn) if allindrawn > 0 & !missing(allindrawn)
gen ln_dealamt = ln(dealamount) if dealamount > 0 & !missing(dealamount)

gen cb_BB  = (credit_bucket == "BB")
gen cb_B   = (credit_bucket == "B")
gen cb_CCC = (credit_bucket == "CCC")
gen era_mid  = (era == "2005-2012")
gen era_post = (era == "Post-2012")

tostring gvkey, replace
replace gvkey = "0" * (6 - length(gvkey)) + gvkey if length(gvkey) < 6
rename year deal_year

tempfile base
save `base'

use "$P/Replication Code-20211083/viol_fyr_sample_post.dta", clear
rename yr deal_year
collapse (max) viol_confirmed_4q, by(gvkey deal_year)
tempfile gns
save `gns'

use `base', clear
merge m:1 gvkey deal_year using `gns', keep(master match) nogen
keep if !missing(viol_confirmed_4q)

di _n "=== Full falsification sample: " _N " ==="

* Save full sample for Tests 2-3
tempfile full_base
save `full_base'

*===============================================================================
* TEST 1: Permutation (100 iterations) — on N=909 main spec sample
*===============================================================================

* Restrict to original + expansion1 (main specification sample)
keep if sample == "original" | sample == "expansion1"
di _n "=== Permutation sample (main spec): " _N " ==="

* Reference regression on main spec sample
quietly reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust
local real_b = _b[tightness_pctile]
local real_t = _b[tightness_pctile] / _se[tightness_pctile]
di "Real coefficient: " %6.4f `real_b' "  t-stat: " %5.2f `real_t'

di _n "=========================================="
di "TEST 1: Permutation (100 iterations)"
di "=========================================="

* Use Stata's built-in permute command.
* permute shuffles tightness_pctile across observations within strata (credit_bucket),
* breaking the tightness-outcome mapping while preserving within-bucket distribution.
tempfile permfile
permute tightness_pctile coef=_b[tightness_pctile], reps(100) strata(credit_bucket) saving(`permfile', replace): ///
    reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt

* Extract permutation p-value from the permute output for later use in table note
* permute stores results in r()
local p_perm = r(p_twosided)[1,1]
di _n "Permutation p-value (two-sided): " %6.4f `p_perm'

*===============================================================================
* TEST 2: Placebo — Jaccard instead of tightness
*===============================================================================

di _n "=========================================="
di "TEST 2: Placebo — Jaccard standardization"
di "=========================================="

* Reload full sample for Tests 2-3
use `full_base', clear

eststo clear

* Real tightness
eststo F_real: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

* Placebo: Jaccard
eststo F_jaccard: reg viol_confirmed_4q standardization_jaccard_avg cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

* Both together (horse race)
eststo F_both: reg viol_confirmed_4q tightness_pctile standardization_jaccard_avg cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

*===============================================================================
* TEST 3: Within-bucket spread variation
*===============================================================================

di _n "=========================================="
di "TEST 3: Within-bucket spread variation"
di "=========================================="

bysort credit_bucket: egen mean_spread = mean(ln_spread)
gen ln_spread_dm = ln_spread - mean_spread

eststo W1: reg ln_spread_dm tightness_pctile era_mid era_post ln_dealamt, robust

*===============================================================================
* OUTPUT
*===============================================================================

esttab F_real F_jaccard F_both W1, ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Falsification Tests") ///
    mtitles("Tightness" "Jaccard" "Both" "Within-Bucket") ///
    label varwidth(25) ///
    note("Robust SE. Models 1-3: DV=violation. Model 4: DV=demeaned ln(spread)." ///
         "Permutation test (100 iter): p = `p_perm'")

esttab F_real F_jaccard F_both W1 using "$P/output/table_falsification.txt", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Falsification Tests") ///
    mtitles("Tightness" "Jaccard" "Both" "Within-Bucket") ///
    label varwidth(25) ///
    note("Robust standard errors in parentheses." ///
         "Models 1-3: DV = viol_confirmed_4q. Model 4: DV = demeaned ln(spread)." ///
         "Permutation test (100 iter, within-bucket shuffle): p = `p_perm'")

di _n "=== Falsification tests complete ==="
di "Permutation p-value: " %6.4f `p_perm'
