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
