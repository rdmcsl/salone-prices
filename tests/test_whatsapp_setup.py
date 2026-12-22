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
    assert calls[0][0][calls[0][0].index("--role")+1] == "owner"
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


def test_url_diagnostic_does_not_echo_credentials():
    with pytest.raises(ValueError, match="PUBLIC URL is empty"):
        parse_roles(OWNER, OPERATOR, "")
    with pytest.raises(ValueError, match="OPERATOR URL must select pricewatch_staging"):
        parse_roles(OWNER, OPERATOR.replace("pricewatch_staging", "anotherdb"), PUBLIC)
    with pytest.raises(ValueError) as exc:
        parse_roles(OWNER, OPERATOR, "not-a-connection-string-do-not-print")
    assert "do-not-print" not in str(exc.value)


def test_preflight_only_does_not_backup_or_migrate(capsys):
    from unittest.mock import MagicMock
    from pricewatch.whatsapp_setup import main
    conn = MagicMock()
    conn.execute.side_effect = [
        MagicMock(fetchone=lambda: {"database_matches": True, "login_matches": True, "role_matches": True}),
        MagicMock(fetchone=lambda: {"database_owner": True, "schema_create": True}),
        MagicMock(fetchall=lambda: [{"version": i} for i in range(1, 5)]),
        MagicMock(fetchone=lambda: {"rolsuper": False}),
        MagicMock(fetchone=lambda: {"rolsuper": False}),
    ]
    with patch("pricewatch.whatsapp_setup.postgres_tools", return_value=(Path("pg_dump"), Path("pg_restore"))), \
         patch("pricewatch.whatsapp_setup.getpass.getpass", side_effect=[OWNER, OPERATOR, PUBLIC]), \
         patch("pricewatch.whatsapp_setup.psycopg.connect") as connect, \
         patch("pricewatch.whatsapp_setup.backup_database") as backup, \
         patch("pricewatch.whatsapp_setup.migrate") as migrate:
        connect.return_value.__enter__.return_value = conn
        assert main(["--preflight-only"]) == 0
        backup.assert_not_called()
        migrate.assert_not_called()
    assert "Read-only Phase 8 preflight completed" in capsys.readouterr().out


def test_identity_mismatch_stops_without_echoing_owner(capsys):
    from unittest.mock import MagicMock
    from pricewatch.whatsapp_setup import check_identity
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {
        "database_matches": True, "login_matches": True, "role_matches": False}
    with pytest.raises(ValueError, match="Could not select"):
        check_identity(conn, "secret-owner-id")
    output = capsys.readouterr().out
    assert "Active database role: MISMATCH" in output
    assert "secret-owner-id" not in output


def test_identity_restores_owner_for_this_session_only(capsys):
    from unittest.mock import MagicMock
    from pricewatch.whatsapp_setup import check_identity
    conn = MagicMock()
    conn.execute.side_effect = [
        MagicMock(fetchone=lambda: {"database_matches": True, "login_matches": True, "role_matches": False}),
        MagicMock(),
        MagicMock(fetchone=lambda: {"database_matches": True, "login_matches": True, "role_matches": True}),
        MagicMock(fetchone=lambda: {"database_owner": True, "schema_create": True}),
    ]
    check_identity(conn, "owner")
    assert conn.execute.call_args_list[1].args == ("SET ROLE NONE",)
    assert "Staging owner privileges confirmed" in capsys.readouterr().out


def test_identity_refuses_non_owner():
    from unittest.mock import MagicMock
    from pricewatch.whatsapp_setup import check_identity
    conn = MagicMock()
    conn.execute.side_effect = [
        MagicMock(fetchone=lambda: {"database_matches": True, "login_matches": True, "role_matches": True}),
        MagicMock(fetchone=lambda: {"database_owner": False, "schema_create": True}),
    ]
    with pytest.raises(ValueError, match="lacks staging ownership"):
        check_identity(conn, "owner")
