/*==============================================================================
    04_pull_realized_covenants.do

    Pull realized DealScan covenants for the 456 sample deals.
    Harmonize types to match synthetic generator.
    Export long and wide CSV files for scoring.

    Inputs:
      - $datadir/financialcovenant.dta
      - $datadir/networthcovenant.dta
      - sample_500_deals.csv (456 sample PackageIDs)

    Outputs:
      - realized_covenants_long.csv
      - realized_covenants_wide.csv
==============================================================================*/

clear all
set more off

* Load project paths
do "code/stata/config.do"

* Paths
local datadir "$datadir"
local projdir "$P"
local synthdir "`projdir'/synthetic_data"
local codedir  "`projdir'/code"
local outdir   "`projdir'/working"

* ---- Step 1: Load sample PackageIDs ----
import delimited "`synthdir'/sample_500_deals.csv", clear varnames(1)
keep packageid
rename packageid PackageID
duplicates drop
tempfile sample_ids
save `sample_ids'
di "Sample deals: `=_N'"

* ---- Step 2: Load and filter financial covenants ----
use "`datadir'/financialcovenant.dta", clear
ds
describe, short

* Standardize the merge key
capture confirm variable PackageID
if _rc {
    capture confirm variable packageid
    if !_rc {
        rename packageid PackageID
    }
}
destring PackageID, replace force

* Keep only sample deals
merge m:1 PackageID using `sample_ids', keep(match) nogenerate
di "Financial covenant obs for sample: `=_N'"

* ---- Step 3: Harmonize covenant types ----
* Check what variable holds covenant type
capture confirm variable CovenantType
if _rc {
    capture confirm variable covenanttype
    if !_rc rename covenanttype CovenantType
}

* Clean up whitespace
replace CovenantType = strtrim(CovenantType)

* Create harmonized type
gen synth_type = ""
replace synth_type = "Debt/EBITDA"          if CovenantType == "Max. Debt to EBITDA"
replace synth_type = "Interest Coverage"     if CovenantType == "Min. Interest Coverage"
replace synth_type = "Fixed Charge Coverage" if CovenantType == "Min. Fixed Charge Coverage"
replace synth_type = "Leverage Ratio"        if CovenantType == "Max. Leverage ratio"
replace synth_type = "CapEx"                 if CovenantType == "Max. Capex"
replace synth_type = "Debt/TNW"             if CovenantType == "Max. Debt to Tangible Net Worth"
replace synth_type = "Current Ratio"         if CovenantType == "Min. Current Ratio"
replace synth_type = "DSCR"                  if CovenantType == "Min. Debt Service Coverage"
replace synth_type = "Sr Debt/EBITDA"        if CovenantType == "Max. Senior Debt to EBITDA"
replace synth_type = "EBITDA Floor"          if CovenantType == "Min. EBITDA"

* Flag minor/unmapped types
gen is_minor_type = (synth_type == "")
tab CovenantType if is_minor_type, sort
replace synth_type = "Other: " + CovenantType if is_minor_type

* ---- Step 4: Extract thresholds ----
* Check available threshold variables
capture confirm variable InitialRatio
capture confirm variable InitialAmt

* Dollar covenant types use InitialAmt; ratio types use InitialRatio
gen threshold = .
replace threshold = InitialRatio if !missing(InitialRatio) & !inlist(synth_type, "CapEx", "EBITDA Floor")
replace threshold = InitialAmt / 1e6 if inlist(synth_type, "CapEx", "EBITDA Floor") & !missing(InitialAmt)
* Fallback: if InitialRatio missing for ratio types, try InitialAmt
replace threshold = InitialAmt / 1e6 if missing(threshold) & !missing(InitialAmt) & inlist(synth_type, "CapEx", "EBITDA Floor")

* ---- Step 5: Keep key variables, tag source ----
gen cov_source = "financial"
keep PackageID synth_type threshold CovenantType is_minor_type cov_source
rename synth_type cov_type

tempfile fin_covs
save `fin_covs'

di "Financial covenants prepared: `=_N'"
tab cov_type, sort

* ---- Step 6: Load and filter net worth covenants ----
use "`datadir'/networthcovenant.dta", clear

capture confirm variable PackageID
if _rc {
    capture confirm variable packageid
    if !_rc rename packageid PackageID
}
destring PackageID, replace force

merge m:1 PackageID using `sample_ids', keep(match) nogenerate
di "Net worth covenant obs for sample: `=_N'"

if _N > 0 {
    * Check variable names
    ds

    * Harmonize type
    capture confirm variable CovenantType
    if _rc {
        capture confirm variable covenanttype
        if !_rc rename covenanttype CovenantType
    }

    gen cov_type = "Debt/TNW"
    gen threshold = .
    capture replace threshold = BaseAmt / 1e6 if !missing(BaseAmt)
    capture replace threshold = baseamt / 1e6 if !missing(baseamt)
    gen is_minor_type = 0
    gen cov_source = "networth"

    keep PackageID cov_type threshold CovenantType is_minor_type cov_source

    tempfile nw_covs
    save `nw_covs'
    di "Net worth covenants prepared: `=_N'"
}

* ---- Step 7: Combine financial + net worth covenants ----
use `fin_covs', clear
capture append using `nw_covs'

* Sort and number covenants within each deal
sort PackageID cov_type threshold
by PackageID: gen cov_num = _n
by PackageID: gen n_covenants = _N

di "Total covenants: `=_N'"
di "Unique deals with covenants:"
distinct PackageID

* ---- Step 8: Export LONG format ----
export delimited PackageID cov_type threshold cov_num is_minor_type cov_source ///
    using "`outdir'/realized_covenants_long.csv", replace
di "Exported realized_covenants_long.csv"

* ---- Step 9: Build WIDE format ----
* Keep only what we need for reshape
preserve
keep PackageID cov_num cov_type threshold
* Reshape to wide
reshape wide cov_type threshold, i(PackageID) j(cov_num)

* Merge back n_covenants
tempfile wide_temp
save `wide_temp'
restore

* Get package-level summary
collapse (count) realized_n_covenants = cov_num, by(PackageID)
gen realized_is_covlite = (realized_n_covenants == 0)

merge 1:1 PackageID using `wide_temp', nogenerate

* Now add deals with NO covenants (cov-lite)
* Reload sample IDs and merge
merge 1:1 PackageID using `sample_ids', keep(using match)
replace realized_n_covenants = 0 if _merge == 2
replace realized_is_covlite = 1 if _merge == 2
drop _merge

export delimited using "`outdir'/realized_covenants_wide.csv", replace
di "Exported realized_covenants_wide.csv"

* ---- Step 10: Summary statistics ----
di _n "===== SUMMARY ====="
di "Total sample deals: `=_N'"
tab realized_is_covlite
su realized_n_covenants, detail

di _n "Covenant type distribution:"
use `fin_covs', clear
capture append using `nw_covs'
tab cov_type, sort

di _n "Done."
