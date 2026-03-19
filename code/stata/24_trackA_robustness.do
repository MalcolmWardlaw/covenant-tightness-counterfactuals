/*==============================================================================
  24_trackA_robustness.do

  Track A Robustness: Replicates Tables 1 & 2 using the programmatic generator
  (Track A) scores instead of text-conditioned (Track B) scores.

  Now runs on the full pooled sample (N=1,909) using pooled_trackA_deal_scores.csv,
  with clean credit bucket labels (IG, BB, B, CCC — no "-like" suffix).

  Output: $P/output/tableA1_trackA_spread.txt
          $P/output/tableA2_trackA_violation.txt
==============================================================================*/

clear all
set more off

* Path set in config.do

*===============================================================================
* PART A: Track A Spread Regressions
*===============================================================================

import delimited "$P/synthetic_data/pooled_trackA_deal_scores.csv", clear varnames(1)

di _n "=== Track A pooled sample: " _N " deals ==="
tab credit_bucket

* Variables (all lowercase after import delimited)
gen ln_spread = ln(allindrawn) if allindrawn > 0 & !missing(allindrawn)
gen ln_dealamt = ln(dealamount) if dealamount > 0 & !missing(dealamount)

* Credit bucket dummies (IG omitted) — clean labels, no "-like" suffix
gen cb_BB  = (credit_bucket == "BB")
gen cb_B   = (credit_bucket == "B")
gen cb_CCC = (credit_bucket == "CCC")

* Interactions
gen tight_bb  = tightness_pctile * cb_BB
gen tight_b   = tightness_pctile * cb_B
gen tight_ccc = tightness_pctile * cb_CCC

* Era dummies
gen era_mid  = (era == "2005-2012")
gen era_post = (era == "Post-2012")

tempfile trackA
save `trackA'

* Spread regressions
eststo clear

eststo A_M1: reg ln_spread tightness_pctile, robust
eststo A_M4: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust
eststo A_M6: reg ln_spread tightness_pctile tight_bb tight_b tight_ccc ///
    cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

esttab A_M1 A_M4 A_M6, ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Track A Robustness: Spread Regressions (Pooled N=1909)") ///
    mtitles("Bivariate" "Full" "Interactions") ///
    label varwidth(20)

esttab A_M1 A_M4 A_M6 using "$P/output/tableA1_trackA_spread.txt", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Track A Robustness: Spread Regressions — ln(allindrawn)") ///
    mtitles("Bivariate" "Full" "Interactions") ///
    label varwidth(20) ///
    note("Programmatic generator (Track A). Pooled sample (N=1,909)." ///
         "Robust standard errors in parentheses.")

*===============================================================================
* PART B: Track A Violation Regressions
*===============================================================================

use `trackA', clear

* Prepare for GNS merge
tostring gvkey, replace
replace gvkey = "0" * (6 - length(gvkey)) + gvkey if length(gvkey) < 6

rename year deal_year

tempfile trackA_premerge
save `trackA_premerge'

* GNS data
use "$P/Replication Code-20211083/viol_fyr_sample_post.dta", clear
rename yr deal_year
collapse (max) viol_confirmed_4q, by(gvkey deal_year)
tempfile gns
save `gns'

use `trackA_premerge', clear
merge m:1 gvkey deal_year using `gns', keep(master match) nogen
keep if !missing(viol_confirmed_4q)

di _n "=== Track A violation sample: " _N " ==="
tab viol_confirmed_4q

eststo clear

eststo AV_M1: reg viol_confirmed_4q tightness_pctile, robust
eststo AV_M4: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust
eststo AV_M6: reg viol_confirmed_4q tightness_pctile tight_bb tight_b tight_ccc ///
    cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

esttab AV_M1 AV_M4 AV_M6, ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Track A Robustness: Violation Regressions (Pooled)") ///
    mtitles("Bivariate" "Full" "Interactions") ///
    label varwidth(20)

esttab AV_M1 AV_M4 AV_M6 using "$P/output/tableA2_trackA_violation.txt", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Track A Robustness: Violation Regressions — viol_confirmed_4q") ///
    mtitles("Bivariate" "Full" "Interactions") ///
    label varwidth(20) ///
    note("Programmatic generator (Track A). Pooled sample." ///
         "Robust standard errors in parentheses.")

di _n "=== Track A robustness complete ==="
