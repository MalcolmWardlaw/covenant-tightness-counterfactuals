/*==============================================================================
  20_pooled_spread_regressions.do

  TABLE 1: Spread Regressions
  ln(AllInDrawn) ~ tightness_pctile + controls

  Pooled sample: original (456) + expansion1 (453) = N=909 (849 with spreads)
  Track B (text-conditioned) main specification.

  Models:
    M1: Bivariate
    M2: + credit bucket FE
    M3: + era FE
    M4: + credit + era + log(DealAmount)
    M5: + expansion dummy (sample comparability test)
    M6: Interaction model (tightness × credit bucket)

  Output: $P/output/table1_spread_regressions.txt
==============================================================================*/

clear all
set more off

* Path set in config.do
capture mkdir "$P/output"

*===============================================================================
* STEP 1: Import pooled Track B scores
*===============================================================================

import delimited "$P/synthetic_data/pooled_trackB_deal_scores.csv", clear varnames(1)

di _n "=== Pooled sample loaded ==="
di "N = " _N
tab sample

* Dependent variable: log spread
* Note: import delimited lowercases all variable names
gen ln_spread = ln(allindrawn) if allindrawn > 0 & !missing(allindrawn)
count if missing(ln_spread)
di "Missing spreads: " r(N)

* log deal amount
gen ln_dealamt = ln(dealamount) if dealamount > 0 & !missing(dealamount)

* Expansion dummy
gen expansion = (sample != "original")

* Credit bucket dummies (IG is omitted category)
gen cb_BB  = (credit_bucket == "BB")
gen cb_B   = (credit_bucket == "B")
gen cb_CCC = (credit_bucket == "CCC")

* Interaction terms: tightness × credit bucket
gen tight_bb  = tightness_pctile * cb_BB
gen tight_b   = tightness_pctile * cb_B
gen tight_ccc = tightness_pctile * cb_CCC

* Era dummies
gen era_mid  = (era == "2005-2012")
gen era_post = (era == "Post-2012")

* Industry dummies (for later use)
encode industry, gen(industry_fe)

* Cov-lite indicator
gen covlite = (realized_n_covenants == 0 | realized_is_covlite == 1)

di _n "=== Variable summary ==="
summarize ln_spread tightness_pctile standardization_jaccard_avg ln_dealamt covlite, detail

*===============================================================================
* STEP 2: Regressions — Table 1
*===============================================================================

* Store estimates
eststo clear

* M1: Bivariate
eststo M1: reg ln_spread tightness_pctile, robust

* M2: + credit bucket FE
eststo M2: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC, robust

* M3: + era FE
eststo M3: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC era_mid era_post, robust

* M4: Full model (credit + era + size)
eststo M4: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

* M5: + expansion dummy (sample comparability test)
eststo M5: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt expansion, robust

* M6: Interaction model (tightness × credit bucket)
eststo M6: reg ln_spread tightness_pctile tight_bb tight_b tight_ccc ///
    cb_BB cb_B cb_CCC era_mid era_post ln_dealamt, robust

*===============================================================================
* STEP 3: Output table
*===============================================================================

* Console display
esttab M1 M2 M3 M4 M5 M6, ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 r2_a N, labels("R-squared" "Adj. R-squared" "Observations") fmt(%9.3f %9.3f %9.0f)) ///
    title("Table 1: Spread Regressions — ln(AllInDrawn)") ///
    mtitles("Bivariate" "+Credit" "+Era" "Full" "+Expansion" "Interactions") ///
    label varwidth(25) ///
    note("Robust standard errors in parentheses. Track B (text-conditioned) specification.")

* Save to file
esttab M1 M2 M3 M4 M5 M6 using "$P/output/table1_spread_regressions.txt", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 r2_a N, labels("R-squared" "Adj. R-squared" "Observations") fmt(%9.3f %9.3f %9.0f)) ///
    title("Table 1: Spread Regressions — ln(AllInDrawn)") ///
    mtitles("Bivariate" "+Credit" "+Era" "Full" "+Expansion" "Interactions") ///
    label varwidth(25) ///
    note("Robust standard errors in parentheses. Track B (text-conditioned) specification." ///
         "IG is the omitted credit bucket. Pre-2005 is the omitted era." ///
         "Pooled sample: original (456) + expansion1 (453) deals.")

* Also save as CSV for programmatic access
esttab M1 M2 M3 M4 M5 M6 using "$P/output/table1_spread_regressions.csv", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 r2_a N, fmt(%9.4f %9.4f %9.0f)) ///
    plain

di _n "=== Table 1 complete. Saved to $P/output/ ==="
