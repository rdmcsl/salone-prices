"""Public, independently labelled city bulletins and latest approved city records.

The inaugural field bulletin is expressly authorized for public display by
the project owner. It is not an observation in the verified database and
must never be passed to the comparative index or verified history API.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
from statistics import median
from .catalog import FIELD_BASKET, PRODUCTS, UNCALIBRATED_PACKAGES
from .comparison import money, EXCLUDED_PRODUCTS
from .field import site_city
from .model import url_host

CATALOG = {p[0]:p[1:] for p in PRODUCTS}
GROUPS = {code:label for label,codes in FIELD_BASKET for code in codes}
ORDER = {code:i for i,code in enumerate(GROUPS)}

# The original vendor quotes as supplied by the owner for public publication.
BO_DAY = date(2026,12,30)
BO_FIELD_QUOTES = (
    ("vegetable-oil-batta", (870,)),
    ("vegetable-oil-2gal", (450,)),
    ("vegetable-oil-1gal", (250,)),
    ("salt-25kg", (170,)),
    ("onion-full-bag", (800,850)),
    ("onion-25kg", (400,)),
    ("pepper-dry-cup", (7,)),
    ("pepper-raw-cup", (15,)),
    ("pepper-dry-full-bag", (2500,)),
    ("rice-imported-50kg", (850,820,800)),
    ("rice-imported-25kg", (440,420)),
    ("rice-local-ruff-cup", (6,)),
    ("maize-cup", (12,)),
    ("petrol-l", (40,)),
    ("diesel-l", (45,)),
    ("kerosene-l", (40,)),
)

def bo_bulletin(today):
    if today < BO_DAY:
        return []
    rows=[]
    for code, originals in BO_FIELD_QUOTES:
        name,category,unit=CATALOG[code]
        quotes=[Decimal(v) for v in originals]
        low,high=min(quotes),max(quotes)
        rows.append(dict(code=code,group=GROUPS[code],name=name,unit=unit,
            location="BP" if category=="Fuel" else "Bo City Central Market",
            quoted=money(low) if low==high else f"{money(low)}–{money(high)}",
            originals=[money(q) for q in quotes],median=money(median(quotes)),
            uncalibrated=code in UNCALIBRATED_PACKAGES))
    return rows

def latest_city_prices(snapshot):
    """Latest approved retail row per package and named site, without pairing.
    Dates and locations remain explicit; do not substitute national schedules.
    """
    latest={}
    cities={"bo":[],"freetown":[]}
    try:
        asof=date.fromisoformat(snapshot.get("as_of",""))
    except (TypeError,ValueError):
        return cities
    for row in snapshot.get("history",[]):
        try:
            code=row["product_code"]; market=row["market_code"]
            city=site_city(market) or (market if market=="freetown" else None)
            if city not in cities or code in EXCLUDED_PRODUCTS or row["price_type"]!="retail":
                continue
            name,category,unit=CATALOG[code]
            day=date.fromisoformat(row["date"]); price=Decimal(str(row["price_nle"]))
            if day>asof or unit!=row["unit"] or category!=row["category"] or not price.is_finite() or not 0<price<Decimal("1e14"):
                continue
            location=row["market"].strip()
            if not location or (site_city(market) and location==market):
                continue
            sources=[]
            for source in row["sources"]:
                try:
                    url_host(source["source_url"])
                    sources.append({"source_name":source["source_name"],"source_url":source["source_url"]})
                except (KeyError,TypeError,ValueError):
                    continue
            if not sources:
                continue
            key=(city,code,market)
            if key in latest and latest[key]["date"]>=day.isoformat():
                continue
            latest[key]=dict(code=code,name=name,unit=unit,group=GROUPS.get(code,category),
                date=day.isoformat(),location=location if market!="freetown" else "Freetown (specific market not supplied)",
                price=money(price),sources=sources,age=(asof-day).days,
                uncalibrated=code in UNCALIBRATED_PACKAGES)
        except (KeyError,TypeError,ValueError,InvalidOperation,AttributeError):
            continue
    for (city,_,_),row in latest.items():
        cities[city].append(row)
    for rows in cities.values():
        rows.sort(key=lambda r:(ORDER.get(r["code"],999),r["name"],r["unit"],r["location"]))
    return cities
