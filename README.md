# SaloneMarket / Salone Price Watch 2027

Flask-based Sierra Leone market price and subscription service. **Phase 1 is a staging recovery, not a production launch.**

- [Phase 1 security and deployment checklist](docs/phase-1-security.md)
- Python 3.12, Flask, Google Sheets, provider adapters and standalone scheduler.
- Public registration page is available, but web signups and payment activation are intentionally unavailable pending verified phone ownership and a durable payment ledger.
- Legacy price collection writes are suspended; use the forthcoming source-dated, verified observation pipeline.

## Local verification

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
python -m compileall -q .
python app.py
```

Open `http://localhost:5000/health` for the liveness endpoint. Set distinct strong random `ADMIN_API_KEY` and `CALLBACK_API_KEY` in the environment for local staging. Access admin APIs via the `X-Admin-Key` header. No real API credentials are required to run tests. Do not add secrets or personal records to Git.

Railway starts only the web service. A scheduler, if approved after verification, must be a single separate worker running `python scheduler.py`. Do not enable either service for production until the checklist is satisfied.

## Phase 2: verified price observations

The [Phase 2 operator runbook](docs/phase-2-pricewatch.md) describes PostgreSQL initialization, source registration, imports, independent reviews, corrections, private research leads and verified-only exports. The integrated static dashboard is in `docs/price-watch/`; it starts empty and can be previewed with `python -m http.server 8000 --directory docs/price-watch`.

No real prices, credentials or production database are provisioned by this branch.

## Phase 3: public website and enrolled operator portal

Run `python app.py` and open `/price-watch/` (the root redirects here). The public dashboard works with the empty or manually published snapshot by default. Enable the separate read-only approved-quotes projection only after configuring and reviewing a private database. For accounts, role permissions, migration and secure HTTPS staging, see the [Phase 3 runbook](docs/phase-3-portal.md). Legacy signup and messaging/payment routes remain gated as in Phase 1.

## Phase 4: staging and five-market pilot

See the [staging and pilot operating runbook](docs/phase-4-staging-pilot.md) for the isolated Docker/Railway deployment configuration, migration, reporter onboarding, independent source verification, pilot templates, readiness checks and operational smoke test. The existing production manifest is unchanged; no automatic deployment or live price seeding takes place.


## Phase 5: live price intelligence (staging)

See [Phase 5](docs/phase-5-live-price-intelligence.md) for the WFP/HDX and NPRA
adapters, actual source-dated candidate observations, staging catalogue migration,
daily collection command, verification workflow and separate read-only Render projection.
Candidate prices are not approved merely by being included in the repository.

## Phase 6: city comparison dashboard

The public homepage at `/price-watch/` compares Bo, Freetown and Kenema side-by-side.
The historical series, filters and weekly trend charts remain at `/price-watch/history/`.
The existing read-only public database and approved-only API are unchanged; no schema
migration or new credentials are required. The CSV export at `/price-watch/api/comparison.csv`
includes every selected product and city, the observation date, quoted NLe, status and evidence.

The default date is the latest available local retail observation in the selected category.
Only identical catalogue products, units, observation dates and retail price types are compared.
An index is an equally weighted mean of matched price ratios relative to Freetown = 100,
with at least three matches. It is not CPI and each city's basket may differ.
Seven-day changes require a matching observation exactly seven days earlier.
Missing prices remain missing; no forward filling, extrapolation or national-to-city copying.
Official petroleum schedules appear separately with their effective dates.

Bo requires independently verified, correctly located local observations before values can
appear. The WFP data excluded from Phase 5 for geographical ambiguity remains excluded.

The dashboard includes a shareable dated report link, WhatsApp sharing, CSV exports and an
optional sponsorship/partnership link. Set `PRICEWATCH_SPONSOR_URL` to an approved HTTPS
landing page only when a real partner/contact destination exists; otherwise the link is hidden.
No payments, ads, tracking or paid subscriptions are switched on by this branch.

