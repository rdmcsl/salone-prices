# Phase 3 — public dashboard and enrolled reporting portal

**Staging PR on top of Phase 2.** No hosting, credentials, payment activation, SMS or live observations are provisioned by this branch. Do not merge before Phase 1 and Phase 2 have been reviewed.

## Public website
The Flask root redirects to /price-watch/. The dashboard is mobile-responsive, and includes search, district/market/category/type filters, current and historical price views, summary metrics, table pagination and price sorting, comparable series chart with an accessible numeric table, public citation links, and full approved history CSV. No data is invented. The dashboard's default JSON is the Phase 2 manually published static export, initially empty. Dates and baseline semantics are as described in Phase 2. A read-only publication option can be explicitly activated; a failed DB snapshot returns unavailable instead of pretending stale data is live. The unverified queue, reporter usernames, passwords and private review reasons never enter the public projection.

## Stage with PostgreSQL and HTTPS
1. Provision dedicated private PostgreSQL, backup and firewall/network controls per Phase 2. Set PRICEWATCH_DATABASE_URL with a schema owner for one-time migration only. Run:
   - python -m pricewatch.cli init
   - python -m pricewatch.portal_accounts init
2. With the owner CLI, create accounts interactively:
   - python -m pricewatch.portal_accounts create REPORTER_ID reporter
   - python -m pricewatch.portal_accounts create REVIEWER_ID reviewer
   - python -m pricewatch.portal_accounts create ADMIN_ID admin
   - python -m pricewatch.portal_accounts reset USER_ID
   - python -m pricewatch.portal_accounts disable USER_ID
   - python -m pricewatch.portal_accounts enable USER_ID
   Choose distinct nonpersonal usernames. Passwords are prompted, never flags; 12–128 characters, scrypt-hashed, no default users. Revoke sessions with disable/reset. Do not share user accounts. Use a password manager and distinct strong passwords. No public registration.
3. Configure a **restricted portal operator** as runtime PRICEWATCH_DATABASE_URL; not the migration owner. A DBA must separately create the role/login and securely supply its credentials. Illustrative PostgreSQL grants to existing role pricewatch_operator:
   - GRANT USAGE ON SCHEMA pricewatch TO pricewatch_operator;
   - GRANT SELECT ON pricewatch.districts, pricewatch.markets, pricewatch.products, pricewatch.sources, pricewatch.observations, pricewatch.portal_users, pricewatch.portal_login_attempts, pricewatch.portal_audit TO pricewatch_operator;
   - GRANT INSERT ON pricewatch.sources, pricewatch.observations, pricewatch.review_events, pricewatch.portal_login_attempts, pricewatch.portal_audit TO pricewatch_operator;
   - GRANT UPDATE (enabled) ON pricewatch.sources TO pricewatch_operator;
   - GRANT UPDATE (status) ON pricewatch.observations TO pricewatch_operator;
   - GRANT UPDATE (session_version) ON pricewatch.portal_users TO pricewatch_operator;
   - GRANT UPDATE, DELETE ON pricewatch.portal_login_attempts TO pricewatch_operator;
   - GRANT USAGE ON SEQUENCE pricewatch.observations_id_seq, pricewatch.review_events_id_seq, pricewatch.portal_audit_id_seq TO pricewatch_operator;
   PostgreSQL row locks using SELECT FOR UPDATE/SHARE require update privileges on at least one column of the locked table. Verify the above grants on staging using the restricted role. Do not grant DELETE of observations or review/audit history. Run account CLI with separate owner credentials, not the web role. Never grant schema creation to runtime.
4. Set PRICEWATCH_SESSION_SECRET to a strong independent random value at least 32 characters; all workers share the secret through the hosting secret manager. The portal fails closed without a session secret and runtime DSN. Portal routes deny plain HTTP. If the hosting proxy terminates TLS, enable PRICEWATCH_TRUST_PROXY_PROTO=true only when there is exactly one trusted ingress setting X-Forwarded-Proto and the backend is inaccessible directly. Serve via HTTPS; cookies are Secure, HttpOnly and SameSite Strict, with an 8-hour session and no automatic refresh. Logout increments account session version and revokes all its sessions; reset/deactivation does likewise. CSRF tokens protect login, logout, source changes, submissions and review actions. Role and account status are checked on every private request. Login attempts are throttled by keyed identifier and remote address (fixed 15-minute window, 8 attempts/account; 30/client; reverse proxy may share an address — configure trusted ingress/rate limits correctly, do not blindly trust forwarded IP headers). Add production edge rate limits, monitoring, account recovery and MFA/SSO before internet-facing operation.
5. Default static snapshot is manual publication. To enable live approved-only publication after stakeholder approval, create a separate read-only database identity. Example (role already provisioned by DBA):
   - GRANT USAGE ON SCHEMA pricewatch TO pricewatch_public;
   - GRANT SELECT ON pricewatch.public_quotes TO pricewatch_public;
   Do not grant SELECT on private base tables or other schemas. Set PRICEWATCH_PUBLIC_DATABASE_URL to the read-only role and PRICEWATCH_PUBLIC_LIVE=true. It opens read-only transactions with query timeout and never uses the portal DSN. Test the privilege boundary. Approved observations appear on subsequent public fetch; disable this setting for manual snapshot publishing. Public source names and evidence URLs must never contain personal or secret information. Disable source stops new submissions/approval; existing approved historical evidence is retained, and corrections/revocation require explicit review policy.
6. Keep legacy messaging, payments and legacy price writers disabled per Phase 1.

## Web workflows
- Reporter: sign in, choose registered market, product+package, observation date, price, currency, type and registered public evidence link; submit pending, view own statuses. Correction references original ID. No private uploads or arbitrary evidence hosting: field reporters must use an authorized public evidence link. Forms use canonical units inferred server-side.
- Reviewer: see only other operators' pending observations, inspect evidence and enter private reason; check public sharing confirmation for approval; reject discrepancies. DB transaction preserves prior corrections and logs review event.
- Administrator: submit, review others, register/enable/disable sources, view enrolled account list and recent audit events. Account provisioning/revocation remains a private CLI task. No one can self-approve, even admin.
- Public: no authentication needed to explore/download approved data. No live data by default; only static approved export or explicit read-only projection. No automatic discovery or publication job added.

## Verification
Run python -m pytest -q. Phase 2 CI uses disposable PostgreSQL 16 and now executes portal tests too, including role boundaries, CSRF, session revocation, pending privacy, independent approval, public output and rejected data. Set PRICEWATCH_TEST_DATABASE_URL only to a disposable database named pricewatch_test for local integration tests. Run node --check pricewatch/web_static/dashboard.js. No real provider calls made by tests.

## Remaining release gates
Provision actual staging database and restricted roles, rotate historical exposed credentials, verify actual source licensing and field process, test pilot reporter/reviewer identities, HTTPS, backup/restore, remote CI, accessibility and load; public dashboard currently loads complete approved history so add bounded queries/pagination before larger national scale. Restricted role grants were tested on disposable PostgreSQL; production role grants need live DBA sign-off. Browser visual validation remains a staging check (the local browser executable was unavailable). Phase 3 does not activate SMS, paid subscriptions, field-photo uploads or automatic press/social publishing.
