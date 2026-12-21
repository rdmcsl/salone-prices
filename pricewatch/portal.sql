-- Phase 3 additive migration (run after Phase 2 bootstrap).
CREATE TABLE IF NOT EXISTS pricewatch.portal_users (
    username text PRIMARY KEY CHECK (username ~ '^[a-z0-9][a-z0-9_.-]{0,63}$'),
    password_hash text NOT NULL,
    role text NOT NULL CHECK (role IN ('reporter','reviewer','admin')),
    enabled boolean NOT NULL DEFAULT true,
    session_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS pricewatch.portal_login_attempts (
    bucket text PRIMARY KEY,
    attempt_count integer NOT NULL,
    window_start timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS pricewatch.portal_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL,
    action text NOT NULL,
    target text NOT NULL DEFAULT '',
    happened_at timestamptz NOT NULL DEFAULT now()
);
DROP TRIGGER IF EXISTS immutable_portal_audit ON pricewatch.portal_audit;
CREATE TRIGGER immutable_portal_audit BEFORE UPDATE OR DELETE ON pricewatch.portal_audit
FOR EACH ROW EXECUTE FUNCTION pricewatch.immutable_review();
CREATE OR REPLACE VIEW pricewatch.public_quotes AS
SELECT o.observed_on,o.product_code,o.market_code,o.price_type,o.price_sle,
       o.source_code,o.evidence_url AS source_url,s.name AS source_name,
       p.name AS commodity,p.category,p.unit,m.name AS market,d.name AS district
FROM pricewatch.observations o
JOIN pricewatch.products p ON p.code=o.product_code
JOIN pricewatch.markets m ON m.code=o.market_code
JOIN pricewatch.districts d ON d.code=m.district_code
JOIN pricewatch.sources s ON s.code=o.source_code
WHERE o.status='approved';
INSERT INTO pricewatch.schema_version(version) VALUES (2) ON CONFLICT DO NOTHING;
