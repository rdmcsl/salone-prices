# Phase 1 — security recovery and release gate

This branch repairs the overwritten SMS module and imports, eliminates hardcoded runtime credentials and default admin authentication, and requires a separate secret for inbound provider callbacks. Public admin HTML contains no key; protected APIs accept the header only. The subscriber statistics endpoint returns counts, not contact records. Test SMS is POST-only. Outbound messaging and price alerts are disabled by default.

## Immediate incident response (repository owner)
- Revoke/rotate the historical Twilio token and other potentially exposed credentials in the respective provider consoles. Removing a value from HEAD does not revoke it or erase Git history.
- Investigate usage, charges and logs; check Google service account and messaging/payment credentials. Do not paste credentials into GitHub issues or pull requests.
- Restrict public spreadsheet access; keep separate private subscriber and price data stores. Supply credentials via host secrets, not Git.
- Enable GitHub secret scanning/push protection if available, protect main using a pull request and required CI, and review historical secret cleanup separately. This branch does not change repository settings or rewrite history.

## Staging contract
- Set a strong unique ADMIN_API_KEY. The admin HTML shell is public but contains no data; sensitive APIs require X-Admin-Key. HTTPS, formal role-based authentication and rate limits are required before production.
- The CALLBACK_API_KEY is a shared secret checked against X-Callback-Key. Providers may not support custom headers; configure a trusted gateway that first verifies the provider's documented signature/identity, then injects the header. Do not expose a bypass. Direct callbacks lacking the header are denied. Provider integration is not verified.
- Orange Money rejects missing/invalid signatures and returns service unavailable even for signed notifications. Do not register a payment webhook or accept payments until provider contract, persisted order and currency/amount verification, idempotent transaction ledger, reconciliation and subscription extension are implemented. The 5/500 SLE configuration values are conversions of the prior old-Leone examples, not approved launch prices.
- Web signup deliberately returns service unavailable rather than claiming success without phone ownership/consent verification. USSD requires a verified gateway. Sheets still lacks transactional uniqueness.
- Keep ENABLE_OUTBOUND_MESSAGING, ENABLE_PRICE_ALERTS, and ENABLE_LEGACY_COLLECTION false. Messaging adapters are restored for testing, but actual provider compatibility, delivery receipts, consent and opt-out paths need staging validation. No real messages or payments are sent by CI.
- Legacy price writers are suspended pending immutable source-dated observations, unit/type validation, approvals and deduplication; unknown currency and USD without verified rate are rejected. Legacy sheet read/preview cannot establish freshness. No historical hardcoded cement defaults are merged into alerts. Do not treat previews as verified market prices.
- Setup/seed scripts can modify or clear sheets. Their CLI requires ALLOW_TEST_SHEET_SETUP=true; use only a disposable test sheet. Do not run against live data.
- Use a separate single worker for scheduler if later enabled; do not run inside each Gunicorn worker. Production needs durable job idempotency, provider sandbox tests, safe logs, backups and monitoring.

## Verification
Run python -m pytest -q and python -m compileall -q . with dependencies installed. CI executes these commands. Phase 2 integrates the source-dated verified data prototype and introduces durable storage. Production remains gated.
