/*==============================================================================
  03b_build_expansion.do

  Build an expansion sample of ~500 GNS-pre-conditioned deals from DealScan,
  stratified by credit bucket (200 B, 100 CCC, 100 BB, 100 IG).

  GNS pre-conditioning: restrict to gvkeys that appear anywhere in the
  Nini-Smith-Sufi violation panel (firm-level, NOT gvkey×year to avoid
  survivor bias). Year range 1997–2015 for EDGAR corpus coverage.

  Output: working/expansion_500_deals.dta
          working/expansion_500_deals.csv
==============================================================================*/

clear all
set more off
set seed 20260313

* Path set in config.do
* Path set in config.do
* Path set in config.do
global outdir       "$P/working"
capture mkdir "$outdir"

*===============================================================================
* STEP 0: Reference universes
*===============================================================================

* 0a. GNS gvkeys (firm-level only — no year conditioning)
use gvkey using "$P/Replication Code-20211083/viol_fyr_sample_post.dta", clear
rename gvkey gvkey_str
duplicates drop
di "Unique GNS gvkeys: " _N
save "$outdir/gns_gvkeys.dta", replace

* 0b. Compustat gvkey universe
use gvkey datadate using "$datadir_comp/funda.dta", clear
keep if inrange(year(datadate), 1995, 2025)
keep gvkey
duplicates drop
di "Unique Compustat gvkeys: " _N
save "$outdir/compustat_gvkeys.dta", replace

* 0c. Current 456 sample PackageIDs (for exclusion)
import delimited "$P/synthetic_data/sample_500_deals.csv", clear varnames(1)
keep packageid
rename packageid PackageID
save "$outdir/current_sample_pids.dta", replace
di "Current sample to exclude: " _N

*===============================================================================
* STEP 1: Build facility-level dataset
*===============================================================================

use "$datadir/facility.dta", clear

* US syndicated loans only
keep if strtrim(CountryOfSyndication) == "USA"

* Drop bond-type facilities
drop if inlist(LoanType, "Floating Rate Note", "Note", "Guarantee")

* EDGAR-covered year range
gen year = year(FacilityStartDate)
keep if year >= 1997 & year <= 2015

di _n "=== Facilities after basic filters: " _N " ==="

* Merge Chava-Roberts link
preserve
    use "$datadir/dealscan_compustat_borrower_link.dta", clear
    drop FacilityStartDate BorrowerCompanyID
    save "$outdir/link_tmp.dta", replace
restore
merge 1:1 FacilityID using "$outdir/link_tmp.dta", keep(match) nogen
di "After Compustat link: " _N

* High-confidence filter
gen high_confidence = (score_ticker_match == 100) | (score_company_match >= 90)
keep if high_confidence == 1
drop high_confidence
di "After high-confidence filter: " _N

* Cross-reference Compustat gvkeys
merge m:1 gvkey using "$outdir/compustat_gvkeys.dta", keep(match) nogen
di "After Compustat funda cross-check: " _N

* Drop link diagnostics
capture drop score_company_match score_ticker_match vintage_match confidence_score
capture drop ds_company cs_company ds_ticker cs_ticker

* GNS gvkey pre-filter
tostring gvkey, gen(gvkey_str) format(%06.0f)
merge m:1 gvkey_str using "$outdir/gns_gvkeys.dta", keep(match) nogen
drop gvkey_str
di "After GNS gvkey pre-filter: " _N

* Save facility-level intermediate
save "$outdir/facilities_filtered.dta", replace

*===============================================================================
* STEP 1b: Merge borrower, deal, and pricing info
*===============================================================================

use "$outdir/facilities_filtered.dta", clear

* Merge borrower info
preserve
    use "$datadir/company.dta", clear
    rename CompanyID BorrowerCompanyID
    keep BorrowerCompanyID Company PrimarySICCode Country Sales
    save "$outdir/company_tmp.dta", replace
restore
merge m:1 BorrowerCompanyID using "$outdir/company_tmp.dta", keep(master match) nogen

* Merge deal-level info
merge m:1 PackageID using "$datadir/package.dta", ///
    keepusing(DealActiveDate DealAmount DealPurpose) keep(master match) nogen

