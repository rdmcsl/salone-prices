"""Collect source-dated WFP observations and optional official/local research leads.
No automatic approval, publication, source registration, or role provisioning.
"""
import argparse
import csv
from datetime import date, datetime
from hashlib import sha256
from html.parser import HTMLParser
import io
import json
import os
import re
from pathlib import Path
import tempfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .model import FIELDS, validate

SOURCE = "wfp-hdx"
SOURCE_NAME = "World Food Programme via HDX (CC BY-IGO)"
DATASET = "https://data.humdata.org/dataset/wfp-food-prices-for-sierra-leone"
RESOURCE = ("https://data.humdata.org/dataset/93388727-fdb4-4eb7-8775-9b5b30ae78fa/"
            "resource/9249a9f4-6e27-4d52-8603-df302ef862eb/download/wfp_food_prices_sle.csv")
S3_PATH = "/hdx-production-filestore/resources/9249a9f4-6e27-4d52-8603-df302ef862eb/wfp_food_prices_sle.csv"
NPRA = "https://pra.gov.sl/"
NPRA_NAME = "National Petroleum Regulatory Authority (Sierra Leone)"
NPRA_PRODUCTS = {"Petrol": "petrol-l", "Diesel": "diesel-l",
                 "Kerosene": "kerosene-l", "Fuel Oil": "fuel-oil-l"}
MAX_BYTES = 20_000_000
REQUIRED = {"date", "admin2", "market", "market_id", "commodity", "commodity_id",
            "unit", "priceflag", "pricetype", "currency", "price"}
# Verify both source ID and exact district/market. WFP's Bo record identifies
# Bonthe district, and Bombali/Kono are not unambiguously Makeni/Koidu.
MARKETS = {("1772", "Freetown", "Western Urban"): "freetown",
           ("342", "Kenema", "Kenema"): "kenema"}
PRODUCTS = {
    ("64", "Rice (imported)", "KG"): ("rice-imported-kg", "kg"),
    ("71", "Rice (local)", "KG"): ("rice-local-kg", "kg"),
    ("68", "Cassava", "KG"): ("cassava-kg", "kg"),
    ("173", "Onions", "KG"): ("onion-kg", "kg"),
    ("62", "Oil (palm)", "L"): ("palm-oil-l", "litre"),
    ("97", "Sugar", "KG"): ("sugar-kg", "kg"),
    ("152", "Fish (bonga)", "KG"): ("bonga-fish-kg", "kg"),
    ("185", "Salt", "KG"): ("salt-kg", "kg"),
    ("51", "Maize", "KG"): ("maize-kg", "kg"),
    ("87", "Sweet potatoes", "KG"): ("sweet-potato-kg", "kg"),
    ("96", "Oil (vegetable)", "L"): ("vegetable-oil-l", "litre"),
}

