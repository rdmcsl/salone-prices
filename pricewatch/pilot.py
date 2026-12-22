"""Five-market pilot coordination, source due diligence and operational readiness."""
import argparse
import json
import os
from datetime import date,timedelta
from pathlib import Path
import psycopg
from . import store,portal_accounts,field
from .catalog import MARKETS,PRODUCTS
from .model import code

PILOT_MARKETS=tuple(row[0] for row in MARKETS)
ASSIGNABLE_MARKETS=PILOT_MARKETS+("national",)
# Proposed initial retail basket. These codes do not imply observed stock or prices.
PRIORITY_PRODUCTS=("rice-imported-50kg","rice-local-50kg","cassava-kg","onion-kg",
                   "pepper-kg","palm-oil-l","sugar-kg","salt-kg","petrol-l","diesel-l",
                   "cement-imported-425r-50kg","cement-local-325r-50kg")

def enabled():
    return os.environ.get("PRICEWATCH_PILOT_MODE")=="true"

def migrate(conn):
    with conn.transaction():
        conn.execute(Path(__file__).with_name("pilot.sql").read_text())

def account(conn,user,roles):
    user=portal_accounts.username(user)
    row=conn.execute("SELECT username,role,enabled FROM pricewatch.portal_users WHERE username=%s",(user,)).fetchone()
    if not row or not row["enabled"] or row["role"] not in roles:
        raise ValueError("enrolled enabled account with required role needed")
    return user

def assign(conn,user,market,administrator,orientation,consent):
    if (market not in ASSIGNABLE_MARKETS and not field.site_city(market)) or not orientation or not consent:
        raise ValueError("pilot market, completed orientation and consent required")
    with conn.transaction():
        who=account(conn,user,("reporter","admin"))
        admin=account(conn,administrator,("admin",))
        if who==admin:raise ValueError("administrator cannot self-assign")
        conn.execute("""INSERT INTO pricewatch.pilot_assignments
           (username,market_code,assigned_by,orientation_completed,consent_confirmed)
           VALUES (%s,%s,%s,true,true)
           ON CONFLICT (username,market_code) DO UPDATE SET active=true,assigned_by=EXCLUDED.assigned_by,
                assigned_at=now(),orientation_completed=true,consent_confirmed=true""",(who,market,admin))
        portal_accounts.audit(conn,admin,"pilot-assigned",f"{who}:{market}")

def unassign(conn,user,market,administrator):
    with conn.transaction():
        admin=account(conn,administrator,("admin",))
        who=portal_accounts.username(user)
        if not conn.execute("UPDATE pricewatch.pilot_assignments SET active=false WHERE username=%s AND market_code=%s",(who,market)).rowcount:
            raise ValueError("assignment not found")
        portal_accounts.audit(conn,admin,"pilot-unassigned",f"{who}:{market}")

def verify_source(conn,source,reviewer,decision,reason,public_sharing,methodology):
    if decision not in ("approved","rejected","revoked") or not reason.strip() or len(reason)>1000:
        raise ValueError("valid decision and private review reason required")
    if decision=="approved" and not(public_sharing and methodology):
        raise ValueError("approval requires rights and methodology attestation")
    with conn.transaction():
        who=account(conn,reviewer,("reviewer","admin"))
        source=code(source)
        row=conn.execute("SELECT enabled FROM pricewatch.sources WHERE code=%s FOR UPDATE",(source,)).fetchone()
        if not row or (decision=="approved" and not row["enabled"]):
            raise ValueError("enabled registered source required")
        # Portal registrations have explicit actor audit. CLI registrations are privileged;
        # independent due diligence must be documented by the operator.
        registrar=conn.execute("""SELECT username FROM pricewatch.portal_audit
                    WHERE action='source-added' AND target=%s ORDER BY id DESC LIMIT 1""",(source,)).fetchone()
        if decision=="approved" and registrar and registrar["username"]==who:
            raise ValueError("source registrar cannot approve their own source")
        conn.execute("""INSERT INTO pricewatch.pilot_source_reviews
                     (source_code,reviewer,decision,reason,public_sharing_checked,methodology_checked)
                     VALUES (%s,%s,%s,%s,%s,%s)""",(source,who,decision,reason,public_sharing,methodology))
        portal_accounts.audit(conn,who,"pilot-source-"+decision,source)

