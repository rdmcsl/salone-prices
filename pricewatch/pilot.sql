-- Additive v3 migration. No real users, sources or observations are seeded.
CREATE TABLE IF NOT EXISTS pricewatch.pilot_assignments (
    username text NOT NULL REFERENCES pricewatch.portal_users(username),
    market_code text NOT NULL REFERENCES pricewatch.markets(code),
    assigned_by text NOT NULL REFERENCES pricewatch.portal_users(username),
    orientation_completed boolean NOT NULL,
    consent_confirmed boolean NOT NULL,
    active boolean NOT NULL DEFAULT true,
    assigned_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (username,market_code),
    CHECK (username <> assigned_by),
    CHECK (orientation_completed AND consent_confirmed)
);
CREATE TABLE IF NOT EXISTS pricewatch.pilot_source_reviews (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_code text NOT NULL REFERENCES pricewatch.sources(code),
    reviewer text NOT NULL REFERENCES pricewatch.portal_users(username),
    decision text NOT NULL CHECK (decision IN ('approved','rejected','revoked')),
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 1000),
    public_sharing_checked boolean NOT NULL,
    methodology_checked boolean NOT NULL,
    reviewed_at timestamptz NOT NULL DEFAULT now(),
    CHECK (decision <> 'approved' OR (public_sharing_checked AND methodology_checked))
);
CREATE INDEX IF NOT EXISTS pilot_source_latest
 ON pricewatch.pilot_source_reviews(source_code,id DESC);
DROP TRIGGER IF EXISTS immutable_pilot_source_review ON pricewatch.pilot_source_reviews;
CREATE TRIGGER immutable_pilot_source_review BEFORE UPDATE OR DELETE ON pricewatch.pilot_source_reviews
FOR EACH ROW EXECUTE FUNCTION pricewatch.immutable_review();
CREATE OR REPLACE VIEW pricewatch.pilot_source_status AS
SELECT s.code,s.name,s.host,s.enabled,r.decision,r.reviewed_at
FROM pricewatch.sources s
LEFT JOIN LATERAL (SELECT decision,reviewed_at FROM pricewatch.pilot_source_reviews
                   WHERE source_code=s.code ORDER BY id DESC LIMIT 1) r ON true;
INSERT INTO pricewatch.schema_version(version) VALUES (3) ON CONFLICT DO NOTHING;
