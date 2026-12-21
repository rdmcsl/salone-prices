"""Public, non-mutating smoke checks for an explicitly supplied staging HTTPS URL."""
import argparse
import csv,io,json
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
from urllib.parse import urlsplit

def validate_snapshot(data):
    if not isinstance(data,dict) or data.get("currency")!="SLE":raise ValueError("bad currency")
    allowed={"product_code","commodity","market_code","market","district","unit","category","price_type","date","price_nle","source_count","sources","previous_nle","previous_date","previous_sources","change_nle","change_pct","status"}
    if set(data)-{"as_of","currency","current","historical","history"}:raise ValueError("unexpected snapshot fields")
    for key in ("current","historical","history"):
        if not isinstance(data.get(key),list):raise ValueError("missing snapshot series")
        for row in data[key]:
            if set(row)-allowed or any(set(s)-{"source_name","source_url"} for key in ("sources","previous_sources") for s in row.get(key,[])):
                raise ValueError("private or unexpected fields in public data")

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("base_url");a=p.parse_args(argv)
    base=a.base_url.rstrip("/")
    u=urlsplit(base)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.path or u.query or u.fragment:
        p.error("supply the approved staging HTTPS origin, without credentials or path")
    class SameOriginRedirect(HTTPRedirectHandler):
        def redirect_request(self,req,fp,code,msg,headers,newurl):
            target=urlsplit(newurl)
            if target.scheme!="https" or target.netloc!=u.netloc:
                raise ValueError("redirect outside staging origin")
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    opener=build_opener(SameOriginRedirect())
    def fetch(path,codes=(200,)):
        try:
            with opener.open(Request(base+path,headers={"User-Agent":"PriceWatchStagingSmoke/1.0"}),timeout=10) as resp:
                if resp.status not in codes:raise ValueError("unexpected HTTP status")
                if urlsplit(resp.geturl()).netloc!=u.netloc:raise ValueError("redirect outside staging origin")
                body=resp.read(8_000_001)
                if len(body)>8_000_000:raise ValueError("response too large")
                return body
        except HTTPError as exc:
            if exc.code in codes:return b""
            raise
    try:
        if json.loads(fetch("/live")).get("status")!="alive":raise ValueError("liveness")
        if json.loads(fetch("/ready")).get("status")!="ready":raise ValueError("readiness")
        if b"Salone Price Watch" not in fetch("/price-watch/"):raise ValueError("website")
        validate_snapshot(json.loads(fetch("/price-watch/api/prices")))
        header=next(csv.reader(io.StringIO(fetch("/price-watch/api/prices.csv").decode())))
        if header!=["date","district","market","commodity","unit","price_type","price_sle","source_count","sources"]:raise ValueError("CSV projection")
        if b"Sign in" not in fetch("/price-watch/portal"):raise ValueError("authentication gate")
        for path in ("/admin","/signup","/ussd","/webhooks/orange-money"):
            fetch(path,(404,))
    except (OSError,ValueError,KeyError,StopIteration):
        print("Staging smoke failed; check readiness, public projection and auth gate.")
        return 1
    print("Staging smoke passed (read-only; no test data created)")
    return 0

if __name__=="__main__":raise SystemExit(main())

