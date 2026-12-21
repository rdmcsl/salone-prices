-- V1. Re-runnable bootstrap. Run using a dedicated, private price-watch database.
CREATE SCHEMA IF NOT EXISTS pricewatch;
CREATE TABLE IF NOT EXISTS pricewatch.schema_version (
  version integer PRIMARY KEY,
  installed_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS pricewatch.districts (
  code text PRIMARY KEY, name text NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS pricewatch.markets (
  code text PRIMARY KEY, district_code text NOT NULL REFERENCES pricewatch.districts(code),
  name text NOT NULL
);
CREATE TABLE IF NOT EXISTS pricewatch.products (
  code text PRIMARY KEY, name text NOT NULL, category text NOT NULL,
  unit text NOT NULL
);
CREATE TABLE IF NOT EXISTS pricewatch.sources (
  code text PRIMARY KEY, name text NOT NULL, host text NOT NULL,
  enabled boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS pricewatch.observations (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  observed_on date NOT NULL,
  product_code text NOT NULL REFERENCES pricewatch.products(code),
  market_code text NOT NULL REFERENCES pricewatch.markets(code),
  source_code text NOT NULL REFERENCES pricewatch.sources(code),
  evidence_url text NOT NULL,
  price_type text NOT NULL CHECK (price_type IN ('retail', 'wholesale', 'official')),
  original_currency text NOT NULL CHECK (original_currency IN ('SLE', 'SLL')),
  original_price numeric(20,6) NOT NULL CHECK (original_price > 0),
  price_sle numeric(20,6) NOT NULL CHECK (price_sle > 0),
  CHECK (price_sle = CASE original_currency WHEN 'SLE' THEN original_price ELSE original_price / 1000 END),
  fingerprint text NOT NULL UNIQUE,
  submitted_by text NOT NULL,
  submitted_at timestamptz NOT NULL DEFAULT now(),
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','superseded')),
  supersedes_id bigint REFERENCES pricewatch.observations(id),
  CHECK (supersedes_id IS NULL OR supersedes_id <> id)
);
-- At most one approved quote per source/series/date; explicit correction required.
CREATE UNIQUE INDEX IF NOT EXISTS one_approved_quote
  ON pricewatch.observations(observed_on,product_code,market_code,price_type,source_code)
  WHERE status='approved';
CREATE INDEX IF NOT EXISTS approved_series_dates
  ON pricewatch.observations(product_code,market_code,price_type,observed_on DESC)
  WHERE status='approved';
CREATE TABLE IF NOT EXISTS pricewatch.review_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  observation_id bigint NOT NULL REFERENCES pricewatch.observations(id),
  decision text NOT NULL CHECK (decision IN ('approved','rejected','superseded')),
  reviewer text NOT NULL,
  reason text NOT NULL,
  reviewed_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS pricewatch.research_leads (
  url text PRIMARY KEY,
  title text NOT NULL,
  discovered_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now()
);
-- Protect facts against accidental overwrites; status is changed transactionally by review.
CREATE OR REPLACE FUNCTION pricewatch.immutable_observation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'observations cannot be deleted'; END IF;
  IF (to_jsonb(NEW) - 'status') IS DISTINCT FROM (to_jsonb(OLD) - 'status') THEN
    RAISE EXCEPTION 'observation facts are immutable';
  END IF;
  RETURN NEW;
END; $$;
DROP TRIGGER IF EXISTS immutable_observation ON pricewatch.observations;
CREATE TRIGGER immutable_observation BEFORE UPDATE OR DELETE ON pricewatch.observations
FOR EACH ROW EXECUTE FUNCTION pricewatch.immutable_observation();
CREATE OR REPLACE FUNCTION pricewatch.immutable_review() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'review events are append-only'; END; $$;
DROP TRIGGER IF EXISTS immutable_review ON pricewatch.review_events;
CREATE TRIGGER immutable_review BEFORE UPDATE OR DELETE ON pricewatch.review_events
FOR EACH ROW EXECUTE FUNCTION pricewatch.immutable_review();
INSERT INTO pricewatch.schema_version(version) VALUES (1) ON CONFLICT DO NOTHING;
