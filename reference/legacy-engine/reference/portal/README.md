# NC eCourts Portal — saved page source (reference)

**DO NOT GUESS.** Do not guess element ids, names, selectors, field values, page behavior, or what a control "probably" does. Use only what is written in the files in this folder. If you need something that is not here, **stop and ask the owner to paste it** (page source, or the DOM of the page in the state you need). The portal's scraper has already failed once because of an assumption about page state (see "Not known from source").

Anything below marked **(source)** was copied from the saved page source. Anything marked **(run log)** was observed in this repo's own `debug.log`, not in the source. Anything under "Not known" is exactly that.

## Files

| File | What it is |
|---|---|
| `smart_search_form_excerpt.html` | The Smart Search page: the whole `<form id="frmSS">` and its inline scripts, verbatim, with large datasets and repeated checkboxes omitted. Omissions are marked `[OMITTED-…]` in the file header and inline. |
| `results_grid_templates_excerpt.html` | The Search Results page's per-person card and Cases-grid templates, verbatim, with all case data and the other grids omitted (header in the file says what). |
| `waf_human_verification_page.html` | The AWS WAF CAPTCHA page. `<title>Human Verification</title>`, empty `<div id="captcha-container">`. Needs a human. |
| `waf_silent_challenge_page.html` | The AWS WAF automatic challenge page. Empty `<title>`, `<div id="challenge-container">`. Gets a token and reloads on its own. |

Captured 2026-10-04 from page source pasted by the owner. Portal footer in the source: "Version: 2017.1.65.0". Portal base URL in the source: `https://portal-nc.tylertech.cloud/Portal/`. Page title: `Smart Search - Portal`.

## What the Smart Search source shows (source)

**Form:** `id="frmSS"`, `method="post"`, `action="/Portal/SmartSearch/SmartSearch/SmartSearch"`. A second form `id="resetSmartSearchForm"` (`method="get"`, `action="/Portal/SmartSearch/SmartSearch/ResetSmartSearch"`) exists.

**Submit button:** `id="btnSSSubmit"` (`name="Search"`, `value="Submit"`). **The id appears twice** in the source: once in the top panel and once at the bottom of `#AdvOptionsMask`. Clear button: `id="btnSSClear"`. Advanced panel link: `id="AdvOptions"` (click handler toggles class `tyler-hide` on `#AdvOptionsMask`, `#SideNav`, `#SideNavPadding`). Hidden checkbox `id="caseCriteria_AdvancedSearchOptionsOpen"` records open/closed.

**Main search box:** `id="caseCriteria_SearchCriteria"`, `name="caseCriteria.SearchCriteria"`, `maxLength="100"`, no `disabled` attribute in this saved state.

**Name fields** (inside `#SearchByNameContainer`, which has `style="display:none"`):

| id | name | state in source |
|---|---|---|
| `caseCriteria_NameLast` | `caseCriteria.NameLast` | `disabled="disabled"` |
| `caseCriteria_NameFirst` | `caseCriteria.NameFirst` | `disabled="disabled"` |
| `caseCriteria_NameMiddle` | `caseCriteria.NameMiddle` | not disabled |
| `caseCriteria_NameSuffix` (Kendo combobox) | `caseCriteria.NameSuffix` | `disabled="disabled"` |

**Search type:** Kendo combobox, `id="caseCriteria_SearchBy"`, `name="caseCriteria.SearchBy"`, initial `value="SmartSearch"`, `change` handler `smartSearchObj.SearchByChange`. Options as `Text → Value`: Smart Search → `SmartSearch`; Attorney Bar Number → `AttorneyBarNumber`; Attorney Name → `AttorneyName`; Business Name → `BusinessName`; Case Cross-Reference Number → `CaseCrossReferenceNumber`; Case Number → `CaseNumber`; Citation Number → `CitationNumber`; Nickname → `Nickname`; Party Name → `PartyName`. The input carries `data-val-barNumberWildcard="Wildcards can not be used with Attorney Bar Number"`.

