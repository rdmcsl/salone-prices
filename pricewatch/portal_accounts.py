"""Private CLI to provision enrolled users. Never accept passwords via CLI flags."""
import argparse
import getpass
import re
from pathlib import Path
import psycopg
from werkzeug.security import generate_password_hash
from . import store

ROLES = ("reporter", "reviewer", "admin")

def username(value):
    value = str(value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}",value):
        raise ValueError("invalid username")
    return value

def password_hash(password):
    if not isinstance(password,str) or not 12<=len(password)<=128:
        raise ValueError("password must be 12–128 characters")
    return generate_password_hash(password,method="scrypt")

def migrate(conn):
    with conn.transaction():
        conn.execute(Path(__file__).with_name("portal.sql").read_text())

def audit(conn,user,action,target=""):
    conn.execute("INSERT INTO pricewatch.portal_audit(username,action,target) VALUES (%s,%s,%s)",(user,action,target))

def create(conn,user,password,role):
    user=username(user)
    if role not in ROLES: raise ValueError("invalid role")
    with conn.transaction():
        conn.execute("INSERT INTO pricewatch.portal_users(username,password_hash,role) VALUES (%s,%s,%s)",
                     (user,password_hash(password),role))
        audit(conn,"operator-cli","account-created",user)

def reset(conn,user,password):
    user=username(user)
    with conn.transaction():
        count=conn.execute("UPDATE pricewatch.portal_users SET password_hash=%s,session_version=session_version+1 WHERE username=%s",(password_hash(password),user)).rowcount
        if not count: raise ValueError("account not found")
        audit(conn,"operator-cli","password-reset",user)

def set_enabled(conn,user,enabled):
    user=username(user)
    with conn.transaction():
        count=conn.execute("UPDATE pricewatch.portal_users SET enabled=%s,session_version=session_version+1 WHERE username=%s",(enabled,user)).rowcount
        if not count: raise ValueError("account not found")
        audit(conn,"operator-cli","account-enabled" if enabled else "account-disabled",user)

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("init")
    cr=sub.add_parser("create");cr.add_argument("username");cr.add_argument("role",choices=ROLES)
    rs=sub.add_parser("reset");rs.add_argument("username")
    for action in ("disable","enable"):
        op=sub.add_parser(action);op.add_argument("username")
    args=p.parse_args(argv)
    try:
        with store.connect() as conn:
            if args.cmd=="init":migrate(conn)
            elif args.cmd in ("create","reset"):
                pw=getpass.getpass("Password: "); conf=getpass.getpass("Repeat password: ")
                if pw!=conf: raise ValueError("passwords do not match")
                if args.cmd=="create":create(conn,args.username,pw,args.role)
                else:reset(conn,args.username,pw)
            else:set_enabled(conn,args.username,args.cmd=="enable")
        print("Operation completed")
    except (ValueError,psycopg.Error,EOFError):
        print("Operation failed; verify settings, migration, account name and password requirements.")
        return 1
    return 0

if __name__=="__main__":raise SystemExit(main())
