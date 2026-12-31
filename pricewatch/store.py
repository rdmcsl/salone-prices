"""PostgreSQL repository. Operators run explicit transactions through the CLI."""
import os
from datetime import date
from pathlib import Path
import re
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from .catalog import DISTRICTS, MARKETS, PRODUCTS
from .model import code, url_host, validate, report

def connect():
    dsn = os.environ.get("PRICEWATCH_DATABASE_URL")
    if not dsn:
        raise ValueError("PRICEWATCH_DATABASE_URL is required; no implicit database")
    return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=10)

def bootstrap(conn):
    with conn.transaction():
        conn.execute(Path(__file__).with_name("schema.sql").read_text())
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO pricewatch.districts(code,name) VALUES (%s,%s) ON CONFLICT DO NOTHING", DISTRICTS)
            cur.executemany("INSERT INTO pricewatch.markets(code,district_code,name) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", MARKETS)
            cur.executemany("INSERT INTO pricewatch.products(code,name,category,unit) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING", PRODUCTS)

def actor(value):
    value = str(value or "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", value):
        raise ValueError("use a nonpersonal operator ID (letters, digits, dots, hyphens)")
    return value

def add_source(conn, source_code, name, host):
    source_code = code(source_code)
    host = host.strip().lower()
    if url_host("https://" + host) != host or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host):
        raise ValueError("provide exact public source hostname")
    if not name.strip() or len(name) > 120:
        raise ValueError("source name must be a public organization label")
    conn.execute("INSERT INTO pricewatch.sources(code,name,host) VALUES (%s,%s,%s)",
                 (source_code, name.strip(), host))

def ingest(conn, rows, submitter, asof, return_ids=False, *, manual_admin=False, internal_evidence=False):
    from . import pilot, field
    submitter = actor(submitter)
    inserted, duplicates = 0, 0
    ids=[]
    with conn.transaction():
        if manual_admin:
            pilot.account(conn,submitter,("admin",))
        if internal_evidence and not manual_admin:
            raise ValueError("Direct evidence requires a manual administrator")
        for index, row in enumerate(rows, 2):
            try:
                r = validate(row, asof)
                if urlsplit(r["evidence_url"]).path.startswith("/price-watch/evidence/") and not internal_evidence:
                    raise ValueError("Use the direct field-report register for internal evidence")
                field.validate_field_quote(submitter, r["market_code"], r["observed_on"], r["price_type"], manual_admin=manual_admin)
                product = conn.execute("SELECT unit FROM pricewatch.products WHERE code=%s",
                                       (r["product_code"],)).fetchone()
                if not product or product["unit"] != r["unit"]:
                    raise ValueError("unknown product or noncanonical unit")
                if not conn.execute("SELECT 1 FROM pricewatch.markets WHERE code=%s", (r["market_code"],)).fetchone():
                    raise ValueError("unknown pilot market")
                src = conn.execute("SELECT host,enabled FROM pricewatch.sources WHERE code=%s FOR SHARE",
                                   (r["source_code"],)).fetchone()
                if not src or not src["enabled"] or src["host"] != r["host"]:
                    raise ValueError("source not registered or evidence host mismatch")
                if pilot.enabled() or field.staff(submitter) or field.site_city(r["market_code"]):
                    if not pilot.assigned(conn,submitter,r["market_code"]):
                        raise ValueError("reporter has no active pilot market assignment")
                    if not pilot.eligible_source(conn,r["source_code"]):
                        raise ValueError("source has not passed pilot due diligence")
                inserted_row = conn.execute("""
                  INSERT INTO pricewatch.observations
                  (observed_on,product_code,market_code,source_code,evidence_url,price_type,
                   original_currency,original_price,price_sle,fingerprint,submitted_by,supersedes_id)
                  VALUES (%(observed_on)s,%(product_code)s,%(market_code)s,%(source_code)s,
                   %(evidence_url)s,%(price_type)s,%(original_currency)s,%(original_price)s,
                   %(price_sle)s,%(fingerprint)s,%(submitted_by)s,%(supersedes_id)s)
                  ON CONFLICT (fingerprint) DO NOTHING RETURNING id
                """, dict(r, submitted_by=submitter)).fetchone()
                count=int(inserted_row is not None)
                if inserted_row:ids.append(inserted_row["id"])
                inserted += count
                duplicates += 1-count
            except (ValueError, psycopg.IntegrityError) as exc:
                raise ValueError(f"CSV row {index} rejected; entire import rolled back") from exc
    result={"inserted_pending": inserted, "duplicates_skipped": duplicates}
    if return_ids:result["inserted_ids"]=ids
    return result

