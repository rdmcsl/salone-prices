"""Explicit owner migration for new products and national official reporting scope."""
import os
from psycopg.conninfo import conninfo_to_dict
from . import store

STAGE_DATABASE = "pricewatch_staging"


def migrate(conn):
    with conn.transaction():
        if conn.execute("SELECT current_database() AS name").fetchone()["name"] != STAGE_DATABASE:
            raise ValueError("Phase 5 migration is staging only")
        versions = conn.execute("SELECT version FROM pricewatch.schema_version").fetchall()
        if not {1, 2, 3} <= {row["version"] for row in versions}:
            raise ValueError("Phase 4 migration required")
        conn.execute("""INSERT INTO pricewatch.districts (code,name)
                     VALUES ('national','National (official scope)') ON CONFLICT DO NOTHING""")
        conn.execute("""INSERT INTO pricewatch.markets (code,district_code,name)
                     VALUES ('national','national','Sierra Leone (national)') ON CONFLICT DO NOTHING""")
        conn.execute("""INSERT INTO pricewatch.products (code,name,category,unit) VALUES
                     ('vegetable-oil-l','Vegetable oil','Food','litre'),
                     ('fuel-oil-l','Fuel oil','Fuel','litre') ON CONFLICT DO NOTHING""")
        # National scope must never masquerade as a surveyed retail or wholesale market.
        conn.execute("""DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint
                WHERE conname='national_official_only' AND conrelid='pricewatch.observations'::regclass)
            THEN ALTER TABLE pricewatch.observations ADD CONSTRAINT national_official_only
                CHECK (market_code <> 'national' OR price_type = 'official');
            END IF;
        END $$""")
        conn.execute("INSERT INTO pricewatch.schema_version(version) VALUES (4) ON CONFLICT DO NOTHING")


def main():
    try:
        if conninfo_to_dict(os.environ.get("PRICEWATCH_DATABASE_URL", "")).get("dbname") != STAGE_DATABASE:
            raise ValueError("staging database required")
        with store.connect() as conn:
            migrate(conn)
        print("Phase 5 staging catalogue ready")
    except Exception:
        print("Migration failed; check staging owner connection and Phase 4 schema")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
