import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from pricewatch.whatsapp_setup import backup_database, parse_roles

OWNER = "postgresql://owner:secret@db.example.org:5432/pricewatch_staging"
OPERATOR = "postgresql://operator:other@internal/pricewatch_staging"
PUBLIC = "postgresql://reader:other@internal/pricewatch_staging"


def test_parse_roles_and_reject_wrong_database():
    cfg, operator, public = parse_roles(OWNER, OPERATOR, PUBLIC)
    assert (cfg["dbname"], cfg["host"], operator, public) == (
        "pricewatch_staging", "db.example.org", "operator", "reader")
    with pytest.raises(ValueError):
        parse_roles(OWNER.replace("pricewatch_staging", "production"), OPERATOR, PUBLIC)
    with pytest.raises(ValueError):
        parse_roles(OWNER, OPERATOR, OPERATOR)


def test_backup_verifies_without_passing_password_as_argument(tmp_path):
    cfg, _, _ = parse_roles(OWNER, OPERATOR, PUBLIC)
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs["env"]))
        if "--format=custom" in args:
            Path(args[-1]).write_bytes(b"fake archive for test")

    with patch("pricewatch.whatsapp_setup.subprocess.run", side_effect=run):
        path = backup_database(cfg, Path("pg_dump"), Path("pg_restore"), tmp_path)
    assert path.exists()
    assert len(calls) == 3
    assert calls[0][1]["PGPASSWORD"] == "secret"
    assert calls[0][1]["PGDATABASE"] == "pricewatch_staging"
    assert "--list" in calls[1][0] and "--file" in calls[2][0]
    assert all("secret" not in " ".join(args) for args, env in calls)
    assert all("PGPASSWORD" not in env for args, env in calls[1:])


def test_failed_backup_is_removed(tmp_path):
    cfg, _, _ = parse_roles(OWNER, OPERATOR, PUBLIC)
    with patch("pricewatch.whatsapp_setup.subprocess.run",
               side_effect=subprocess.CalledProcessError(1, ["pg_dump"])):
        with pytest.raises(subprocess.CalledProcessError):
            backup_database(cfg, Path("pg_dump"), Path("pg_restore"), tmp_path)
    assert list(tmp_path.iterdir()) == []