def pending(conn):
    return conn.execute("""SELECT id, observed_on,product_code,market_code,source_code,
                     evidence_url,price_type,original_currency,original_price,price_sle,
                     submitted_by,supersedes_id FROM pricewatch.observations
                     WHERE status='pending' ORDER BY id""").fetchall()

def review(conn, observation_id, decision, reviewer, reason):
    from . import pilot
    reviewer = actor(reviewer)
    if decision not in ("approved", "rejected") or not reason.strip() or len(reason) > 1000:
        raise ValueError("valid decision and private review reason required")
    with conn.transaction():
        row = conn.execute("SELECT * FROM pricewatch.observations WHERE id=%s FOR UPDATE",
                           (observation_id,)).fetchone()
        if not row or row["status"] != "pending":
            raise ValueError("only pending observations may be reviewed")
        if row["submitted_by"].casefold() == reviewer.casefold():
            raise ValueError("reviewer must differ from submitter")
        # Enforce independent review even if WhatsApp is later disabled.
        if conn.execute("SELECT to_regclass('pricewatch.whatsapp_intake') IS NOT NULL AS ready").fetchone()["ready"]:
            if conn.execute("""SELECT 1 FROM pricewatch.whatsapp_intake
                WHERE %s=ANY(observation_ids) AND (imported_by=%s OR handled_by=%s)""",
                (observation_id,reviewer,reviewer)).fetchone():
                raise ValueError("WhatsApp transcriber cannot review their own intake")
        if pilot.enabled():
            pilot.account(conn,reviewer,("reviewer","admin"))
        if decision == "approved":
            src = conn.execute("SELECT enabled FROM pricewatch.sources WHERE code=%s FOR SHARE",
                               (row["source_code"],)).fetchone()
            if not src or not src["enabled"] or row["observed_on"] > date.today():
                raise ValueError("source disabled or future observation")
            if pilot.enabled() and not pilot.eligible_source(conn,row["source_code"]):
                raise ValueError("source no longer eligible for pilot publication")
            if row["supersedes_id"]:
                prior = conn.execute("SELECT * FROM pricewatch.observations WHERE id=%s FOR UPDATE",
                                     (row["supersedes_id"],)).fetchone()
                keys = ("product_code","market_code","source_code","price_type","observed_on")
                if not prior or prior["status"] != "approved" or any(prior[k] != row[k] for k in keys):
                    raise ValueError("correction must reference an approved quote for the same source, date and series")
                conn.execute("UPDATE pricewatch.observations SET status='superseded' WHERE id=%s", (prior["id"],))
                conn.execute("""INSERT INTO pricewatch.review_events(observation_id,decision,reviewer,reason)
                                VALUES (%s,'superseded',%s,%s)""",(prior["id"],reviewer,reason))
        # The partial unique index rejects an unlinked conflicting approved quote;
        # the transaction also rolls back the correction if a concurrent reviewer wins.
        conn.execute("UPDATE pricewatch.observations SET status=%s WHERE id=%s", (decision, observation_id))
        conn.execute("""INSERT INTO pricewatch.review_events(observation_id,decision,reviewer,reason)
                        VALUES (%s,%s,%s,%s)""", (observation_id,decision,reviewer,reason))

def snapshot(conn, asof):
    rows = conn.execute("""
        SELECT o.observed_on,o.product_code,o.market_code,o.price_type,o.price_sle,
               o.source_code,o.evidence_url AS source_url,s.name AS source_name,
               p.name AS commodity,p.category,p.unit,m.name AS market,d.name AS district
        FROM pricewatch.observations o
        JOIN pricewatch.products p ON p.code=o.product_code
        JOIN pricewatch.markets m ON m.code=o.market_code
        JOIN pricewatch.districts d ON d.code=m.district_code
        JOIN pricewatch.sources s ON s.code=o.source_code
        WHERE o.status='approved' AND o.observed_on<=%s
    """,(asof,)).fetchall()
    return report(rows, asof)

def save_leads(conn, leads):
    with conn.transaction():
        for url, title in leads:
            url_host(url)
            conn.execute("""INSERT INTO pricewatch.research_leads(url,title) VALUES (%s,%s)
                    ON CONFLICT (url) DO UPDATE SET last_seen_at=now(),title=EXCLUDED.title""",
                    (url,title[:300]))


