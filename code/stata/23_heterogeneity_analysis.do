/*==============================================================================
  23_heterogeneity_analysis.do

  TABLE 3: Heterogeneity Analysis
  Subsample regressions testing whether the tightness-outcome relationship
  varies by:
    Panel A: Pre-GFC vs Post-GFC (2008 cutoff)
    Panel B: Secured vs Unsecured
    Panel C: Deal purpose (Corporate Purposes vs Refinancing vs Other)

  Both spread and violation regressions for each subsample.
  Full model specification (credit + era + size controls).

  Output: $P/output/table3_heterogeneity.txt
==============================================================================*/

clear all
set more off

* Path set in config.do

*===============================================================================
* STEP 1: Import pooled Track B scores with full deal characteristics
*===============================================================================

import delimited "$P/synthetic_data/pooled_trackB_deal_scores.csv", clear varnames(1)

di _n "=== Pooled sample: " _N " deals ==="

* Generate analysis variables
gen ln_spread = ln(allindrawn) if allindrawn > 0 & !missing(allindrawn)
gen ln_dealamt = ln(dealamount) if dealamount > 0 & !missing(dealamount)

* Credit bucket dummies (IG omitted)
gen cb_BB  = (credit_bucket == "BB")
gen cb_B   = (credit_bucket == "B")
gen cb_CCC = (credit_bucket == "CCC")

* Era dummies
gen era_mid  = (era == "2005-2012")
gen era_post = (era == "Post-2012")

* GFC split
gen post_gfc = (year >= 2008)
label var post_gfc "Post-GFC (2008+)"

