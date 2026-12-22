"""Windows-friendly, backup-first Phase 8 staging migration (owner only)."""
import argparse
from datetime import datetime, timezone
import getpass
import os
from pathlib import Path
import shutil
import subprocess
import uuid

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from .whatsapp_init import migrate

DB = "pricewatch_staging"


class SetupError(ValueError):
    """Only fixed, credential-free diagnostic messages may use this type."""


def parse_roles(owner, operator, public):
    configs = []
    for label, value in zip(("OWNER", "OPERATOR", "PUBLIC"), (owner, operator, public)):
        if not value or not value.strip():
            raise SetupError(f"{label} URL is empty. Paste the complete URL at the hidden prompt.")
        try:
            cfg = conninfo_to_dict(value.strip())
        except (ValueError, psycopg.Error):
            raise SetupError(f"{label} URL is not a valid PostgreSQL connection string.") from None
        if cfg.get("dbname") != DB:
            raise SetupError(f"{label} URL must select pricewatch_staging.")
        if not cfg.get("user"):
            raise SetupError(f"{label} URL is missing its database username.")
        configs.append(cfg)
    if len({c["user"] for c in configs}) != 3:
        raise SetupError("The owner, operator and public roles must be different")
    cfg = configs[0]
    if any(not cfg.get(k) for k in ("host", "user", "password")):
        raise SetupError("Owner URL must include hostname and password")
    if "," in cfg["host"] or cfg.get("hostaddr") or cfg.get("service"):
        raise SetupError("Use the single external database URL from Render")
    port = cfg.get("port", "5432")
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        raise SetupError("Invalid database port")
    # Use the exact same explicit connection values for pg_dump and psycopg.
    return dict(host=cfg["host"], port=port, user=cfg["user"],
                password=cfg["password"], dbname=DB), configs[1]["user"], configs[2]["user"]


def check_identity(conn, username):
    # Compare on the database server rather than relying on Python comparison
    # of PostgreSQL name-typed values. No private identity strings are printed.
    identity = conn.execute("""SELECT
        current_database()::text = %s AS database_matches,
        session_user::text = %s AS login_matches,
        current_user::text = %s AS role_matches""", (DB, username, username)).fetchone()
    for key, label in (("database_matches", "Staging database name"),
                       ("login_matches", "Authenticated owner login"),
                       ("role_matches", "Active database role")):
        print(f"CHECK: {label}: {'MATCH' if identity and identity[key] is True else 'MISMATCH'}")
    if not identity or identity["database_matches"] is not True:
        raise SetupError("Connected database is not pricewatch_staging. Verify the Render owner URL.")
    if identity["login_matches"] is not True:
        raise SetupError("Authenticated login differs from the owner URL. Verify the Render owner URL.")
    if identity["role_matches"] is not True:
        # SET ROLE NONE returns to the already authenticated session user.
        # It changes only this connection, not server defaults or role grants.
        conn.execute("SET ROLE NONE")
        restored = conn.execute("""SELECT current_database()::text = %s AS database_matches,
            session_user::text = %s AS login_matches,
            current_user::text = %s AS role_matches""", (DB, username, username)).fetchone()
        if not restored or any(restored[k] is not True for k in
                               ("database_matches", "login_matches", "role_matches")):
            raise SetupError("Could not select the authenticated owner role; no changes were made.")
        print("SUCCESS: Active role reset to authenticated owner for this session only.")
    # The login must actually hold staging database ownership privileges, not
    # merely be an arbitrary account distinct from the operator and public roles.
    rights = conn.execute("""SELECT
        pg_has_role(current_user::regrole::oid, d.datdba, 'USAGE') AS database_owner,
        has_schema_privilege(current_user, 'pricewatch', 'CREATE') AS schema_create
        FROM pg_database d WHERE d.datname = current_database()""").fetchone()
    if not rights or rights["database_owner"] is not True or rights["schema_create"] is not True:
        raise SetupError("Authenticated login lacks staging ownership or schema creation privileges.")
    print("SUCCESS: Staging owner privileges confirmed.")


def postgres_tools(bin_dir=None):
    suffix = ".exe" if os.name == "nt" else ""
    candidates = []
    if bin_dir:
        candidates.append(Path(bin_dir))
    else:
        path = shutil.which("pg_dump")
        if path:
            candidates.append(Path(path).parent)
        if os.name == "nt":
            base = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
            candidates += sorted(base.glob("*/bin"),
                                 key=lambda p: int(p.parent.name) if p.parent.name.isdigit() else 0,
                                 reverse=True)
    for folder in candidates:
        dump, restore = (folder / (name + suffix) for name in ("pg_dump", "pg_restore"))
        if dump.is_file() and restore.is_file():
            return dump, restore
    raise FileNotFoundError("PostgreSQL backup utilities not found")


