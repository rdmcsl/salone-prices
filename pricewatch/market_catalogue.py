"""Add exact and report-only market packages without touching observations."""
import getpass
import os
from pathlib import Path

from .catalog import LOCAL_PACKAGE_PRODUCTS, ADDITIONAL_FIELD_PRODUCTS

def migrate(conn, *, test=False):
    with conn.transaction():
        expected = "pricewatch_test" if test else "pricewatch_staging"
        if conn.execute("SELECT current_database() AS db").fetchone()["db"] != expected:
            raise ValueError("Wrong database")
        if not conn.execute("SELECT 1 FROM pricewatch.schema_version WHERE version=6").fetchone():
            raise ValueError("Phase 8.1 required")
        for product in LOCAL_PACKAGE_PRODUCTS + ADDITIONAL_FIELD_PRODUCTS:
            conn.execute("INSERT INTO pricewatch.products(code,name,category,unit) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING", product)
            found=conn.execute("SELECT code,name,category,unit FROM pricewatch.products WHERE code=%s",(product[0],)).fetchone()
            if tuple(found[k] for k in ("code","name","category","unit")) != product:
                raise ValueError("Catalogue identity conflict")
        conn.execute("INSERT INTO pricewatch.schema_version(version) VALUES (7),(8) ON CONFLICT DO NOTHING")

def main():
    import psycopg
    from psycopg.rows import dict_row
    from psycopg.conninfo import conninfo_to_dict
    from .whatsapp_setup import check_identity, postgres_tools, backup_database
    try:
        dsn=getpass.getpass("Paste staging external OWNER Database URL: ").strip()
        cfg=conninfo_to_dict(dsn)
        if cfg.get("dbname")!="pricewatch_staging" or any(not cfg.get(k) for k in ("host","user","password")):
            raise ValueError("Incorrect staging owner URL")
        if "," in cfg["host"] or cfg.get("hostaddr") or cfg.get("service"):
            raise ValueError("Single database host required")
        config=dict(host=cfg["host"],port=cfg.get("port","5432"),user=cfg["user"],password=cfg["password"],dbname=cfg["dbname"])
        with psycopg.connect(**config,row_factory=dict_row,sslmode="require",connect_timeout=15) as conn:
            check_identity(conn,config["user"])
            if not conn.execute("SELECT 1 FROM pricewatch.schema_version WHERE version=6").fetchone():
                raise ValueError("Phase 8.1 required")
        dump,restore=postgres_tools()
        base=Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")
        backup_database(config,dump,restore,base/"SalonePriceWatch"/"backups")
        print("SUCCESS: Staging backup created and validated.")
        with psycopg.connect(**config,row_factory=dict_row,sslmode="require",connect_timeout=15) as conn:
            check_identity(conn,config["user"])
            migrate(conn)
        print("SUCCESS: All Bo and Freetown market packages registered; existing observations unchanged.")
        return 0
    except Exception:
        print("STOP: Verify staging owner connection, backup utilities and existing catalogue.")
        return 1

if __name__=="__main__":
    raise SystemExit(main())
