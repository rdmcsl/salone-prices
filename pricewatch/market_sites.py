"""Named-city market directory and owner-only additive migration."""
import getpass
import os
from pathlib import Path
from . import field, pilot

MARKET_NAMES = {
    "freetown": ("Big Market (Big Markit)", "Ogoo Farm Market", "Lumley Market",
                 "Lumley Beach Arts & Crafts Market", "Kroo Town Road Market", "PZ Market", "Victoria Park Market"),
    "bo": ("Bo Central Market", "Bo Mini Market"),
    "kenema": ("Kenema Central Market",),
    "makeni": ("Makeni Market",),
    "koidu": (),
}

def ready(conn):
    return bool(conn.execute("SELECT to_regprocedure('pricewatch.register_city_site(text,text,text,text)') IS NOT NULL AS ready").fetchone()["ready"])

def register(conn, actor, city, name, kind):
    pilot.account(conn,actor,("admin",))
    if city not in field.CITY_DISTRICTS or kind not in ("market","station") or not 2<=len(name.strip())<=100:
        raise ValueError("Invalid named site")
    return conn.execute("SELECT pricewatch.register_city_site(%s,%s,%s,%s) AS code",
                        (actor,city,name.strip(),kind)).fetchone()["code"]

def assign(conn, actor, username, site):
    pilot.account(conn,actor,("admin",))
    if not field.site_city(site) or actor==username:
        raise ValueError("A different administrator must assign the site")
    conn.execute("SELECT pricewatch.assign_city_site(%s,%s,%s)",(actor,username,site))

def migrate(conn, operator, public, *, test=False):
    from psycopg import sql
    with conn.transaction():
        db=conn.execute("SELECT current_database() AS db,current_user AS owner").fetchone()
        if db["db"] != ("pricewatch_test" if test else "pricewatch_staging") or len({db["owner"],operator,public})!=3:
            raise ValueError("Wrong database or roles")
        if not conn.execute("SELECT 1 FROM pricewatch.schema_version WHERE version=8").fetchone():
            raise ValueError("Package catalogue migration required")
        for role in (operator,public):
            flags=conn.execute("""SELECT rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,
                has_schema_privilege(rolname,'pricewatch','CREATE') AS schema_create
                FROM pg_roles WHERE rolname=%s""",(role,)).fetchone()
            if not flags or any(flags.values()):
                raise ValueError("Restricted roles required")
        conn.execute(Path(__file__).with_name("market_sites.sql").read_text())
        for signature in ("ensure_city_site(text,text,text)", "register_city_site(text,text,text,text)", "assign_city_site(text,text,text)"):
            conn.execute(sql.SQL("REVOKE ALL ON FUNCTION pricewatch."+signature+" FROM PUBLIC"))
            for role in (operator,public):
                conn.execute(sql.SQL("REVOKE ALL ON FUNCTION pricewatch."+signature+" FROM {}").format(sql.Identifier(role)))
            if not signature.startswith("ensure_"):
                conn.execute(sql.SQL("GRANT EXECUTE ON FUNCTION pricewatch."+signature+" TO {}").format(sql.Identifier(operator)))
            elif conn.execute("SELECT has_function_privilege(%s,%s,'EXECUTE') AS allowed",(operator,"pricewatch."+signature)).fetchone()["allowed"]:
                raise ValueError("Operator can execute owner helper")
            if conn.execute("SELECT has_function_privilege(%s,%s,'EXECUTE') AS allowed",(public,"pricewatch."+signature)).fetchone()["allowed"]:
                raise ValueError("Public role can execute private function")
        for city,names in MARKET_NAMES.items():
            for name in names:
                # Owner seed path uses the same deduplication helper, not a fake administrator.
                conn.execute("SELECT pricewatch.ensure_city_site(%s,%s,'market')",(city,name))
        conn.execute("INSERT INTO pricewatch.schema_version(version) VALUES (9) ON CONFLICT DO NOTHING")

def main():
    import psycopg
    from psycopg.rows import dict_row
    from .whatsapp_setup import parse_roles,check_identity,postgres_tools,backup_database
    try:
        cfg,operator,public=parse_roles(getpass.getpass("Paste staging OWNER external URL: "),
            getpass.getpass("Paste restricted operator URL: "),getpass.getpass("Paste read-only public URL: "))
        dump,restore=postgres_tools()
        with psycopg.connect(**cfg,row_factory=dict_row,sslmode="require",connect_timeout=15,options="") as conn:
            check_identity(conn,cfg["user"])
            if not conn.execute("SELECT 1 FROM pricewatch.schema_version WHERE version=8").fetchone():
                raise ValueError("Catalogue migration required")
        base=Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")
        backup_database(cfg,dump,restore,base/"SalonePriceWatch"/"backups")
        with psycopg.connect(**cfg,row_factory=dict_row,sslmode="require",connect_timeout=15,options="") as conn:
            check_identity(conn,cfg["user"])
            migrate(conn,operator,public)
        print("SUCCESS: Named markets registered; existing observations and assignments unchanged.")
        return 0
    except Exception:
        print("STOP: Verify owner, restricted and public URLs, backup tools and catalogue migration.")
        return 1

if __name__=="__main__":
    raise SystemExit(main())
