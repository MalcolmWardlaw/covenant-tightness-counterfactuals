/*==============================================================================
  03_build_sample_500.do

  Pull 500 random deals from the DealScan restricted sample (Compustat-linked,
  high-confidence, US syndicated, 1996-2020). Merge deal characteristics
  including Compustat financials for LLM covenant generation.

  Output: Synthetic_Data/sample_500_deals.dta
          Synthetic_Data/sample_500_deals.csv
==============================================================================*/

clear all
set more off
set seed 20260311

* Path set in config.do
* Path set in config.do
* Path set in config.do
global outdir       "$P/working"
capture mkdir "$outdir"

*===============================================================================
* STEP 0: Compustat gvkey universe
*===============================================================================

use gvkey datadate using "$datadir_comp/funda.dta", clear
keep if inrange(year(datadate), 1995, 2025)
keep gvkey
duplicates drop
di "Unique gvkeys in funda: " _N
tempfile compustat_gvkeys
save `compustat_gvkeys'

*===============================================================================
* STEP 1: Build facility-level dataset (same logic as 01_build_validation_data)
*===============================================================================

use "$datadir/facility.dta", clear

* Restrict to US syndicated loans
keep if strtrim(CountryOfSyndication) == "USA"

* Drop bond-type facilities
drop if inlist(LoanType, "Floating Rate Note", "Note", "Guarantee")

* Keep origination in usable range
gen year = year(FacilityStartDate)
keep if year >= 1996 & year <= 2020

di _n "=== Facilities after basic filters: " _N " ==="

* Merge with Chava-Roberts link
preserve
    use "$datadir/dealscan_compustat_borrower_link.dta", clear
    drop FacilityStartDate BorrowerCompanyID
    tempfile link_tmp
    save `link_tmp'
restore
merge 1:1 FacilityID using `link_tmp', keep(match) nogen
di "After Compustat link: " _N

* High-confidence filter
gen high_confidence = (score_ticker_match == 100) | (score_company_match >= 90)
keep if high_confidence == 1
drop high_confidence
di "After high-confidence filter: " _N

* Cross-reference Compustat gvkeys
merge m:1 gvkey using `compustat_gvkeys', keep(match) nogen
di "After Compustat funda cross-check: " _N

* Drop link diagnostics
capture drop score_company_match score_ticker_match vintage_match confidence_score
capture drop ds_company cs_company ds_ticker cs_ticker

* Merge borrower info
preserve
    use "$datadir/company.dta", clear
    rename CompanyID BorrowerCompanyID
    keep BorrowerCompanyID Company PrimarySICCode Country Sales
    tempfile company_tmp
    save `company_tmp'
restore
merge m:1 BorrowerCompanyID using `company_tmp', keep(master match) nogen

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
    tempfile pricing
    save `pricing'
restore
merge m:1 FacilityID using `pricing', keep(master match) nogen

* Secured indicator from facility.dta (already in memory)
gen secured = (Secured == "Yes") if !missing(Secured)
replace secured = 0 if missing(secured)

*===============================================================================
* STEP 2: Collapse to package level
*===============================================================================

* Keep the largest facility per package for type/maturity info
bysort PackageID (FacilityAmt): gen _last = (_n == _N)

* For multi-facility packages, take max spread, sum facility amounts
collapse (max) AllInDrawn secured ///
    (first) PrimarySICCode year DealAmount DealPurpose ///
    BorrowerCompanyID gvkey Company ///
    (firstnm) FacilityStartDate LoanType Maturity, by(PackageID)

* Credit quality buckets
gen credit_bucket = ""
replace credit_bucket = "IG-like"  if AllInDrawn <= 150 & !missing(AllInDrawn)
replace credit_bucket = "BB-like"  if AllInDrawn > 150 & AllInDrawn <= 300 & !missing(AllInDrawn)
replace credit_bucket = "B-like"   if AllInDrawn > 300 & AllInDrawn <= 500 & !missing(AllInDrawn)
replace credit_bucket = "CCC-like" if AllInDrawn > 500 & !missing(AllInDrawn)