**Location (county) filter:** 101 checkboxes, class `smartsearch-location-checkbox`, all `checked="checked"`, inside `div.overflow-container[data-location-count="101"]`. Each has `data-title`, `data-val`, `value` = the label text (e.g. `Mecklenburg County`) and `data-display-index`. "All Locations" has `data-is-default=1`. A hidden-style text input `id="caseCriteria_CourtLocation"` / `name="caseCriteria.CourtLocation"` holds `value="All Locations"`. Ordered `value`s (index = `data-display-index`): 0 Alamance County, 1 Alexander County, 2 All Locations, 3 Alleghany County, 4 Anson County, 5 Ashe County, 6 Avery County, 7 Beaufort County, 8 Bertie County, 9 Bladen County, 10 Brunswick County, 11 Buncombe County, 12 Burke County, 13 Cabarrus County, 14 Caldwell County, 15 Camden County, 16 Carteret County, 17 Caswell County, 18 Catawba County, 19 Chatham County, 20 Cherokee County, 21 Chowan County, 22 Clay County, 23 Cleveland County, 24 Columbus County, 25 Craven County, 26 Cumberland County, 27 Currituck County, 28 Dare County, 29 Davidson County, 30 Davie County, 31 Duplin County, 32 Durham County, 33 Edgecombe County, 34 Forsyth County, 35 Franklin County, 36 Gaston County, 37 Gates County, 38 Graham County, 39 Granville County, 40 Greene County, 41 Guilford County, 42 Halifax County, 43 Harnett County, 44 Haywood County, 45 Henderson County, 46 Hertford County, 47 Hoke County, 48 Hyde County, 49 Iredell County, 50 Jackson County, 51 Johnston County, 52 Jones County, 53 Lee County, 54 Lenoir County, 55 Lincoln County, 56 Macon County, 57 Madison County, 58 Martin County, 59 McDowell County, 60 Mecklenburg County, 61 Mitchell County, 62 Montgomery County, 63 Moore County, 64 Nash County, 65 New Hanover County, 66 Northampton County, 67 Onslow County, 68 Orange County, 69 Pamlico County, 70 Pasquotank County, 71 Pender County, 72 Perquimans County, 73 Person County, 74 Pitt County, 75 Polk County, 76 Randolph County, 77 Richmond County, 78 Robeson County, 79 Rockingham County, 80 Rowan County, 81 Rutherford County, 82 Sampson County, 83 Scotland County, 84 Stanly County, 85 Stokes County, 86 Surry County, 87 Swain County, 88 Transylvania County, 89 Tyrrell County, 90 Union County, 91 Vance County, 92 Wake County, 93 Warren County, 94 Washington County, 95 Watauga County, 96 Wayne County, 97 Wilkes County, 98 Wilson County, 99 Yadkin County, 100 Yancey County.

**Party search criteria:** checkboxes `caseCriteria_SearchByPartyName`, `caseCriteria_SearchByNickName`, `caseCriteria_SearchByBusinessName` (class `PartySearchTypeSelector`), and `caseCriteria_UseSoundex` ("Sounds Like"; message: wildcards can not be used with it).

**Date of birth filter (the "birth date" fields):** two text inputs, class `tyler-datepicker form-control`, `autocomplete="off"`:
- `id="caseCriteria.DOBFrom"`, `name="caseCriteria.DOBFrom"`, label "Filter by Date of Birth From"
- `id="caseCriteria.DOBTo"`, `name="caseCriteria.DOBTo"`, label "Filter by Date of Birth To"

Validation message in source: "Please select a valid date. (MM/DD/YYYY)". **The ids contain a literal dot**, so a CSS selector needs `[id='caseCriteria.DOBFrom']` (the existing scraper already uses this form for the file-date fields).

**Other party filters:** `caseCriteria_Gender` (Female `F`, Male `M`, Unknown `U`); `caseCriteria_Race` (labelled "Filter by Ethnicity"; values in the excerpt); `caseCriteria_PhoneNumber`; `caseCriteria_FBINumber`; `caseCriteria_SONumber`; `caseCriteria_BookingNumber`.

**Case filters:** `caseCriteria_CaseType` and `caseCriteria_CaseStatus` (Kendo comboboxes; full Text/Value lists are in the excerpt; the status `Value` is a short code such as `PEND`). File date range: `id="caseCriteria.FileDateStart"` and `id="caseCriteria.FileDateEnd"` (names `caseCriteria.FileDateStart` / `caseCriteria.FileDateEnd`), same MM/DD/YYYY datepicker as above. `caseCriteria_SearchCases` ("Cases", checked) is the only "Include" checkbox.

**Settings JSON in the page:** `CaptchaEnabled: false`, `DefaultLocation: "All Locations"`, `SearchMultipleLocationsEnabled: true`, `DisableJudicialOfficerSearch: true`, `PerformSoundsLikeSearchByDefault: false`, `isSmartSearchEnabledForAnonRole: false`. The judicial-officer search box (`caseCriteria_JudicialOfficerSearchBy`) sits in a container with `style="display:none"`.

**Datasets omitted from the excerpt (they are in the original page, not saved here):** the case-type list repeated per county inside `smartSearchObj.init(...)`; the judicial-officer list (hundreds of `{"Text":"LAST, FIRST","Value":"<id>"}` entries); the name-suffix list (kept in the excerpt).