* Merge pricing
preserve
    use "$datadir/currfacpricing.dta", clear
    keep if strpos(BaseRate, "LIBOR") > 0 | BaseRate == ""
    drop if missing(AllInDrawn) | AllInDrawn <= 0
    bysort FacilityID: keep if _n == 1
    keep FacilityID AllInDrawn
    save "$outdir/pricing_tmp.dta", replace
restore
merge m:1 FacilityID using "$outdir/pricing_tmp.dta", keep(master match) nogen

* Secured indicator
gen secured = (Secured == "Yes") if !missing(Secured)
replace secured = 0 if missing(secured)

*===============================================================================
* STEP 2: Collapse to package level
*===============================================================================

bysort PackageID (FacilityAmt): gen _last = (_n == _N)

collapse (max) AllInDrawn secured ///
    (first) PrimarySICCode year DealAmount DealPurpose ///
    BorrowerCompanyID gvkey Company ///
    (firstnm) FacilityStartDate LoanType Maturity, by(PackageID)

* Remove current 456 sample
merge 1:1 PackageID using "$outdir/current_sample_pids.dta", keep(master) nogen
di "After excluding current sample: " _N

* Credit buckets (spread-based)
gen credit_bucket = ""
replace credit_bucket = "IG-like"  if AllInDrawn <= 150 & !missing(AllInDrawn)
replace credit_bucket = "BB-like"  if AllInDrawn > 150 & AllInDrawn <= 300 & !missing(AllInDrawn)
replace credit_bucket = "B-like"   if AllInDrawn > 300 & AllInDrawn <= 500 & !missing(AllInDrawn)
replace credit_bucket = "CCC-like" if AllInDrawn > 500 & !missing(AllInDrawn)