* SIC-based industry groups
gen sic2 = floor(PrimarySICCode / 100)
gen industry = ""
replace industry = "Energy"      if inrange(PrimarySICCode, 1300, 1389) | inrange(PrimarySICCode, 2911, 2999) | inrange(PrimarySICCode, 4900, 4999)
replace industry = "Mining"      if inrange(PrimarySICCode, 1000, 1299) | inrange(PrimarySICCode, 1400, 1499)
replace industry = "Manufacturing" if inrange(sic2, 20, 39) & industry == ""
replace industry = "Retail"      if inrange(sic2, 52, 59)
replace industry = "Wholesale"   if inrange(sic2, 50, 51)
replace industry = "Healthcare"  if inrange(sic2, 80, 80)
replace industry = "Financial"   if inrange(sic2, 60, 67) & industry == ""
replace industry = "Real Estate" if inrange(PrimarySICCode, 6500, 6599)
replace industry = "Technology"  if inrange(PrimarySICCode, 3570, 3579) | inrange(PrimarySICCode, 3670, 3679) | inrange(PrimarySICCode, 7370, 7379)
replace industry = "Telecom"     if inrange(PrimarySICCode, 4800, 4899)
replace industry = "Transport"   if inrange(sic2, 40, 47) & industry == ""
replace industry = "Services"    if inrange(sic2, 70, 89) & industry == ""
replace industry = "Construction" if inrange(sic2, 15, 17)
replace industry = "Other"       if industry == ""

* Era
gen era = "Pre-2005"   if year < 2005
replace era = "2005-2012" if year >= 2005 & year <= 2012
replace era = "Post-2012" if year > 2012

* Secured label
gen secured_str = cond(secured == 1, "Secured", "Unsecured")

di _n "=== Full restricted sample ==="
di "Total packages: " _N
tab credit_bucket
tab era
tab industry

tempfile full_sample
save `full_sample'

*===============================================================================
* STEP 3: Randomly sample 500 deals (stratified to ensure coverage)
*===============================================================================

* We want representation across eras and credit buckets.
* Draw proportional to the full sample but ensure minimums.

* Simple random sample of 500
gen double _rand = runiform()
sort _rand
keep if _n <= 500

di _n "=== Random sample of 500 deals ==="
di "N = " _N
tab era
tab credit_bucket
tab industry, sort

tempfile sample_500
save `sample_500'

*===============================================================================
* STEP 4: Merge Compustat financials
*===============================================================================

* Get the fiscal year-end closest to (but before) the deal date
* Match on gvkey, use the most recent annual obs before FacilityStartDate

use gvkey datadate revt ebitda dltt at using "$datadir_comp/funda.dta", clear

* Keep only obs with valid gvkeys
drop if missing(gvkey) | gvkey == ""

* Keep relevant years
keep if inrange(year(datadate), 1994, 2021)

* Drop if all financials missing
drop if missing(revt) & missing(ebitda) & missing(dltt) & missing(at)

* Rename for clarity
rename revt revenue
rename dltt total_debt
rename at total_assets

* For each gvkey, keep unique fiscal year-ends
duplicates drop gvkey datadate, force

* Sort for merge
sort gvkey datadate
tempfile compustat_annual
save `compustat_annual'

* Now merge: for each deal, find the most recent Compustat obs
use `sample_500', clear

* Create a fiscal year target: the calendar year before the deal year
* (or deal year if early in year, but simpler: match on year-1 to year)
gen int fyear_target = year - 1

* Merge approach: rangejoin would be ideal but we'll do it manually
* For each deal, keep the most recent Compustat obs within 2 years before deal

* Cross with Compustat
joinby gvkey using `compustat_annual', unmatched(master)
drop _merge

* Keep only Compustat obs within 2 years before the deal
gen comp_year = year(datadate)
keep if comp_year >= year - 2 & comp_year <= year

* Keep the most recent obs per deal
bysort PackageID (datadate): keep if _n == _N

* Compute entry leverage
gen entry_leverage = total_debt / total_assets if total_assets > 0 & !missing(total_debt)

di _n "=== After Compustat merge ==="
di "Deals with Compustat match: " _N
count if !missing(revenue)
count if !missing(ebitda)
count if !missing(total_debt)
count if !missing(total_assets)

*===============================================================================
* STEP 5: Clean up and export
*===============================================================================

* Keep relevant variables
keep PackageID gvkey Company PrimarySICCode industry year era ///
     DealAmount DealPurpose AllInDrawn credit_bucket ///
     Maturity secured secured_str LoanType ///
     revenue ebitda total_debt total_assets entry_leverage

* Label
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
label var secured "Secured (1/0)"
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

* Save
save "$outdir/sample_500_deals.dta", replace
export delimited using "$outdir/sample_500_deals.csv", replace

di _n "=== SAMPLE BUILD COMPLETE ==="
di "Deals exported: " _N

* Summary stats
summarize DealAmount AllInDrawn Maturity revenue ebitda total_debt total_assets entry_leverage, detail
tab era
tab credit_bucket
tab industry, sort
