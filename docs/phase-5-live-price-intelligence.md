# Phase 5 — Live price intelligence (staging PR)

## What is new

Two real source-specific adapters, one-shot scheduled collector, explicit national official scope,
independent exact-file batch review, source links on both comparison dates, absolute NLE and
percentage weekly change, and a historical-first dashboard when the current week is empty.
No automatic approval, production writes, new hosted services, or real outbound messages.
Phase 4's restricted runtime and separate public projection remain mandatory.

### Actual public source data retrieved on 21 December 2026

* **World Food Programme Price Database via HDX**:
  [Sierra Leone Food Prices](https://data.humdata.org/dataset/wfp-food-prices-for-sierra-leone),
  [CSV resource](https://data.humdata.org/dataset/93388727-fdb4-4eb7-8775-9b5b30ae78fa/resource/9249a9f4-6e27-4d52-8603-df302ef862eb/download/wfp_food_prices_sle.csv).
  HDX identifies the dataset as CC BY-IGO, updated weekly with predominantly monthly observations.
  The retrieved resource has 23,104 rows (2012-02-15 to 2026-09-15). 198 explicitly matched
  2026 actual retail observations (11 series × 2 markets × 9 months) are included as
  **unapproved candidates**. WFP reports old SLL, even in 2026; its explicit currency and USD
  cross-check (e.g. Freetown rice 16,000 SLL / 0.66 USD on 2026-09-15) support dividing
  by 1,000 exactly once. Do not convert per-kg quotes to 50 kg bag prices.
  The source's Bo market row is in Bonthe district; exclude until resolved with the publisher.
  Bombali and Kono district labels are not assumed to be Makeni/Koidu. Only official exact
  market matches Freetown and Kenema are used.
* **National Petroleum Regulatory Authority**:
  [official homepage](https://pra.gov.sl/), linked from [Ministry of Trade and Industry](https://moti.gov.sl/).
  The official price panel displayed effective date 28 October 2026, prices in NLe per litre:
  petrol 40, diesel 45, kerosene 44.24, fuel oil 33.59. These are official national prices,
  not December observations or local market quotes. The homepage is mutable: retain a dated
  source capture and hash privately on each run. The [archive](https://pra.gov.sl/archive)
  contains earlier pricing regime PDFs; archive PDFs require manual extraction/review until
  a tested document-specific adapter exists. No inference from the headline change badges.
* Official/local discovery: optional Tavily search returns **private unverified leads** for
  ministry, Statistics Sierra Leone, FAO, WFP and local media. It does not assert unsupported
  prices. No verified December retail prices, cement prices, or local press quotes were found
  in this implementation; do not claim complete coverage.

Evidence CSVs and manifests are in [phase5-evidence](pilot/phase5-evidence/), with explicit
source URLs, source dates, original denominations and SHA-256 of raw downloads. These public
source extracts contain no private reporter information; they are not the approved dashboard
snapshot. WFP source attribution and terms must accompany reuse. NPRA factual figures are
cited, not copied artwork or website text. Independent review of licensing and evidence
is still necessary before publication. Do not treat an official posted effective rate as
a field-verified current price.

## Staging migration and account setup

1. Back up the staging DB; run Phase 4 smoke and confirm access to the staging DB only.
   With the existing **owner DSN**, in a private console at the reviewed Phase 5 checkout:
   `python -m pricewatch.phase5_init`. Version 4 adds two products (vegetable oil, fuel oil)
   and a special national reporting area/market. It is NOT a 17th district or sixth pilot
   market; it is official-only and excluded from pilot coverage. Migration is re-runnable.
   Phase 5 readiness requires version 4. Never run owner credentials in Render web service.
2. Enroll a dedicated reporter and distinct reviewer using Phase 3 account CLI. An admin
   assigns that reporter to freetown, kenema, national, after orientation and consent:
   `python -m pricewatch.pilot assign REPORTER_ID MARKET --administrator ADMIN_ID --orientation-complete --consent-confirmed`.
   Do not self-assign; use existing real authorized operator IDs, not placeholders.
3. Register the verified public hosts using the owner/authorized CLI:
   ```sh
   python -m pricewatch.cli source-add wfp-hdx "World Food Programme via HDX (CC BY-IGO)" data.humdata.org
   python -m pricewatch.cli source-add npra-sl "National Petroleum Regulatory Authority (Sierra Leone)" pra.gov.sl
   ```
   Independent due diligence for each source via Phase 4 source-review command, with
   actual reason and both methodology/public-sharing confirmations. No source or actor
   is automatically approved or created. Source URL must use exact registered host.
4. Configure a restricted staging operator DSN in the private collector environment;
   PRICEWATCH_STAGING=true, PRICEWATCH_PILOT_MODE=true. Run initial import:
   ```sh
   python -m pricewatch.daily --since 2026-01-01 --output-dir private-data/collection --submitter REPORTER_ID
   ```
   Without --submitter it only generates candidate CSVs and manifest; no DB is accessed.
   To use archived CSV candidates, after reviewing evidence:
   `python -m pricewatch.cli import-csv docs/pilot/phase5-evidence/wfp-2026-candidates.csv --submitter REPORTER_ID`
   and repeat for NPRA candidates. Always verify staging/pilot environment before CLI import.
   Never infer source identity, amount, scope or units from unrelated data.

## Independent review and publication

A reviewer examines each observation in the cited source, source date, exact market,
units, original currency, normalized price, and sharing permission. Pending rows stay
invisible to the public. Review individually through the authenticated portal; or, only
after inspecting every record in a file, the independent reviewer can use:
```sh
python -m pricewatch.phase5_review private-data/collection/YYYY-MM-DD/wfp.csv --reviewer REVIEWER_ID --reason "Document actual evidence and license review" --evidence-checked --public-sharing-checked
```
The exact fingerprints must match existing observations; conflicts, missing rows, self-review
or invalid source roll back the batch. Re-running an already approved matching batch is a no-op.
Never blindly approve all pending records. Use regular correction workflow for revised source
values, with explicit supersedes_id rather than overwriting an approved observation.

## Render staging integration (manual release gate)

Keep the existing web service and database unchanged until PR review and migration. Create
a distinct non-owner login (DBA-generated password stored in secret manager), grant only
USAGE on pricewatch and SELECT on pricewatch.public_quotes, following Phase 3/4 least privilege.
No SELECT on observations, private users, audit, reviews, leads, assignments or login tables.
Verify grants and no write privileges; no real password or DSN in terminal output/screenshots.
Set PRICEWATCH_PUBLIC_DATABASE_URL to the new **internal** read-only DSN and
PRICEWATCH_PUBLIC_LIVE=true; operator connection remains separate. Point the staging web
service at the reviewed Phase 5 branch, with Dockerfile.staging, /ready, auto-deploy disabled,
existing staging/pilot flags and legacy messaging flags false. Public JSON is fetched without
caching and reads approved-only database projection in a read-only transaction. On error it
returns unavailable, never fabricated fallback prices. Run:
```sh
python -m pricewatch.smoke https://salone-price-watch-staging.onrender.com
```
Verify public JSON/history, restricted roles, HTTPS admin/reporter/reviewer login, actual
approved price citations, and rollback by switching to prior image/branch and disabling live
public mode. Migration is additive. Do not merge main or publish without go/no-go.

## Schedule and maintenance

Run daily as one standalone scheduled job (Windows Task Scheduler or a separately authorized
Render cron service), never inside Gunicorn. Use the same reviewed source branch and restricted
staging secrets. Command:
```sh
python -m pricewatch.daily --output-dir private-data/collection --submitter REPORTER_ID
```
Default rolling 365-day window catches delayed data; repeated quotes deduplicate. Add
--discover only if an authorized Tavily API key is configured (may incur provider fees).
Keep evidence/manifest archives in restricted durable storage; Render cron filesystem is
ephemeral, so do not use it as the only evidence archive. The collector works without a
Tavily key when discovery is omitted. Nonzero exit means review source/schema changes or
configuration; do not auto-publish or substitute fabricated prices. After approved
records, the live dashboard refreshes on subsequent loads. Historical records are shown
when no recent prices exist. Weekly comparison uses 7-day windows, not monthly values,
and shows both source dates and citations; no comparable prior-week record = baseline.

## Verification

Executable tests include source ID/geography, explicit currency normalization, duplicate
and conflict handling, exact source unit, national official constraint, dated NPRA parser,
weekly comparison, and privacy. Existing disposable PostgreSQL CI also exercises Phase 5
migration, review gates and public projection. No tests target the live staging DB.