* Secured indicator — need to re-derive from DealScan
* The pooled CSV doesn't have secured; we need to merge it
* For now, proxy from the deal-level files
preserve
    import delimited "$P/synthetic_data/sample_500_deals.csv", clear varnames(1)
    capture confirm variable secured_str
    if _rc == 0 {
        keep packageid secured_str
        rename packageid packageid
        gen secured = (secured_str == "Secured")
        drop secured_str
        tempfile sec1
        save `sec1'
    }
restore

capture merge 1:1 packageid using `sec1', keep(master match) nogen

* If secured not available from original sample, try expansion
capture confirm variable secured
if _rc != 0 {
    gen secured = .
    di "WARNING: secured variable not available. Skipping Panel B."
}

* Deal purpose categories
* Import deal purpose from the deal files
preserve
    import delimited "$P/synthetic_data/sample_500_deals.csv", clear varnames(1)
    capture confirm variable dealpurpose
    if _rc == 0 {
        keep packageid dealpurpose
        rename packageid packageid
        tempfile purp1
        save `purp1'
    }
restore

capture merge 1:1 packageid using `purp1', keep(master match) nogen

capture confirm variable dealpurpose
if _rc == 0 {
    gen purpose_corp = (strpos(lower(dealpurpose), "corp") > 0)
    gen purpose_refi = (strpos(lower(dealpurpose), "refi") > 0 | strpos(lower(dealpurpose), "debt rep") > 0)
    gen purpose_other = (purpose_corp == 0 & purpose_refi == 0)
}
else {
    gen purpose_corp = .
    gen purpose_refi = .
    gen purpose_other = .
    di "WARNING: dealpurpose not available."
}

* Save analysis dataset
tempfile analysis
save `analysis'

*===============================================================================
* STEP 2: Merge GNS violations
*===============================================================================

* GNS data
use "$P/Replication Code-20211083/viol_fyr_sample_post.dta", clear
rename yr deal_year
collapse (max) viol_confirmed_4q, by(gvkey deal_year)
tempfile gns
save `gns'

use `analysis', clear
rename year deal_year
tostring gvkey, replace
replace gvkey = "0" * (6 - length(gvkey)) + gvkey if length(gvkey) < 6
merge m:1 gvkey deal_year using `gns', keep(master match) nogen

di "Violation matches: "
count if !missing(viol_confirmed_4q)

save `analysis', replace

*===============================================================================
* STEP 3: Panel A — Pre-GFC vs Post-GFC
*===============================================================================

di _n "=========================================="
di "PANEL A: Pre-GFC vs Post-GFC"
di "=========================================="

eststo clear

* Pre-GFC spread
eststo A1_pre: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC ln_dealamt ///
    if post_gfc == 0, robust
local n_pre_sp = e(N)

* Post-GFC spread
eststo A1_post: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC ln_dealamt ///
    if post_gfc == 1, robust
local n_post_sp = e(N)

* Pre-GFC violation
eststo A2_pre: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC ln_dealamt ///
    if post_gfc == 0 & !missing(viol_confirmed_4q), robust
local n_pre_vi = e(N)

* Post-GFC violation
eststo A2_post: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC ln_dealamt ///
    if post_gfc == 1 & !missing(viol_confirmed_4q), robust
local n_post_vi = e(N)

esttab A1_pre A1_post A2_pre A2_post, ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Panel A: Pre-GFC vs Post-GFC") ///
    mtitles("Spread:Pre" "Spread:Post" "Viol:Pre" "Viol:Post") ///
    label varwidth(20)

esttab A1_pre A1_post A2_pre A2_post using "$P/output/table3a_gfc_split.txt", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Panel A: Pre-GFC vs Post-GFC") ///
    mtitles("Spread:Pre" "Spread:Post" "Viol:Pre" "Viol:Post") ///
    label varwidth(20) ///
    note("Pre-GFC: deals originated before 2008. Post-GFC: 2008 onwards." ///
         "Controls: credit bucket FE, ln(dealamount).")

*===============================================================================
* STEP 4: Panel B — Secured vs Unsecured (if available)
*===============================================================================

capture confirm variable secured
if _rc == 0 & !missing(secured[1]) {

di _n "=========================================="
di "PANEL B: Secured vs Unsecured"
di "=========================================="

eststo clear

* Secured spread
eststo B1_sec: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt ///
    if secured == 1, robust

* Unsecured spread
eststo B1_unsec: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt ///
    if secured == 0, robust

* Secured violation
eststo B2_sec: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt ///
    if secured == 1 & !missing(viol_confirmed_4q), robust

* Unsecured violation
eststo B2_unsec: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt ///
    if secured == 0 & !missing(viol_confirmed_4q), robust

esttab B1_sec B1_unsec B2_sec B2_unsec, ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Panel B: Secured vs Unsecured") ///
    mtitles("Spread:Sec" "Spread:Unsec" "Viol:Sec" "Viol:Unsec") ///
    label varwidth(20)

esttab B1_sec B1_unsec B2_sec B2_unsec using "$P/output/table3b_secured_split.txt", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Panel B: Secured vs Unsecured") ///
    mtitles("Spread:Sec" "Spread:Unsec" "Viol:Sec" "Viol:Unsec") ///
    label varwidth(20)
}
else {
    di "Skipping Panel B — secured variable not available in pooled CSV."
    di "YOLO QUESTION: Need to add secured indicator to pooled pipeline."
}

*===============================================================================
* STEP 5: Panel C — Deal Purpose (if available)
*===============================================================================

capture {
    count if purpose_corp == 1
    local n_corp = r(N)
}
if _rc == 0 & `n_corp' > 0 {

di _n "=========================================="
di "PANEL C: Deal Purpose"
di "=========================================="

eststo clear

* Corporate purpose spread
eststo C1_corp: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt ///
    if purpose_corp == 1, robust

* Refinancing spread
eststo C1_refi: reg ln_spread tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt ///
    if purpose_refi == 1, robust

* Corporate purpose violation
eststo C2_corp: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt ///
    if purpose_corp == 1 & !missing(viol_confirmed_4q), robust

* Refinancing violation
eststo C2_refi: reg viol_confirmed_4q tightness_pctile cb_BB cb_B cb_CCC era_mid era_post ln_dealamt ///
    if purpose_refi == 1 & !missing(viol_confirmed_4q), robust

esttab C1_corp C1_refi C2_corp C2_refi, ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Panel C: Deal Purpose") ///
    mtitles("Spread:Corp" "Spread:Refi" "Viol:Corp" "Viol:Refi") ///
    label varwidth(20)

esttab C1_corp C1_refi C2_corp C2_refi using "$P/output/table3c_purpose_split.txt", replace ///
    se star(* 0.10 ** 0.05 *** 0.01) ///
    stats(r2 N, labels("R-squared" "N") fmt(%9.3f %9.0f)) ///
    title("Panel C: Deal Purpose") ///
    mtitles("Spread:Corp" "Spread:Refi" "Viol:Corp" "Viol:Refi") ///
    label varwidth(20)
}
else {
    di "Skipping Panel C — dealpurpose not available in pooled CSV."
    di "YOLO QUESTION: Need to add DealPurpose and Secured to pooled pipeline."
}

di _n "=== Heterogeneity analysis complete ==="
