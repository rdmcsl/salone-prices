# Phase 4 — staging deployment and five-market pilot
**Preparation only, no hosted resources created or production changes.** PR is stacked on Phase 3; prior release blockers remain. All operational data is initially empty. Suggested targets are two trained reporter assignments per market and 12 priority retail product/unit series per market per seven calendar days (60 market/product slots). Actual staffing, data collection and publish permission require local coordination.

## Pilot framework
See [market plan](pilot/market-plan.csv), [priority basket](pilot/priority-basket.csv), [field guide](pilot/field-guide.md), [onboarding template](pilot/reporter-onboarding-template.csv), [source review template](pilot/source-review-template.csv), [field price import template](pilot/field-price-template.csv), [weekly tracker](pilot/weekly-status-template.csv) and [unverified institutional candidates](pilot/source-candidates.csv). The CSVs are templates only; completed records belong in secure private storage, not this public repository. No prices, contacts, real assignments or registered sources are seeded.

### Pilot migration and role onboarding
Use a dedicated PostgreSQL database named exactly pricewatch_staging, never the production DSN. With schema owner credentials, run:
- python -m pricewatch.cli init
- python -m pricewatch.portal_accounts init
- python -m pricewatch.pilot init
Provision real accounts privately via Phase 3 account CLI after confirming identities. Only an enrolled administrator may assign enrolled reporters/admins to pilot markets; no self-assignment. Record orientation and consent privately; administrator runs:
```sh
python -m pricewatch.pilot assign REPORTER_ID bo --administrator ADMIN_ID --orientation-complete --consent-confirmed
python -m pricewatch.pilot unassign REPORTER_ID bo --administrator ADMIN_ID
```
All placeholders are operator IDs, not passwords. The CLI trusts the authorized operator invoking it; validate administrative identity at the operational level. App permissions enforce market assignments for web and CLI submissions when PRICEWATCH_PILOT_MODE=true.

### Verify source before use
Register a candidate in Phase 3 source registry. An independent enrolled reviewer/admin reviews the actual publication/evidence, date and market scope, currency/unit/type, methodology, licensing and public-sharing consent. Registration is not approval. Do not register unverified hostnames or private/tokenized URLs.
```sh
python -m pricewatch.pilot source-review SOURCE_CODE approved --reviewer REVIEWER_ID --reason "Documented source due diligence" --public-sharing-checked --methodology-checked
python -m pricewatch.pilot source-review SOURCE_CODE revoked --reviewer REVIEWER_ID --reason "Documented issue"
```
A portal registrar cannot approve their own registered source; CLI-created sources require separate documented independent due diligence. Source review events append rather than overwrite. Revoked or disabled sources cannot submit or approve new quotes; already approved historical observations remain available pending a documented correction/retraction policy. No direct source URLs were independently verified this turn. No source should be considered approved until the above procedure is completed.

## Staging-specific deployment
A dedicated staging image and optional Railway manifest are provided: Dockerfile.staging and railway.staging.toml. **Do not select the production Railway project or connect the production database**. Existing railway.toml is unchanged. In a separately named Railway staging environment/service, configure the GitHub Phase 4 branch and select railway.staging.toml (or specify Dockerfile.staging explicitly if custom configs are not available). Do not enable auto-deploy of main for this service. The image contains only the pricewatch package, dependencies and approved static JSON. It creates no resources and uses a non-root user. Legacy SMS, payment and old admin routes are not mounted.

Configure secret variables within staging only:
- PRICEWATCH_STAGING=true and PRICEWATCH_PILOT_MODE=true
- PRICEWATCH_DATABASE_URL: restricted private operator DSN to pricewatch_staging
- PRICEWATCH_SESSION_SECRET: distinct random secret of 32+ characters
- PRICEWATCH_TRUST_PROXY_PROTO=true only for tightly isolated HTTPS ingress with exactly one trusted terminating proxy (otherwise false)
- PRICEWATCH_PUBLIC_LIVE=false by default (reviewed static snapshot). To exercise live staging, use true and PRICEWATCH_PUBLIC_DATABASE_URL with a distinct restricted read-only identity on pricewatch_staging.
- ENABLE_OUTBOUND_MESSAGING=false, ENABLE_PRICE_ALERTS=false, ENABLE_LEGACY_COLLECTION=false
- Never configure real messaging or Orange Money credentials on the staging service.

