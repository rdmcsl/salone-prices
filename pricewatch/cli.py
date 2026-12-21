"""Private operator CLI. No public HTTP mutations or secret-bearing data in Git."""
import argparse
import csv
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path
import psycopg
from . import store
from .catalog import MARKETS, PRODUCTS
from .discovery import discover

def prototype_rows(rows, source_code):
    """Map old prototype labels explicitly. Ignore previous verified_by and notes."""
    products = {(name.casefold(), unit.casefold()): code for code,name,_,unit in PRODUCTS}
    markets = {name.casefold(): code for code,_,name in MARKETS}
    for r in rows:
        p = products.get((r["commodity"].strip().casefold(),r["unit"].strip().casefold()))
        m = markets.get(r["market"].strip().casefold())
        if not p or not m:
            raise ValueError("unmapped prototype product/unit or market; normalize manually")
        yield dict(date=r["date"],product_code=p,market_code=m,unit=r["unit"].strip(),
                   price=r["price_nle"],currency="SLE",price_type=r["price_type"],
                   source_code=source_code,source_url=r["source_url"])

def atomic_export(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".pricewatch-",delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(data,out,ensure_ascii=False,indent=2,allow_nan=False)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)

def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd",required=True)
    sub.add_parser("init")
    src=sub.add_parser("source-add"); src.add_argument("code"); src.add_argument("name"); src.add_argument("host")
    imp=sub.add_parser("import-csv"); imp.add_argument("path"); imp.add_argument("--submitter",required=True)
    imp.add_argument("--prototype-source",help="explicit registered source to map an old prototype CSV")
    sub.add_parser("pending")
    rev=sub.add_parser("review"); rev.add_argument("id",type=int); rev.add_argument("decision",choices=["approved","rejected"])
    rev.add_argument("--reviewer",required=True); rev.add_argument("--reason",required=True)
    exp=sub.add_parser("export"); exp.add_argument("--output",required=True)
    exp.add_argument("--as-of",type=date.fromisoformat,default=date.today())
    sub.add_parser("discover"); sub.add_parser("leads")
    return ap

def main(argv=None):
    ap=parser(); a=ap.parse_args(argv)
    try:
        if a.cmd=="export" and a.as_of > date.today():
            raise ValueError("future snapshots are not allowed")
        with store.connect() as conn:
            if a.cmd=="init":
                store.bootstrap(conn); print("Schema and pilot catalogue ready")
            elif a.cmd=="source-add":
                store.add_source(conn,a.code,a.name,a.host); print("Source registered")
            elif a.cmd=="import-csv":
                with open(a.path,encoding="utf-8-sig",newline="") as f:
                    rows=csv.DictReader(f)
                    if a.prototype_source: rows=prototype_rows(rows,a.prototype_source)
                    print(json.dumps(store.ingest(conn,rows,a.submitter,date.today())))
            elif a.cmd=="pending":
                print(json.dumps(store.pending(conn),default=str,indent=2))
            elif a.cmd=="review":
                store.review(conn,a.id,a.decision,a.reviewer,a.reason); print("Review recorded")
            elif a.cmd=="export":
                result=store.snapshot(conn,a.as_of)
                atomic_export(a.output,result); print(f"Exported {len(result['history'])} approved daily series")
            elif a.cmd=="discover":
                leads,errors=discover(date.today());store.save_leads(conn,leads)
                print(f"Private research leads: {len(leads)}; failed queries: {errors}")
                if errors: return 2
            elif a.cmd=="leads":
                print(json.dumps(conn.execute("SELECT url,title,last_seen_at FROM pricewatch.research_leads ORDER BY last_seen_at DESC").fetchall(),default=str,indent=2))
    except (ValueError, psycopg.Error, OSError, KeyError):
        print("Operation failed. Check inputs, source registration, database connection and review constraints. No credentials or raw records printed.",file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":
    raise SystemExit(main())