* Drop deals without spread (can't assign credit bucket)
drop if credit_bucket == ""
di "After dropping missing credit bucket: " _N

* SIC-based industry groups
gen sic2 = floor(PrimarySICCode / 100)
gen industry = ""
replace industry = "Energy"        if inrange(PrimarySICCode, 1300, 1389) | inrange(PrimarySICCode, 2911, 2999) | inrange(PrimarySICCode, 4900, 4999)
replace industry = "Mining"        if inrange(PrimarySICCode, 1000, 1299) | inrange(PrimarySICCode, 1400, 1499)
replace industry = "Manufacturing" if inrange(sic2, 20, 39) & industry == ""
replace industry = "Retail"        if inrange(sic2, 52, 59)
replace industry = "Wholesale"     if inrange(sic2, 50, 51)
replace industry = "Healthcare"    if inrange(sic2, 80, 80)
replace industry = "Financial"     if inrange(sic2, 60, 67) & industry == ""
replace industry = "Real Estate"   if inrange(PrimarySICCode, 6500, 6599)
replace industry = "Technology"    if inrange(PrimarySICCode, 3570, 3579) | inrange(PrimarySICCode, 3670, 3679) | inrange(PrimarySICCode, 7370, 7379)
replace industry = "Telecom"       if inrange(PrimarySICCode, 4800, 4899)
replace industry = "Transport"     if inrange(sic2, 40, 47) & industry == ""
replace industry = "Services"      if inrange(sic2, 70, 89) & industry == ""
replace industry = "Construction"  if inrange(sic2, 15, 17)
replace industry = "Other"         if industry == ""

* Era
gen era = "Pre-2005"   if year < 2005
replace era = "2005-2012" if year >= 2005 & year <= 2012
replace era = "Post-2012" if year > 2012

* Secured label
gen secured_str = cond(secured == 1, "Secured", "Unsecured")

di _n "=== Full GNS-filtered pool ==="
di "Total packages: " _N
tab credit_bucket
tab era

save "$outdir/expansion_pool.dta", replace

*===============================================================================
* STEP 3: Stratified random sample (200 B + 100 CCC + 100 BB + 100 IG = 500)
*===============================================================================

gen double _rand = runiform()

* B-like: 200
preserve
keep if credit_bucket == "B-like"
sort _rand
keep if _n <= 200
save "$outdir/draw_b.dta", replace
di "B-like drawn: " _N
restore

* CCC-like: 100
preserve
keep if credit_bucket == "CCC-like"
sort _rand
keep if _n <= 100
save "$outdir/draw_ccc.dta", replace
di "CCC-like drawn: " _N
restore

* BB-like: 100
preserve
keep if credit_bucket == "BB-like"
sort _rand
keep if _n <= 100
save "$outdir/draw_bb.dta", replace
di "BB-like drawn: " _N
restore

* IG-like: 100
preserve
keep if credit_bucket == "IG-like"
sort _rand
keep if _n <= 100
save "$outdir/draw_ig.dta", replace
di "IG-like drawn: " _N
restore

* Combine
use "$outdir/draw_b.dta", clear
append using "$outdir/draw_ccc.dta"
append using "$outdir/draw_bb.dta"
append using "$outdir/draw_ig.dta"
drop _rand

di _n "=== Stratified expansion sample ==="
di "N = " _N
tab credit_bucket
tab era
tab industry, sort

save "$outdir/expansion_pre_compustat.dta", replace

*===============================================================================
* STEP 4: Merge Compustat financials
*===============================================================================

use gvkey datadate revt ebitda dltt at using "$datadir_comp/funda.dta", clear
drop if missing(gvkey) | gvkey == ""
keep if inrange(year(datadate), 1994, 2016)
drop if missing(revt) & missing(ebitda) & missing(dltt) & missing(at)
rename revt revenue
rename dltt total_debt
rename at total_assets
duplicates drop gvkey datadate, force
sort gvkey datadate
save "$outdir/compustat_annual.dta", replace

use "$outdir/expansion_pre_compustat.dta", clear
gen int fyear_target = year - 1

joinby gvkey using "$outdir/compustat_annual.dta", unmatched(master)
drop _merge

gen comp_year = year(datadate)
keep if comp_year >= year - 2 & comp_year <= year

bysort PackageID (datadate): keep if _n == _N

gen entry_leverage = total_debt / total_assets if total_assets > 0 & !missing(total_debt)

di _n "=== After Compustat merge ==="
di "Deals with Compustat match: " _N
count if !missing(revenue)
count if !missing(ebitda)

*===============================================================================
* STEP 5: Clean up and export
*===============================================================================

keep PackageID gvkey Company PrimarySICCode industry year era ///
     DealAmount DealPurpose AllInDrawn credit_bucket ///
     Maturity secured secured_str LoanType ///
     revenue ebitda total_debt total_assets entry_leverage

label var PackageID "DealScan Package ID"
label var gvkey "Compustat GVKEY"
label var Company "Borrower Name"
label var PrimarySICCode "Primary SIC Code"
label var industry "Industry Group"
label var year "Origination Year"
label var era "Era (Pre-2005, 2005-2012, Post-2012)"
label var DealAmount "Deal Amount ($M)"
label var DealPurpose "Deal Purpose"
label var AllInDrawn "All-In-Drawn Spread (bps)"
label var credit_bucket "Credit Quality Bucket"
label var Maturity "Maturity (months)"
label var secured_str "Secured/Unsecured"
label var LoanType "Loan Type"
label var revenue "Revenue ($M, most recent)"
label var ebitda "EBITDA ($M, most recent)"
label var total_debt "Total Long-Term Debt ($M)"
label var total_assets "Total Assets ($M)"
label var entry_leverage "Entry Leverage (Debt/Assets)"

order PackageID gvkey Company industry PrimarySICCode year era ///
      DealAmount DealPurpose AllInDrawn credit_bucket ///
      Maturity secured_str LoanType ///
      revenue ebitda total_debt total_assets entry_leverage

sort PackageID

save "$outdir/expansion_500_deals.dta", replace
export delimited using "$outdir/expansion_500_deals.csv", replace

di _n "=== EXPANSION SAMPLE BUILD COMPLETE ==="
di "Deals exported: " _N
tab era
tab credit_bucket
tab industry, sort
summarize DealAmount AllInDrawn Maturity, detail