class ResourceRedirect(HTTPRedirectHandler):
    """Follow only the known HDX storage path. Never persist signed redirect URLs."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if (parts.scheme, parts.hostname, parts.port, parts.path) != (
                "https", "s3.us-east-1.amazonaws.com", None, S3_PATH
        ) or parts.username or parts.password:
            raise ValueError("unexpected resource redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(feed="wfp"):
    opener = build_opener(ResourceRedirect())
    with opener.open(Request(RESOURCE if feed == "wfp" else NPRA, headers={"User-Agent": "SalonePriceWatch/5"}),
                     timeout=45) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("resource too large")
    return raw


def adapt(raw, since, asof):
    """Convert explicitly mapped WFP actual retail quotes to Phase 4 import rows.
    Unknown markets/units and conflicting same-day quotes are not guessed.
    Original SLL is retained so the existing import normalizes it exactly once.
    """
    if since > asof or len(raw) > MAX_BYTES:
        raise ValueError("invalid collection window or resource size")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not reader.fieldnames or not REQUIRED <= set(reader.fieldnames):
        raise ValueError("unexpected WFP schema")
    seen, conflicts = {}, set()
    stats = dict(input_rows=0, outside_window=0, unmapped=0, non_actual=0,
                 invalid=0, duplicates=0, conflict_series=0)
    for item in reader:
        stats["input_rows"] += 1
        try:
            day = date.fromisoformat(item["date"])
        except (TypeError, ValueError):
            stats["invalid"] += 1
            continue
        if not since <= day <= asof:
            stats["outside_window"] += 1
            continue
        market = MARKETS.get((item["market_id"], item["market"], item["admin2"]))
        product = PRODUCTS.get((item["commodity_id"], item["commodity"], item["unit"]))
        if not market or not product:
            stats["unmapped"] += 1
            continue
        if item["priceflag"] != "actual" or item["pricetype"] != "Retail":
            stats["non_actual"] += 1
            continue
        row = dict(date=day.isoformat(), market_code=market, product_code=product[0],
                   unit=product[1], price=item["price"], currency=item["currency"],
                   price_type="retail", source_code=SOURCE, source_url=RESOURCE, supersedes_id="")
        # Never infer denomination from date or numeric magnitude.
        try:
            validated = validate(row, asof)
        except ValueError:
            stats["invalid"] += 1
            continue
        key = (row["date"], market, product[0])
        if key in seen:
            if seen[key][0] != validated["fingerprint"]:
                conflicts.add(key)
            else:
                stats["duplicates"] += 1
        else:
            seen[key] = (validated["fingerprint"], row)
    stats["conflict_series"] = len(conflicts)
    rows = [seen[key][1] for key in sorted(seen) if key not in conflicts]
    stats["candidate_rows"] = len(rows)
    stats["latest_observation"] = max((r["date"] for r in rows), default=None)
    stats["sha256"] = sha256(raw).hexdigest()
    return rows, stats



class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.tokens = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.tokens.append(" ".join(data.split()))


def adapt_npra(raw, since, asof):
    """Parse the explicit homepage official price panel, not change badges or stocks.
    The effective date is a national official price date, never a field quote.
    A changed or ambiguous panel fails closed; historical archive PDFs are manual review.
    """
    if len(raw) > MAX_BYTES or since > asof:
        raise ValueError("invalid collection window or resource size")
    parser = VisibleText()
    parser.feed(raw.decode("utf-8"))
    tokens = parser.tokens
    if tokens.count("Official petroleum prices") != 1 or tokens.count("How we help the public") != 1:
        raise ValueError("unexpected official notice layout")
    panel = tokens[tokens.index("Official petroleum prices"):tokens.index("How we help the public")]
    if panel.count("Effective date") != 1:
        raise ValueError("missing effective date")
    effective = datetime.strptime(panel[panel.index("Effective date") + 1], "%d %B %Y").date()
    rows = []
    for label, product in NPRA_PRODUCTS.items():
        indexes = [i for i, token in enumerate(panel) if token == label]
        if len(indexes) != 1:
            raise ValueError("missing or ambiguous product")
        fields = panel[indexes[0] + 1:indexes[0] + 6]
        if len(fields) != 5 or fields[:2] != ["Official", "NLe"] or fields[3:] != ["per", "Litre"]:
            raise ValueError("unexpected official price format")
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,6})?", fields[2]):
            raise ValueError("invalid official amount")
        row = dict(date=effective.isoformat(), product_code=product, market_code="national",
                   unit="litre", price=fields[2], currency="SLE", price_type="official",
                   source_code="npra-sl", source_url=NPRA, supersedes_id="")
        validate(row, asof)
        if since <= effective <= asof:
            rows.append(row)
    return rows, dict(candidate_rows=len(rows), latest_observation=effective.isoformat() if rows else None,
                      sha256=sha256(raw).hexdigest(), effective_date=effective.isoformat())


def atomic_write(path, writer):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=path.parent,
                                         delete=False) as handle:
            tmp = Path(handle.name)
            writer(handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def write_csv(path, rows):
    def write(handle):
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    atomic_write(path, write)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed", choices=("wfp", "npra"), default="wfp")
    parser.add_argument("--since", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--output", type=Path, required=True, help="private candidate CSV")
    parser.add_argument("--input", type=Path, help="previously downloaded WFP CSV (offline replay)")
    parser.add_argument("--submitter", help="enrolled assigned reporter; submit pending to staging only")
    parser.add_argument("--discover", action="store_true", help="also write private official/local search leads")
    args = parser.parse_args(argv)
    try:
        if args.as_of > date.today():
            raise ValueError("future collection window")
        raw = args.input.read_bytes() if args.input else fetch(args.feed)
        adapter = adapt if args.feed == "wfp" else adapt_npra
        rows, stats = adapter(raw, args.since, args.as_of)
        if not rows:
            raise ValueError("no qualified rows")
        write_csv(args.output, rows)
        manifest = dict(stats, source=SOURCE_NAME if args.feed == "wfp" else NPRA_NAME,
                        dataset=DATASET if args.feed == "wfp" else NPRA,
                        resource=RESOURCE if args.feed == "wfp" else NPRA,
                        since=args.since.isoformat(), as_of=args.as_of.isoformat(),
                        status="candidates-only")
        atomic_write(str(args.output) + ".json", lambda f: json.dump(manifest, f, indent=2))
        print(json.dumps(manifest))
        if args.submitter:
            # Import uses Phase 4's enrollment, assignment and independently reviewed source checks.
            # Never use a production DSN or disable pilot rules for automated submissions.
            from psycopg.conninfo import conninfo_to_dict
            from . import store
            if (os.environ.get("PRICEWATCH_STAGING") != "true" or
                    os.environ.get("PRICEWATCH_PILOT_MODE") != "true" or
                    conninfo_to_dict(os.environ.get("PRICEWATCH_DATABASE_URL", "")).get("dbname")
                    != "pricewatch_staging"):
                raise ValueError("collector submission requires isolated staging pilot")
            with store.connect() as conn:
                info = conn.execute("""SELECT current_database() AS db,
                    NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR
                      has_schema_privilege(current_user, 'pricewatch', 'CREATE')) AS restricted
                    FROM pg_roles WHERE rolname = current_user""").fetchone()
                if info["db"] != "pricewatch_staging" or not info["restricted"]:
                    raise ValueError("wrong connected database")
                print(json.dumps(store.ingest(conn, rows, args.submitter, args.as_of)))
        if args.discover:
            from .discovery import discover
            leads, errors = discover(args.as_of)
            atomic_write(str(args.output) + ".leads.json",
                         lambda f: json.dump({"leads": leads, "failed_queries": errors,
                                              "status": "unverified-leads-only"}, f, indent=2))
            if errors:
                return 2
    except Exception:
        # No raw network exceptions, signed redirects, DSNs or private rows in job logs.
        print("Collection failed; check source availability, schema, window, enrollment and staging configuration.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