Prefer private networking or access-controlled staging ingress. HTTPS operator access is mandatory. The staging application serves /live for process health and /ready for database/role/migration readiness. Invalid config, insufficient grants, schema owner/superuser runtime, wrong database names or failed readiness block the portal and public website. Readiness is cached per worker for at most 10 seconds for request guarding; /ready checks immediately. Diagnostic preflight prints only check labels, not secrets:
```sh
python -m pricewatch.staging_check
```
Use a privileged owner only for one-time initialization, separate from the web service. Add pilot read permissions to the Phase 3 restricted runtime role (DBA creates/owns roles, secret passwords are not in Git):
```sql
GRANT SELECT ON pricewatch.schema_version, pricewatch.pilot_assignments,
 pricewatch.pilot_source_status TO pricewatch_operator;
```
Runtime needs no pilot assignment or source-review mutation privileges; perform those through the private administrator CLI. Phase 3 grants must also be configured and verified. Public identity receives only schema USAGE and SELECT on public_quotes. Neither runtime role is schema owner, superuser, DB creator or role creator. Readiness checks essential grants, but a DBA must still verify the full least-privilege policy and backup/restore.

For local authorized staging deployment after migrations and role provisioning:
```sh
docker build -f Dockerfile.staging -t pricewatch-staging .
# Supply private settings through an operator-controlled ignored env file or service secret manager.
docker run --rm --env-file private-data/staging.env -p 127.0.0.1:8080:8080 pricewatch-staging
```
Local HTTP is for smoke of public/liveness only; portal requires HTTPS via a trusted local/test proxy. Do not place private data in the container. No automatic migrations on container startup so the release can fail safely. The Docker-specific ignore list copies no .env, private CSVs, database dumps or legacy application.

## Operational testing / acceptance
1. Run existing Python CI with a disposable PostgreSQL 16 test service; Phase 4 tests cover migration, assignments, source eligibility, refusals, review, coverage, staging readiness and isolation. Test credentials in CI are disposable, never real.
2. Build the staging Dockerfile; never push or deploy the image until approved. The container CI checks /live and that missing config returns 503.
3. Provision actual private staging, run preflight, confirm HTTPS and restricted grants. Run the read-only smoke script against the exact authorized staging HTTPS origin: python -m pricewatch.smoke https://YOUR-STAGING-HOST. It checks liveness/readiness, public HTML, approved JSON/CSV contracts, unauthenticated sign-in and absent legacy endpoints; no provider calls or mutations.
4. Using a designated disposable testing source/market in a separate test DB, confirm bad date/unit/currency, unauthorized market, unverified source, forged reviewer identity, self-review, duplicate and correction behavior. Do not seed fictitious prices into a live pilot database. Test genuine pilot observations only after review and permission.
5. Confirm responsive browser rendering, keyboard navigation, access-protected routes, CSV safety, reviewer role and source revocation, database backup/restore, rollback to previous staging image, error monitoring and log redaction.
6. Go/no-go: successful CI/preflight/smoke, restricted credentials, no leaked secrets, approved sources and trained reporters, evidence verification, backup/restore and visual QA. First-week target is a proposed 60 distinct approved retail market/product slots; no fabricated observations or pressure to submit unsupported prices. Use partial coverage explicitly if data unavailable.

## Private operating report
Run python -m pricewatch.pilot status or navigate to /price-watch/portal/pilot as reviewer/admin. Per-market counts: active enrolled assignments, approved priority retail series in latest seven days, missing products, and pending reviews; verified source count. Target vs actual. Contact info and private review reasons never appear publicly. 
