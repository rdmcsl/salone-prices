# Phase 2 — verified price collection and historical records

**Stacked on Phase 1 recovery. Staging only.** The existing 2027 prototype's research discovery, seven-day comparison and public dashboard are integrated behind an independent PostgreSQL observation pipeline. Legacy messaging, payment and Google Sheets write gates are unchanged. No automatic public publishing, scraping, SMS or paid operations.

## Architecture
```
Approved source registry / field observations / old CSV (private)
    -> validation and pending observations (PostgreSQL)
    -> independent review -> approved / rejected
    -> corrections reference original approved ID, supersede without deleting facts
    -> public projection -> reviewed JSON -> static dashboard
Search API -> private research leads -> manual verification -> CSV (never direct publication)
```

Schema v1 covers 16 districts, five pilot markets, 22 product/unit combinations, explicit public source registry, immutable original observation facts, original and normalized currency, review events and private discovery leads. The database begins with no price observations and no enabled sources until an operator registers one.

## Setup and deployment

Install requirements on Python 3.12. Provision a **dedicated private PostgreSQL database**; set PRICEWATCH_DATABASE_URL using your hosting secret manager, SSL for remote connections, backups and restricted network access. Never put database credentials in Git. Set up a restricted operator account and a separate read-only export account using database grants; schema owner credentials should not be used by the public web app. The CLI trusts enrolled operators: operator IDs are audit labels, not authenticated identities. Implement organization-level identity, separate database roles and a formal reviewer UI before production. A database owner can override triggers, so backups and access controls are required.

Initialize using `python -m pricewatch.cli init`. It is safe to rerun on the dedicated database for v1; this is not an automatic cross-version migration system. Phase 1 web app does not connect to this database.

Register a **verified public source** using `python -m pricewatch.cli source-add SOURCE_CODE "Public organization label" VERIFIED_HOST`. Replace placeholders after checking licensing, public access, currency, units and reliability. Exact host matching is required; submission must use a public HTTPS evidence URL without query/fragment or credentials. Do not register private documents, contributor names, personal information or token-bearing URLs for public export.

## Collection

Use the header-only `docs/price-watch/import-template.csv`. Place actual CSVs under ignored `private-data/`, outside the published docs. Fields:
- date: actual observation date YYYY-MM-DD, not fetch date.
- product_code, market_code: exact catalogue entries in pricewatch/catalog.py. Variant and package size are distinct.
- unit: must equal the product's canonical unit, e.g. 50 kg bag vs kg.
- price, currency: positive exact decimal with explicit SLE or old SLL; SLL / 1000. No inferred currency or USD conversion; precision up to 6 decimal places.
- price_type: retail, wholesale, official (not interchangeable).
- source_code and source_url: registered exact host and public evidence.
- supersedes_id: blank except deliberate correction of an approved quote with same product, market, price type, source and date.

`python -m pricewatch.cli import-csv private-data/observations.csv --submitter reporter01`

The whole transaction rolls back if any row is invalid; exact repeats are deduplicated. Import does not approve records. Existing prototype CSVs may be explicitly converted with `--prototype-source SOURCE_CODE` only after matching each product/unit/market; old reviewer labels are ignored, rows are still pending. The old prototype was empty at audit time.

`python -m pricewatch.cli pending` (private output; do not post to GitHub or public logs).

Another enrolled operator checks the actual source, date, market, unit, type, amount and public sharing permission, then runs:
`python -m pricewatch.cli review OBSERVATION_ID approved --reviewer reviewer01 --reason "Source evidence checked and public sharing approved"`
or use rejected and a private reason. Self-review is blocked by identifier comparison, not identity enforcement. One approved quote per source, product, market, price type and date. Corrections must reference the original; the prior quote is superseded in the same transaction and both review events persist. No destructive editing. Unlinked conflicting approvals fail the uniqueness constraint.

Optional `python -m pricewatch.cli discover` adapts the prototype's Tavily search queries. Set TAVILY_API_KEY securely; it performs a paid/authorized API search only when explicitly invoked. Leads are stored privately; `leads` lists them. No source is automatically registered or price automatically extracted. Structured feeds should be downloaded by authorized operators and manually mapped to CSV until source-specific adapters are verified. No source API has been tested live.

## Export and dashboard

`python -m pricewatch.cli export --output private-data/prices.json`

Review the generated export for correct and public-safe evidence, then manually copy the **approved-only** JSON to docs/price-watch/prices.json in a PR. Do not copy private CSVs, queue data, actor IDs or review notes. The snapshot includes normalized prices, district, market, product/type, date, and public evidence links; actor IDs, notes and original private fields are excluded. A daily series is a median of distinct approved source quotes for that observation day. The current window is seven days ending at as_of; compare the latest daily value with latest in the preceding 7 days. No prior comparison -> BASELINE. All approved daily series remain in history; old observations are clearly historical. As-of is an observation-date filter under current review status, not time-travel as of past approval events.

`python -m http.server 8000 --directory docs/price-watch` previews the original prototype design with the new snapshot contract. It starts empty; no claim of live coverage. GitHub Pages or hosted public CDN is a separate publishing decision.

## Tests

`python -m pytest -q` runs unit and Phase 1 regression tests. PostgreSQL integration tests require **a disposable test database** set via PRICEWATCH_TEST_DATABASE_URL; they create and drop the pricewatch schema and must never point at a live database. CI starts a disposable PostgreSQL 16 service. Local production configurations and provider integrations are not used by tests.