## What the Search Results source shows (source)

From `results_grid_templates_excerpt.html` (captured 2026-10-04):

- **One card per person.** Template `KendoPartyCardTemplate_Nested` renders `<div class="party-card" data-party-id=... id="grid_#=PartyId#">` with a `div.kendo-party-card-grid-container`. A Party Name search groups cases per person this way.
- **Each person has its own cases grid:** `<div class="k-widget k-grid" id="CaseResultsGrid_#=PartyId#">`, with its **own pager**: `.k-pager-wrap` containing `a.k-link[data-page]`, `ul.k-pager-numbers`, a page-size `<select>` (options 10, 25, 50, 200), and `span.k-pager-info` reading e.g. `1 - 10 of 200 items`.
- **Paging is server-side, 10 per page:** `"pageable":{"pageSizes":[10,25,50,200],"buttonCount":10}` and `"dataSource":{"pageSize":10,"serverPaging":true,...}`.
- **Pager links:** the next link is `<a class="k-link" data-page="N" title="Go to the next page">`; on a first page the previous/first links carry `k-state-disabled`. The numbered list shows at most 10 page numbers then `...`, so a grid with more than 10 pages cannot be paged by clicking numbers alone; the scraper follows the next link.
- **Case rows:** each case is `<a class="caseLink" data-caseid=... data-url="/app/RegisterOfActions/?id=...">CASE-NO</a>` inside a `tr.k-master-row` of that grid; style in `.big-search-type[title]`.
- **A saved example** (not kept in this folder, it listed a private person's cases) showed a single person with `1 - 10 of 200 items` across 20 pages, so 200 is at least one real group size. It does not show where the portal's overall result cap is.
- **Not in the saved source:** whether the outer parties list (`#Grid`) has its own pager when there are many people, and how the page behaves when a group is collapsed.

## AWS WAF pages (source)

The portal sits behind AWS WAF at `tylertech.cloud` (`window.awsWafCookieDomainList = ['tylertech.cloud']`). Two different interstitials were captured:
- **Silent challenge** (`waf_silent_challenge_page.html`): script calls `AwsWafIntegration.getToken()` (or `forceRefreshToken()`) then `window.location.reload(true)`. No human step.
- **Human verification** (`waf_human_verification_page.html`): `CaptchaScript.renderCaptcha(#captcha-container, …)` then `ChallengeScript.submitCaptcha(voucher)` then reload. A person must solve it.

## Observed in run logs, NOT in the page source (run log)

On 2026-10-04 the scraper timed out waiting for `#caseCriteria_SearchCriteria` to be visible; Playwright reported it as present but hidden with `disabled="disabled"`. Selecting the search type through the `caseCriteria.SearchBy` Kendo widget afterwards made the field usable. This was seen in the live browser, which is a different state from the saved page above (where the field is not disabled).

## Not known from source — ask, do not infer

- What `smartSearchObj.SearchByChange` and `smartSearchObj.init` do (their JS, `smartSearchPortlet.js`, was not provided).
- Which search types the gender, ethnicity, phone, FBI/SO/booking filters apply to. Date of Birth is **owner-confirmed NOT usable with an `AttorneyBarNumber` search** (2026-10-04: the portal returns "Please enter a last name." / "Please enter a first name."); whether it works with the other search types has not been confirmed.
- The portal's cap on result-list size, and what the pager or page shows when it is reached.
- Whether the outer parties list has a pager (see "What the Search Results source shows").
- How the form behaves after the WAF pages (cookies/token lifetime).

## Owner-reported live results (2026-10-04, from running the app; not page source)

- Party Name search with the name fields, with a birth-date range, and Case Number search with a birth date: each filled and ran (run #61 for the first); results came back.
- Attorney bar-number search without birth dates: worked after leftover fields were cleared (the portal restores the previous search, so stale values such as an old case number were being resubmitted).
- Leaving the portal in Party Name mode before an attorney or case-number search did not cause a "form did not load" failure.
- Submitting with the Advanced Filtering panel open (the scraper always opens it) works.
- Date Range with birth dates: not tested.
- Closing the Chrome tab mid-run ends the run with the "Chrome window or tab was closed" message.

## How to use this folder

1. Before writing or changing any scraper code that touches the Smart Search form, read `smart_search_form_excerpt.html` and quote the exact id/name you are using.
2. If the element you need is not in these files, ask the owner for its source. Do not write a selector from memory or by analogy.
3. When the portal changes, replace these files with newly pasted source and update the "Captured" date above. Do not hand-edit the HTML excerpts.
