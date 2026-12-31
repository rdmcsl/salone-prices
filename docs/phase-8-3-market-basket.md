# Phase 8.3 — recurring field market basket

The administrator Direct field report page now starts with a categorized,
mobile-friendly entry form. Choose the actual observation date, named food
market and fuel station; fill only the observed prices. Multiple equivalent
quotations within the same product/site/date can be separated with / or |.
The existing evidence register preserves each quote and calculates its median.
No data is seeded. No duplicate product codes or observations are created.
The existing single-price and CSV forms remain available for other products.

Sixteen priority package entries: three vegetable oil packages, salt (25 kg),
two onion packages, three pepper packages, imported rice (50 kg and 25 kg),
native (ruff) rice (cup), maize (cup), petrol, diesel and kerosene (litre).
Existing codes are reused for the seven known exact packages. Nine new codes
record the quoted local measures without converting them to kg or litres.
Those nine are eligible for private data entry and verification but excluded
from public matched comparisons until standardized common weight/volume is
confirmed in both cities. Full bags with unknown weight are not treated as
25 or 50 kg. The existing public dashboard requires same date/product/package
pairs and independent approval; national fuel schedules are not local quotes.

## Staging upgrade
From the updated branch, using the existing local Python environment:
`python -m pricewatch.market_catalogue`
Paste the external staging OWNER database URL at the hidden prompt.
The migration checks staging identity and privileges, creates a validated
backup, inserts the nine package definitions idempotently, and aborts on
catalogue conflicts. It does not change privileges or prior observations.
Existing Phase 8.1 schema version 6 is required; this records version 7.
The form can preview before migration; new package inputs require installation.

Deploy the Phase 8.3 branch to the existing staging service only. Do not
merge main. The direct survey source still needs independent approval, and
the intake administrator must be assigned to actual registered sites by a
different authorized administrator. No auto-approval or self-assignment.
Raw user reports should be entered in the private portal, not committed to Git.

## Phase 8.4 public city reports
The project owner explicitly authorized public display of the December 30, 2026
Bo field report separately from independently approved prices. The site
publishes that dated bulletin with original quotations, price ranges, medians,
and named market/station, marked field-reported and not independently verified.
It is a public editorial bulletin, not a database observation or automatic
approval. No private staff identities or messages are stored in the bulletin.
The city-only approved tables read the existing public-approved snapshot
independently by package/location, with date, source and age. National schedules,
Kenema, unapproved database submissions and fuel oil are excluded. The verified
comparison and history APIs remain matched-only and never consume the bulletin.
Uncalibrated local units do not enter the index. The underlying catalogue
migration, assignments and independent source approval still apply to recurring
GUI capture; a new user-authorized bulletin is not automatically published
from the private review queue.
