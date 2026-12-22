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


def parse_roles(owner, operator, public):
    configs = [conninfo_to_dict(value) for value in (owner, operator, public)]
    if any(c.get("dbname") != DB or not c.get("user") for c in configs):
        raise ValueError("Three staging database URLs are required")
    if len({c["user"] for c in configs}) != 3:
        raise ValueError("The owner, operator and public roles must be different")
    cfg = configs[0]
    if any(not cfg.get(k) for k in ("host", "user", "password")):
        raise ValueError("Owner URL must include hostname and password")
    if "," in cfg["host"] or cfg.get("hostaddr") or cfg.get("service"):
        raise ValueError("Use the single external database URL from Render")
    port = cfg.get("port", "5432")
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("Invalid database port")
    # Use the exact same explicit connection values for pg_dump and psycopg.
    return dict(host=cfg["host"], port=port, user=cfg["user"],
                password=cfg["password"], dbname=DB), configs[1]["user"], configs[2]["user"]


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
        subprocess.run([str(dump), "--no-password", "--format=custom",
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
    args = parser.parse_args(argv)
    step = "preflight"
    try:
        dump, restore = postgres_tools(args.pg_bin)
        cfg, operator, public = parse_roles(
            getpass.getpass("Paste Render External Database OWNER URL: "),
            getpass.getpass("Paste restricted PRICEWATCH_DATABASE_URL: "),
            getpass.getpass("Paste read-only PRICEWATCH_PUBLIC_DATABASE_URL: "),
        )
        with psycopg.connect(**cfg, sslmode="require", connect_timeout=15,
                             row_factory=dict_row) as conn:
            identity = conn.execute("SELECT current_database() AS db, current_user AS username").fetchone()
            if identity != {"db": DB, "username": cfg["user"]}:
                raise ValueError("Wrong database identity")
            versions = {r["version"] for r in conn.execute(
                "SELECT version FROM pricewatch.schema_version").fetchall()}
            if not {1, 2, 3, 4} <= versions:
                raise ValueError("Phase 5 migration required")
            print("SUCCESS: Staging database and prior migrations confirmed.")
        step = "backup"
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
        backup = backup_database(cfg, dump, restore, base / "SalonePriceWatch" / "backups")
        print("SUCCESS: Database backup created and archive read successfully.")
        print("Backup file:", backup)
        step = "migration"
        with psycopg.connect(**cfg, sslmode="require", connect_timeout=15,
                             row_factory=dict_row) as conn:
            migrate(conn, operator, public)
        print("SUCCESS: Phase 8 private inbox migrated and grants restricted.")
        print("Next: configure Render inbox mode; keep WhatsApp webhook disabled until Meta setup.")
        return 0
    except (ValueError, KeyError, OSError, psycopg.Error, subprocess.CalledProcessError, EOFError):
        # Never print driver exceptions, URLs, output, credentials, or subprocess environment.
        print(f"STOP: Phase 8 {step} failed. No subsequent step was run.")
        return 1
    except KeyboardInterrupt:
        print("STOP: Setup interrupted. Check the backup folder and database migration state.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
