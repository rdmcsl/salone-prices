"""Direct field-report intake: structured, private until independent approval."""
import csv
import getpass
import hashlib
import io
import json
import os
import re
from datetime import date
from statistics import median
from urllib.parse import urlsplit

from . import field
from .catalog import PRODUCTS, FIELD_BASKET
from .model import code, normalize_price, url_host

EXTRA_CODES = {"rice-imported-25kg", "onion-25kg", "salt-25kg"}
HEADER = ["market_code", "product_code", "quotes_nle"]
CATALOG = {p[0]: p for p in PRODUCTS}
KEY = re.compile(r"[a-f0-9]{64}")
MAX_ROWS = 50


def settings():
    origin = os.environ.get("PRICEWATCH_FIELD_EVIDENCE_ORIGIN", "").rstrip("/")
    source = code(os.environ.get("PRICEWATCH_FIELD_EVIDENCE_SOURCE_CODE", ""))
    parts = urlsplit(origin)
    host = url_host(origin)
    if parts.path or parts.netloc != host:
        raise ValueError("Configure a canonical HTTPS evidence origin")
    return origin, source


def parse(raw, observed, today):
    if not isinstance(raw, str) or len(raw) > 16000 or not isinstance(observed, date) or observed > today:
        raise ValueError("Invalid report/date")
    reader = csv.DictReader(io.StringIO(raw.strip()))
    if reader.fieldnames != HEADER:
        raise ValueError("Use the exact CSV header")
    rows, seen = [], set()
    for row in reader:
        if len(rows) >= MAX_ROWS or set(row) != set(HEADER) or any(v is None for v in row.values()):
            raise ValueError("Invalid row or report too long")
        market, product = code(row["market_code"]), code(row["product_code"])
        if field.site_city(market) not in field.CITY_DISTRICTS or product not in CATALOG or product == "fuel-oil-l":
            raise ValueError("Use a registered named city site and exact supported product")
        if (market, product) in seen:
            raise ValueError("Combine multiple quotes in one row")
        seen.add((market, product))
        parts = row["quotes_nle"].split("|")
        if not 1 <= len(parts) <= 12:
            raise ValueError("One to twelve quotations required")
        quotes = sorted(normalize_price(v.strip(), "SLE")[1] for v in parts)
        price = median(quotes)
        normalize_price(price, "SLE")  # reject medians exceeding supported precision
        rows.append((market, product, quotes, price))
    if not rows:
        raise ValueError("Empty report")
    return rows


def basket_csv(form, available_codes, food_sites, fuel_sites):
    """Convert the grouped GUI into the existing audited input contract.
    Blank fields are intentionally absent; a fuel station is separate from food.
    Reject duplicate form keys and any supplied unavailable product.
    """
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(HEADER)
    used_cities=set()
    for _, codes in FIELD_BASKET:
        for product in codes:
            key = "quote_" + product
            if hasattr(form, "getlist") and len(form.getlist(key)) > 1:
                raise ValueError("Repeated quote field")
            raw = form.get(key, "").strip()
            if not raw:
                continue
            if product not in available_codes:
                raise ValueError("Package catalogue not installed")
            is_fuel = CATALOG[product][2] == "Fuel"
            market = form.get("fuel_market" if is_fuel else "food_market", "")
            if market not in (fuel_sites if is_fuel else food_sites):
                raise ValueError("Choose an assigned market or station for each group")
            used_cities.add(field.site_city(market))
            if form.get("city") and form.get("city") != field.site_city(market):
                raise ValueError("Selected market must match the city")
            if len(used_cities)>1:
                raise ValueError("Submit each city separately")
            writer.writerow([market, product, raw.replace("/", "|")])
    return buf.getvalue()


def queue(conn, raw, observed, today, administrator, origin, source):
    from . import pilot, store, portal_accounts
    parsed = parse(raw, observed, today)
    inserted = duplicates = 0
    with conn.transaction():
        pilot.account(conn, administrator, ("admin",))
        if not pilot.eligible_source(conn, source):
            raise ValueError("Direct field source not approved")
        for market, product, quotes, price in parsed:
            unit = CATALOG[product][3]
            normalized = [format(q.normalize(), "f") for q in quotes]
            key = hashlib.sha256(json.dumps([observed.isoformat(), market, product, source, normalized],
                                           separators=(",", ":")).encode()).hexdigest()
            evidence_url = origin + "/price-watch/evidence/" + key
            result = store.ingest(conn, [dict(date=observed.isoformat(), product_code=product,
                market_code=market, unit=unit, price=str(price), currency="SLE", price_type="retail",
                source_code=source, source_url=evidence_url, supersedes_id="")],
                administrator, today, return_ids=True, manual_admin=True, internal_evidence=True)
            if result["inserted_pending"]:
                conn.execute("INSERT INTO pricewatch.field_evidence(key,observation_id,quotes_nle) VALUES (%s,%s,%s)",
                             (key, result["inserted_ids"][0], quotes))
                inserted += 1
            else:
                if not conn.execute("SELECT 1 FROM pricewatch.field_evidence WHERE key=%s", (key,)).fetchone():
                    raise ValueError("Conflicting evidence record")
                duplicates += 1
        portal_accounts.audit(conn, administrator, "direct-field-report", f"{inserted} pending; {duplicates} duplicate")
    return inserted, duplicates