def eligible_source(conn,source):
    return bool(conn.execute("""SELECT 1 FROM pricewatch.pilot_source_status
                                WHERE code=%s AND enabled AND decision='approved'""",(source,)).fetchone())

def assigned(conn,user,market):
    return bool(conn.execute("""SELECT 1 FROM pricewatch.pilot_assignments a
             JOIN pricewatch.portal_users u USING(username)
             WHERE a.username=%s AND a.market_code=%s AND a.active
             AND a.orientation_completed AND a.consent_confirmed AND u.enabled
             AND u.role IN ('reporter','admin')""",(user,market)).fetchone())

def coverage(conn,asof):
    """Private operational report, no real contact information and no invented coverage."""
    start=asof-timedelta(days=6)
    result=[]
    for market,_,name in MARKETS:
        staff=conn.execute("""SELECT count(*) AS n FROM pricewatch.pilot_assignments a
                     JOIN pricewatch.portal_users u USING(username) WHERE market_code=%s AND a.active
                     AND a.orientation_completed AND a.consent_confirmed AND u.enabled
                     AND u.role IN ('reporter','admin')""",(market,)).fetchone()["n"]
        rows=conn.execute("""SELECT DISTINCT product_code FROM pricewatch.observations
                       WHERE market_code=%s AND status='approved' AND price_type='retail'
                       AND observed_on BETWEEN %s AND %s AND product_code=ANY(%s)""",
                       (market,start,asof,list(PRIORITY_PRODUCTS))).fetchall()
        pending=conn.execute("SELECT count(*) AS n FROM pricewatch.observations WHERE market_code=%s AND status='pending'",(market,)).fetchone()["n"]
        covered={r["product_code"] for r in rows}
        result.append(dict(market=market,name=name,active_reporters=staff,reporter_target=2,
                           approved_basket_items=len(covered),basket_target=len(PRIORITY_PRODUCTS),
                           missing_products=[p for p in PRIORITY_PRODUCTS if p not in covered],pending=pending))
    sources=conn.execute("SELECT count(*) AS n FROM pricewatch.pilot_source_status WHERE enabled AND decision='approved'").fetchone()["n"]
    return dict(as_of=asof.isoformat(),window_start=start.isoformat(),verified_sources=sources,markets=result)

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True);sub.add_parser("init")
    a=sub.add_parser("assign");a.add_argument("username");a.add_argument("market",choices=ASSIGNABLE_MARKETS);a.add_argument("--administrator",required=True);a.add_argument("--orientation-complete",action="store_true");a.add_argument("--consent-confirmed",action="store_true")
    u=sub.add_parser("unassign");u.add_argument("username");u.add_argument("market",choices=ASSIGNABLE_MARKETS);u.add_argument("--administrator",required=True)
    v=sub.add_parser("source-review");v.add_argument("source");v.add_argument("decision",choices=["approved","rejected","revoked"]);v.add_argument("--reviewer",required=True);v.add_argument("--reason",required=True);v.add_argument("--public-sharing-checked",action="store_true");v.add_argument("--methodology-checked",action="store_true")
    sub.add_parser("status")
    args=p.parse_args(argv)
    try:
        with store.connect() as conn:
            if args.cmd=="init":migrate(conn)
            elif args.cmd=="assign":assign(conn,args.username,args.market,args.administrator,args.orientation_complete,args.consent_confirmed)
            elif args.cmd=="unassign":unassign(conn,args.username,args.market,args.administrator)
            elif args.cmd=="source-review":verify_source(conn,args.source,args.reviewer,args.decision,args.reason,args.public_sharing_checked,args.methodology_checked)
            elif args.cmd=="status":print(json.dumps(coverage(conn,date.today()),indent=2));return 0
        print("Pilot operation completed")
    except (ValueError,psycopg.Error):
        print("Pilot operation failed. Check migration, enrollment, role, attestations and source state.")
        return 1
    return 0

if __name__=="__main__":raise SystemExit(main())


