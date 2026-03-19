/*==============================================================================
  21_pooled_violation_regressions.do

  TABLE 2: Violation Regressions
  viol_confirmed_4q ~ tightness_pctile + controls

  Merge pooled Track B scores with Nini-Smith-Sufi (GNS) violation data
  via gvkey × year. LPM main specification; probit for robustness.

  Models:
    M1: Bivariate LPM
    M2: + credit bucket FE
    M3: + era FE
    M4: + credit + era + log(DealAmount)
    M5: Full LPM (+ expansion dummy)
    M6: Interaction LPM (tightness × credit bucket)
    M7: Probit (full model, marginal effects)

  Output: $P/output/table2_violation_regressions.txt
==============================================================================*/

clear all
set more off

* Path set in config.do

*===============================================================================
* STEP 1: Import pooled Track B scores
*===============================================================================

import delimited "$P/synthetic_data/pooled_trackB_deal_scores.csv", clear varnames(1)

di _n "=== Pooled sample loaded: " _N " deals ==="

* Clean gvkey to string (zero-padded 6 chars for GNS merge)
tostring gvkey, replace
replace gvkey = "0" * (6 - length(gvkey)) + gvkey if length(gvkey) < 6

rename year deal_year

* Keep essentials for merge
* Note: import delimited lowercases all variable names
keep packageid gvkey deal_year allindrawn dealamount credit_bucket era industry ///
     tightness_pctile standardization_jaccard_avg realized_n_covenants ///
     realized_is_covlite sample

tempfile pooled
save `pooled'

*===============================================================================
* STEP 2: Import GNS violation data
*===============================================================================

use "$P/Replication Code-20211083/viol_fyr_sample_post.dta", clear

di "GNS observations: " _N
di "GNS variables:"
describe, short

* Rename for merge
rename yr deal_year

* Collapse to gvkey × year (take max violation flag)
collapse (max) viol_confirmed_4q, by(gvkey deal_year)
di "GNS gvkey-year cells: " _N

tempfile gns
save `gns'

*===============================================================================
* STEP 3: Merge
*===============================================================================

use `pooled', clear

merge m:1 gvkey deal_year using `gns', keep(master match)
tab _merge
di "Matched: " r(N) " of " _N
drop _merge

* Keep only matched observations for violation analysis
keep if !missing(viol_confirmed_4q)
di _n "=== Analysis sample (merged with GNS): " _N " ==="

* Summary
tab viol_confirmed_4q
di "Violation rate: " %5.3f r(N) / _N

*===============================================================================
* STEP 4: Generate variables
*===============================================================================

* Log deal amount
gen ln_dealamt = ln(dealamount) if dealamount > 0 & !missing(dealamount)

* Expansion dummy
gen expansion = (sample != "original")

* Credit bucket dummies (IG omitted)
gen cb_BB  = (credit_bucket == "BB")
gen cb_B   = (credit_bucket == "B")
gen cb_CCC = (credit_bucket == "CCC")

* Interaction terms
gen tight_bb  = tightness_pctile * cb_BB
gen tight_b   = tightness_pctile * cb_B
gen tight_ccc = tightness_pctile * cb_CCC

* Era dummies
gen era_mid  = (era == "2005-2012")
gen era_post = (era == "Post-2012")

* Cov-lite indicator
gen covlite = (realized_n_covenants == 0 | realized_is_covlite == 1)

di _n "=== Variable summary ==="
summarize viol_confirmed_4q tightness_pctile, detail

* Violation rates by credit
table credit_bucket, stat(mean viol_confirmed_4q) stat(freq) nformat(%5.3f)

*===============================================================================
* STEP 5: LPM Regressions — Table 2
*===============================================================================

eststo clear

* M1: Bivariate
eststo M1: reg viol_confirmed_4q tightness_pctile, robust

* M2: + credit bucket FE
eststo M2: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC, robust

* M3: + era FE
eststo M3: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post, robust

* M4: Full model
eststo M4: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

* M5: + expansion dummy
eststo M5: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt expansion, robust

* M6: Interaction model
eststo M6: reg viol_confirmed_4q tightness_pctile tight_bb tight_b tight_ccc ///
    cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

*===============================================================================
* STEP 6: Probit (robustness)
*===============================================================================

* M7: Probit with marginal effects
eststo M7: probit viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust
* Note: marginal effects computed separately; main table reports probit coefficients

*===============================================================================
* STEP 7: Output
*===============================================================================

* Console display
esttab M1 M2 M3 M4 M5 M6 M7, ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 r2_p N, labels("R-squared" "Pseudo R-squared" "Observations") fmt(%9.3f %9.3f %9.0f)) ///
    title("Table 2: Violation Regressions — viol_confirmed_4q") ///
    mtitles("Bivariate" "+Credit" "+Era" "Full" "+Expansion" "Interactions" "Probit") ///
    label varwidth(25) ///
    note("Robust SE. LPM (M1-M6), Probit (M7). Track B specification.")

* Save to file
esttab M1 M2 M3 M4 M5 M6 M7 using "$P/output/table2_violation_regressions.txt", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 r2_p N, labels("R-squared" "Pseudo R-squared" "Observations") fmt(%9.3f %9.3f %9.0f)) ///
    title("Table 2: Violation Regressions — viol_confirmed_4q") ///
    mtitles("Bivariate" "+Credit" "+Era" "Full" "+Expansion" "Interactions" "Probit") ///
    label varwidth(25) ///
    note("Robust standard errors in parentheses." ///
         "LPM (Models 1-6), Probit coefficients (Model 7)." ///
         "IG is the omitted credit bucket. Pre-2005 is the omitted era." ///
         "Pooled sample merged with Nini-Smith-Sufi violation data via gvkey × year.")

esttab M1 M2 M3 M4 M5 M6 M7 using "$P/output/table2_violation_regressions.csv", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 r2_p N, fmt(%9.4f %9.4f %9.0f)) ///
    plain

di _n "=== Table 2 complete. Saved to $P/output/ ==="