def migrate(conn, operator, public, *, test=False):
    from psycopg import sql
    with conn.transaction():
        db = conn.execute("SELECT current_database() AS db, current_user AS role").fetchone()
        if db["db"] != ("pricewatch_test" if test else "pricewatch_staging"):
            raise ValueError("Wrong database")
        if len({db["role"], operator, public}) != 3:
            raise ValueError("Three distinct roles required")
        versions = {r["version"] for r in conn.execute("SELECT version FROM pricewatch.schema_version").fetchall()}
        if not {1, 2, 3, 4, 5} <= versions:
            raise ValueError("Phase 8 migration required")
        for role in (operator, public):
            flags = conn.execute("""SELECT rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,
                has_schema_privilege(rolname,'pricewatch','CREATE') AS schema_create
                FROM pg_roles WHERE rolname=%s""", (role,)).fetchone()
            if not flags or any(flags.values()):
                raise ValueError("Restricted roles required")
        conn.execute("""CREATE TABLE IF NOT EXISTS pricewatch.field_evidence (
            key text PRIMARY KEY CHECK(key ~ '^[a-f0-9]{64}$'),
            observation_id bigint NOT NULL UNIQUE REFERENCES pricewatch.observations(id),
            quotes_nle numeric(20,6)[] NOT NULL CHECK(cardinality(quotes_nle) BETWEEN 1 AND 12)
        )""")
        conn.execute("""CREATE OR REPLACE VIEW pricewatch.public_field_evidence AS
            SELECT e.key,e.quotes_nle,o.observed_on,o.price_sle,p.name AS product,p.unit,
                   m.name AS market,s.name AS source
            FROM pricewatch.field_evidence e JOIN pricewatch.observations o ON o.id=e.observation_id
            JOIN pricewatch.products p ON p.code=o.product_code
            JOIN pricewatch.markets m ON m.code=o.market_code
            JOIN pricewatch.sources s ON s.code=o.source_code
            WHERE o.status='approved' AND o.observed_on<=CURRENT_DATE""")
        for name in ("field_evidence", "public_field_evidence"):
            conn.execute(sql.SQL("REVOKE ALL ON pricewatch.{} FROM PUBLIC").format(sql.Identifier(name)))
            for role in (operator, public):
                conn.execute(sql.SQL("REVOKE ALL ON pricewatch.{} FROM {}").format(sql.Identifier(name), sql.Identifier(role)))
        conn.execute(sql.SQL("GRANT SELECT,INSERT ON pricewatch.field_evidence TO {}").format(sql.Identifier(operator)))
        conn.execute(sql.SQL("GRANT SELECT ON pricewatch.public_field_evidence TO {}").format(sql.Identifier(public)))
        if conn.execute("SELECT has_any_column_privilege(%s,'pricewatch.field_evidence','SELECT,INSERT,UPDATE') OR has_table_privilege(%s,'pricewatch.field_evidence','DELETE,TRUNCATE') AS excessive", (public,public)).fetchone()["excessive"]:
            raise ValueError("Public role has inherited private access")
        if conn.execute("SELECT has_any_column_privilege(%s,'pricewatch.field_evidence','UPDATE') OR has_table_privilege(%s,'pricewatch.field_evidence','DELETE,TRUNCATE') AS excessive", (operator,operator)).fetchone()["excessive"]:
            raise ValueError("Operator has inherited excess permissions")
        for product in PRODUCTS:
            if product[0] in EXTRA_CODES:
                conn.execute("INSERT INTO pricewatch.products(code,name,category,unit) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING", product)
                found = conn.execute("SELECT code,name,category,unit FROM pricewatch.products WHERE code=%s",(product[0],)).fetchone()
                if tuple(found[k] for k in ("code","name","category","unit")) != product:
                    raise ValueError("Catalogue conflict")
        conn.execute("INSERT INTO pricewatch.schema_version(version) VALUES (6) ON CONFLICT DO NOTHING")


def main():
    import subprocess
    from pathlib import Path
    import psycopg
    from psycopg.rows import dict_row
    from .whatsapp_setup import parse_roles, check_identity, postgres_tools, backup_database
    try:
        dump, restore = postgres_tools()
        config, operator, public = parse_roles(
            getpass.getpass("Paste staging OWNER external URL: "),
            getpass.getpass("Paste restricted operator URL: "),
            getpass.getpass("Paste read-only public URL: "))
        with psycopg.connect(**config, row_factory=dict_row, sslmode="require", connect_timeout=15, options="") as conn:
            check_identity(conn, config["user"])
            versions={r["version"] for r in conn.execute("SELECT version FROM pricewatch.schema_version").fetchall()}
            if not {1,2,3,4,5} <= versions:
                raise ValueError("Phase 8 migration required")
        base=Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")
        backup_database(config,dump,restore,base/"SalonePriceWatch"/"backups")
        print("SUCCESS: Staging database backup created and archive validated.")
        with psycopg.connect(**config, row_factory=dict_row, sslmode="require", connect_timeout=15, options="") as conn:
            check_identity(conn, config["user"])
            migrate(conn,operator,public)
        print("SUCCESS: Phase 8.1 evidence register and exact package catalogue migrated.")
    except (ValueError, KeyError, OSError, EOFError, psycopg.Error, subprocess.CalledProcessError):
        print("STOP: Verify staging migration prerequisites, backup utilities and role permissions.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