def backup_database(cfg, dump, restore, folder):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / (DB + "_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                     + "_" + uuid.uuid4().hex[:8] + ".dump")
    # Reserve an owner-only file on Unix; Windows inherits the local user's ACL.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}
    env.update(PGHOST=cfg["host"], PGPORT=cfg["port"], PGUSER=cfg["user"],
               PGPASSWORD=cfg["password"], PGDATABASE=cfg["dbname"],
               PGSSLMODE="require", PGCONNECT_TIMEOUT="15")
    try:
        subprocess.run([str(dump), "--no-password", "--role", cfg["user"], "--format=custom",
                        "--file", str(path)], env=env, check=True, capture_output=True)
        if not path.stat().st_size:
            raise OSError("Empty backup")
        clean = {k: v for k, v in env.items() if not k.startswith("PG")}
        subprocess.run([str(restore), "--list", str(path)], env=clean,
                       check=True, capture_output=True)
        # Read/decompress the full archive without connecting or restoring to a database.
        subprocess.run([str(restore), "--file", os.devnull, str(path)], env=clean,
                       check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        path.unlink(missing_ok=True)
        raise
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", help="PostgreSQL bin directory (optional)")
    parser.add_argument("--preflight-only", action="store_true", help="Check connection and roles without backup or migration")
    args = parser.parse_args(argv)
    step = "PostgreSQL tools"
    try:
        dump, restore = postgres_tools(args.pg_bin)
        print("SUCCESS: PostgreSQL backup utilities found.")
        step = "URL validation"
        cfg, operator, public = parse_roles(
            getpass.getpass("Paste Render External Database OWNER URL: "),
            getpass.getpass("Paste restricted PRICEWATCH_DATABASE_URL: "),
            getpass.getpass("Paste read-only PRICEWATCH_PUBLIC_DATABASE_URL: "),
        )
        print("SUCCESS: All three URLs name the staging database and distinct usernames.")
        step = "owner connection"
        with psycopg.connect(**cfg, sslmode="require", connect_timeout=15, options="",
                             row_factory=dict_row) as conn:
            step = "staging identity"
            check_identity(conn, cfg["user"])
            print("SUCCESS: Owner connection and staging identity confirmed.")
            step = "prior migrations"
            versions = {r["version"] for r in conn.execute(
                "SELECT version FROM pricewatch.schema_version").fetchall()}
            if not {1, 2, 3, 4} <= versions:
                raise SetupError("Phase 5 migration required")
            print("SUCCESS: Staging database and prior migrations confirmed.")
            step = "role permissions"
            for label, username in (("OPERATOR", operator), ("PUBLIC", public)):
                role = conn.execute("""SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls,
                    has_schema_privilege(rolname,'pricewatch','CREATE') AS schema_create
                    FROM pg_roles WHERE rolname=%s""", (username,)).fetchone()
                if not role:
                    raise SetupError(f"{label} database role was not found on the staging server.")
                if any(role.values()):
                    raise SetupError(f"{label} database role is not sufficiently restricted.")
            print("SUCCESS: Both restricted roles exist and passed privilege checks.")
        if args.preflight_only:
            print("SUCCESS: Read-only Phase 8 preflight completed. No backup or migration performed.")
            return 0
        step = "backup"
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
        backup = backup_database(cfg, dump, restore, base / "SalonePriceWatch" / "backups")
        print("SUCCESS: Database backup created and archive read successfully.")
        print("Backup file:", backup)
        step = "migration"
        with psycopg.connect(**cfg, sslmode="require", connect_timeout=15, options="",
                             row_factory=dict_row) as conn:
            check_identity(conn, cfg["user"])
            migrate(conn, operator, public)
        print("SUCCESS: Phase 8 private inbox migrated and grants restricted.")
        print("Next: configure Render inbox mode; keep WhatsApp webhook disabled until Meta setup.")
        return 0
    except SetupError as exc:
        print(f"STOP: {exc}")
        return 1
    except (ValueError, KeyError, OSError, psycopg.Error, subprocess.CalledProcessError, EOFError):
        # Never print driver exceptions, URLs, output, credentials, or subprocess environment.
        print(f"STOP: Phase 8 {step} failed. No subsequent step was run.")
        if step == "owner connection":
            print("Check that the owner URL is the External Database URL, the password is current, and Render permits external connections.")
        elif step == "prior migrations":
            print("Check that the Phase 5 migration was applied to this staging database.")
        elif step == "PostgreSQL tools":
            print("Use --pg-bin to select the installed PostgreSQL bin directory.")
        return 1
    except KeyboardInterrupt:
        print("STOP: Setup interrupted. Check the backup folder and database migration state.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
