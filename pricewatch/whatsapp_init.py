"""Owner-only additive staging migration; grant only the private intake privileges needed."""
import argparse
import getpass
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.conninfo import conninfo_to_dict

def migrate(conn, operator, public, test=False):
    with conn.transaction():
        db=conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if db != ("pricewatch_test" if test else "pricewatch_staging"):
            raise ValueError("Wrong database")
        if operator==public or not operator or not public:raise ValueError("Separate roles required")
        versions={r["version"] for r in conn.execute("SELECT version FROM pricewatch.schema_version").fetchall()}
        if not {1,2,3,4} <= versions:raise ValueError("Phase 5 migration required")
        for name in (operator,public):
            role=conn.execute("""SELECT rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,
                has_schema_privilege(rolname,'pricewatch','CREATE') AS schema_create FROM pg_roles WHERE rolname=%s""",(name,)).fetchone()
            if not role or any(role.values()):raise ValueError("Restricted database roles required")
        conn.execute("""CREATE TABLE IF NOT EXISTS pricewatch.whatsapp_intake (
            id text PRIMARY KEY CHECK (length(id)=64),
            sender text NOT NULL REFERENCES pricewatch.portal_users(username),
            market_code text NOT NULL REFERENCES pricewatch.markets(code),
            observed_on date NOT NULL,
            items jsonb NOT NULL CHECK (jsonb_typeof(items)='object'),
            via text NOT NULL CHECK (via IN ('paste','webhook')),
            imported_by text REFERENCES pricewatch.portal_users(username),
            message_key text UNIQUE,
            received_at timestamptz NOT NULL DEFAULT now(),
            status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','submitted','discarded')),
            handled_by text REFERENCES pricewatch.portal_users(username),
            handled_at timestamptz,
            observation_ids bigint[] NOT NULL DEFAULT '{}'
        )""")
        conn.execute("REVOKE ALL ON pricewatch.whatsapp_intake FROM PUBLIC")
        conn.execute(sql.SQL("REVOKE ALL ON pricewatch.whatsapp_intake FROM {}").format(sql.Identifier(public)))
        conn.execute(sql.SQL("REVOKE ALL ON pricewatch.whatsapp_intake FROM {}").format(sql.Identifier(operator)))
        conn.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE(status,handled_by,handled_at,observation_ids) ON pricewatch.whatsapp_intake TO {}").format(sql.Identifier(operator)))
        for privilege in ("SELECT","INSERT","UPDATE","DELETE"):
            if conn.execute("SELECT has_table_privilege(%s,'pricewatch.whatsapp_intake',%s) AS allowed",(public,privilege)).fetchone()["allowed"]:
                raise ValueError("Public role has inherited private permissions")
        if conn.execute("SELECT has_any_column_privilege(%s,'pricewatch.whatsapp_intake','SELECT,INSERT,UPDATE') AS allowed",(public,)).fetchone()["allowed"]:
            raise ValueError("Public role has inherited column permissions")
        if conn.execute("SELECT has_table_privilege(%s,'pricewatch.whatsapp_intake','DELETE') OR has_column_privilege(%s,'pricewatch.whatsapp_intake','items','UPDATE') AS allowed",(operator,operator)).fetchone()["allowed"]:
            raise ValueError("Operator has inherited excess permissions")
        conn.execute("INSERT INTO pricewatch.schema_version(version) VALUES (5) ON CONFLICT DO NOTHING")

def main():
    try:
        owner=getpass.getpass("Paste staging owner external DB URL: ")
        operator=getpass.getpass("Paste restricted operator DB URL: ")
        public=getpass.getpass("Paste read-only public DB URL: ")
        cfg=[conninfo_to_dict(x) for x in (owner,operator,public)]
        if any(x.get("dbname")!="pricewatch_staging" for x in cfg):raise ValueError("Wrong database")
        if len({x.get("user") for x in cfg})!=3:raise ValueError("Three distinct database roles required")
        with psycopg.connect(owner,row_factory=dict_row,sslmode="require",connect_timeout=15) as conn:
            migrate(conn,cfg[1]["user"],cfg[2]["user"])
        print("SUCCESS: Phase 8 private inbox migrated and grants restricted.")
    except (ValueError,KeyError,psycopg.Error):
        print("STOP: Verify staging owner URL and distinct restricted roles.")
        return 1
    return 0

if __name__=="__main__":raise SystemExit(main())
