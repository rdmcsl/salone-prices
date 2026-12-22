"""Owner-only provisioning for named survey sites and telephone sign-in staff."""
import argparse
import getpass
import secrets
import psycopg
from . import field, store, pilot, portal_accounts


def register_site(conn, city, slug, name, kind):
    market = field.site_code(city, slug)
    label = str(name).strip()
    if not label or len(label)>100 or any(ord(c)<32 for c in label) or kind not in field.SITE_TYPES:
        raise ValueError("Invalid site name/type")
    # City and site identity are explicit; do not infer city from district alone.
    name = f"{label} ({kind}, {city.title()})"
    conn.execute("INSERT INTO pricewatch.markets(code,district_code,name) VALUES (%s,%s,%s)",
                 (market, field.CITY_DISTRICTS[city], name))
    return market


def enroll(conn, phone, password, site, administrator):
    alias = field.phone_alias(phone)
    if not field.site_city(site):
        raise ValueError("Named survey site required")
    with conn.transaction():
        pilot.account(conn, administrator, ("admin",))
        portal_accounts.create(conn, alias, password, "reporter")
        pilot.assign(conn, alias, site, administrator, True, True)
    return alias


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    a=sub.add_parser("site"); a.add_argument("city",choices=field.CITY_DISTRICTS); a.add_argument("slug"); a.add_argument("name"); a.add_argument("kind",choices=field.SITE_TYPES)
    for cmd in ("enroll","enroll-whatsapp","assign","reset","disable","enable"):
        a=sub.add_parser(cmd)
        if cmd in ("enroll","enroll-whatsapp","assign"):
            a.add_argument("site"); a.add_argument("--administrator",required=True)
            a.add_argument("--orientation-complete",action="store_true")
            a.add_argument("--consent-confirmed",action="store_true")
    args=p.parse_args(argv)
    try:
        with store.connect() as conn:
            if args.cmd=="site":
                print("Named survey site registered:",register_site(conn,args.city,args.slug,args.name,args.kind))
            else:
                phone=getpass.getpass("Registered Sierra Leone staff telephone: ")
                alias=field.phone_alias(phone)
                if args.cmd in ("enroll","enroll-whatsapp","assign") and not (args.orientation_complete and args.consent_confirmed):
                    raise ValueError("Orientation and consent required")
                if args.cmd=="enroll-whatsapp":
                    enroll(conn,phone,secrets.token_urlsafe(48),args.site,args.administrator)
                elif args.cmd in ("enroll","reset"):
                    pw=getpass.getpass("Staff password (12+ characters): ")
                    if pw!=getpass.getpass("Repeat password: "): raise ValueError("Passwords differ")
                    if args.cmd=="enroll":
                        enroll(conn,phone,pw,args.site,args.administrator)
                    else:
                        portal_accounts.reset(conn,alias,pw)
                elif args.cmd=="assign":
                    if not field.site_city(args.site): raise ValueError("Named survey site required")
                    pilot.assign(conn,alias,args.site,args.administrator,True,True)
                else:
                    portal_accounts.set_enabled(conn,alias,args.cmd=="enable")
        print("Operation completed")
    except (ValueError,psycopg.Error,EOFError):
        print("Operation failed; check owner connection, staff key, site and account settings.")
        return 1
    return 0

if __name__=="__main__": raise SystemExit(main())

