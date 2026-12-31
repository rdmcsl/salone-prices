# Phase 8.1 staging operating instructions

## Deploy safely

1. Check CI on this stacked branch (based on Phase 8, not main).
2. From the checked-out branch on the trusted Windows machine run
   `.\.venv\Scripts\python.exe -m pricewatch.field_evidence`. Enter the
   external staging owner URL and the existing restricted operator and public
   read-only URLs only at hidden prompts. The command confirms staging owner
   identity, creates and validates a private database backup, and runs an
   additive migration (version 6). It creates a private evidence table and
   approved-only public projection, adding exact 25 kg rice, onion and salt
   packages to the catalogue. No production DB, changes to existing prices,
   or credentials in Git. Keep the backup private.
3. Register a direct survey source in the administrator portal:
   code `direct-field-survey`, name `Salone Price Watch direct field survey`,
   host `salone-price-watch-staging.onrender.com`. This is local field
   testimony, not WFP or NPRA. A different enrolled reviewer must approve the
   source using the existing pilot source-review procedure after checking
   collection methodology, market identity, units, consent and sharing rights.
   Do not approve without the actual checks.
4. Register the actual named Bo market and station using `pricewatch.field_admin
   site` (skip existing sites; check their exact codes first to avoid duplicates).
   For example, if not already registered and the survey locations are confirmed:
   `python -m pricewatch.field_admin site bo central-market "Bo City Central Market" market`
   and `python -m pricewatch.field_admin site bo bp "BP" station`.
   On the trusted owner connection, a different authorized admin can assign
   named sites to the intake administrator using the existing CLI:
   `python -m pricewatch.pilot assign INTAKE_ADMIN bo-site-central-market --administrator OTHER_ADMIN --orientation-complete --consent-confirmed`.
   Use the registered station code for the second assignment. Never share
   accounts or self-assign; the second authorized person must have a real account.
5. In the Render staging service only, set
   `PRICEWATCH_FIELD_EVIDENCE_ORIGIN=https://salone-price-watch-staging.onrender.com`
   and `PRICEWATCH_FIELD_EVIDENCE_SOURCE_CODE=direct-field-survey`.
   Retain existing secrets and public read-only configuration. Change the
   staging branch to the reviewed Phase 8.1 branch and deploy; verify service
   health and the portal before proceeding. Do not change main or enable the
   WhatsApp webhook merely for this manual feature.
6. Sign in to the administrator portal, choose Direct field report. Select
   actual observation date, named location, exact commodity/quantity and
   price(s) in NLe. Alternatively paste rows with exact header:
   `market_code,product_code,quotes_nle`. Multiple comparable raw quotations
   within one report are separated by `|`; these are retained in the private
   evidence register, and a median is computed without changing their units.
   This route accepts only actual retail quotes; do not use official national
   petroleum rates as local station prices. Reject unconfirmed dates, units,
   quantities and price types. Unknown package weights/volumes remain in the
   private intake notes until resolved. No invented data, backdating, or
   conversion of bulk packages to a direct per-kg retail quote.
7. A different enrolled reviewer signs in and opens Review queue. Inspect
   the internal field survey, corroborate each price with the actual reporter
   and approve only when the source, sharing rights, date, unit and amount
   are confirmed. Exact retries are deduplicated; a conflicting same-source
   date/market/product approval is blocked by the existing uniqueness
   constraint. For a correction, retain the earlier report and follow the
   existing explicit correction policy; the batch form does not supersede.
8. Refresh the public dashboard and choose the observation date. The result
   will appear through the existing approved-only projection. Follow the
   citation to see the original quotes and median. Keep missing Freetown
   prices missing; comparison requires identical package, date and price type.

Commodity photographs supplied by the user for visual illustration (pepper,
cassava, onions) are cropped to emphasize the products and stripped of
embedded metadata. They are not evidence of a specific price or of the
collection date, and no price is inferred from them.


## Phase 8.2 matched-only public data
An approved observation is retained even if the other city has not reported.
Public comparison, history, and CSV show only exact same-day, same-product,
same-package retail pairs, with sources; national official schedules do not
substitute for local prices. The dashboard defaults to the latest matched
observation date across all categories; previous matched dates remain available.
A new pair appears on refresh after independent approval, with no code change
or database migration. The index uses at least three matched products; weekly
changes require both cities to be matched exactly seven days earlier and
unchanged site sets for each city's change. No prices are seeded by this update.


Original-image policy (Phase 8.3): the public market gallery now serves the three supplied JPEGs byte-for-byte, in their original 765 × 1020 portrait dimensions. No crop, recoloring, generated or stock images are used. The source JPEGs contain no EXIF tags. Photographs illustrate commodities only and are not price evidence.