Deploy to isolated Render staging only after checks pass. Keep the Phase 5 environment and
read-only role, change the staging branch to the reviewed Phase 6 branch, then verify the
dashboard, citations, CSV and previous history route. No migration is necessary.


## Phase 7: Sunday field surveys

- Staff use a registered Sierra Leone telephone number **and a password** at
  `/price-watch/portal/login`; they land at `/price-watch/portal/sunday`.
  Existing staff/reviewer/admin usernames remain valid. No SMS OTP or self-registration is enabled.
- Configure a stable, separate random secret of at least 32 characters,
  `PRICEWATCH_STAFF_PHONE_KEY`, in Render and in the trusted owner provisioning session.
  Keep it secret and backed up: changing it without a re-enrollment plan breaks phone sign-in.
  Telephone numbers are prompted without echo and converted to keyed opaque account identifiers;
  the raw number is not written to the price database, logs, public data or URLs by this workflow.
- Use a staging owner connection for provisioning, not the restricted web or public role.
  No schema migration is needed. Use real names of public commercial sites (no personal data)
  and verify their city boundaries before entering them. Register each actual named site
  and enroll the appropriate staff after consent and orientation. The following are command
  **templates**, substitute verified site labels and slugs, not fictional production locations:

  ```sh
  python -m pricewatch.field_admin site bo market-slug "Verified market name" market
  python -m pricewatch.field_admin site freetown station-slug "Verified station name" station
  python -m pricewatch.field_admin enroll bo-site-market-slug --administrator admin --orientation-complete --consent-confirmed
  python -m pricewatch.field_admin assign freetown-site-station-slug --administrator admin --orientation-complete --consent-confirmed
  ```

  Assign the same reporter to other locations only if they really visit those locations. For
  new reporters use enroll, for existing phone reporters use assign. The same CLI supports
  reset, disable and enable. Existing verified source registration and independent source review
  are required for local field evidence. Staff must use an approved public HTTPS evidence page
  covering all submitted quotes at that site/date (e.g., a consented dated survey sheet).
  Do not reuse WFP/NPRA evidence as proof of local staff observations, fabricate evidence, or
  upload private documents; this version does not host receipts or photographs.
- Every Sunday in Sierra Leone, staff survey their assigned location, enter prices in NLe,
  leave unknown values empty, and submit one basket per site. The date defaults to the latest
  Sunday, and late submission is allowed only for actual Sunday observations. Field submissions
  are retail-only and pending until a different authorized reviewer checks the evidence.
- The comparison dashboard displays named site quotations, city-level median of site prices,
  percentage and NLe differences versus Freetown, and a separate local petroleum comparison.
  There is no imputation of national prices into city retail records, and no weekly changes
  when named-site membership differs. Existing city aggregate sources are fallback only when
  no named-site observations exist on the same date. A matched date is needed in both cities.
  Plan concurrent Sunday collection in Bo and Freetown only.
- Deployment requires the normal isolated staging checks, new secret and actual site/reporting
  assignments. Existing Phase 5 read-only public database role and historical data are unchanged.



### Phase 7 scope refinement: Bo and Freetown

The public homepage and comparison CSV now focus on **Bo and Freetown**, with
Freetown = 100 as the reference for same-day matched product prices. A single
named market is sufficient; at least three matched products are required for
a basket index, not three markets. A Bo quote must be attached to a real
registered named site; anonymous city-level Bo records do not qualify for
the comparison. The exact quoted market or station is displayed next to each
price and in the CSV. Older Freetown city-level sources are marked as having no
named market. Kenema is excluded from public comparisons and public history; its existing underlying records are retained for audit.

Sunday staff forms now focus on assigned Bo and Freetown sites. Register the
actual market names with the owner provisioning CLI before enrollment;
do not invent market names or prices. For example, use the site subcommand
with the city `freetown` and the real market slug and name.

Fuel oil is removed from the public dashboard, public history/API CSV and
staff submission choices. Existing approved fuel-oil observations remain
unchanged in the database for audit and historical preservation. Petrol,
diesel and kerosene remain, with local quotes distinguished from national
official rates.

