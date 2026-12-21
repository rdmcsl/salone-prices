"""Validated import contract and deterministic, comparable price summaries."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from hashlib import sha256
from urllib.parse import urlsplit
import json
import re
from statistics import median

TYPES = {"retail", "wholesale", "official"}
FIELDS = ("date", "product_code", "market_code", "unit", "price", "currency",
          "price_type", "source_code", "source_url", "supersedes_id")
CODE = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")

def code(value):
    value = str(value or "").strip()
    if not CODE.fullmatch(value):
        raise ValueError("invalid catalogue or source code")
    return value

def url_host(url):
    if not isinstance(url, str) or len(url) > 2000 or any(c.isspace() or ord(c) < 32 for c in url):
        raise ValueError("invalid evidence URL")
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment or parts.port not in (None, 443)):
        raise ValueError("evidence must be a public HTTPS URL without credentials, query or fragment")
    return parts.hostname.lower()

def normalize_price(value, currency):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount <= 0 or amount >= Decimal("1e14"):
            raise ValueError("invalid price")
        if amount != amount.quantize(Decimal("0.000001")):
            raise ValueError("price has more than six decimal places")
        if currency not in {"SLE", "SLL"}:
            raise ValueError("currency must explicitly be SLE or SLL")
        normalized = amount if currency == "SLE" else amount / 1000
        if normalized != normalized.quantize(Decimal("0.000001")) or normalized <= 0:
            raise ValueError("converted price exceeds supported precision")
        return amount, normalized
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("invalid price or currency") from exc

def validate(row, asof):
    observed = date.fromisoformat(str(row.get("date", "")))
    if observed > asof:
        raise ValueError("observation date is in the future")
    unit = str(row.get("unit", "")).strip()
    if not unit:
        raise ValueError("unit required")
    currency = str(row.get("currency", "")).strip().upper()
    original, normalized = normalize_price(row.get("price"), currency)
    typ = str(row.get("price_type", "")).strip()
    if typ not in TYPES:
        raise ValueError("invalid price type")
    url = str(row.get("source_url", "")).strip()
    host = url_host(url)
    predecessor = str(row.get("supersedes_id") or "").strip()
    if predecessor and (not predecessor.isdecimal() or int(predecessor) < 1):
        raise ValueError("invalid correction reference")
    result = dict(observed_on=observed, product_code=code(row.get("product_code")),
                  market_code=code(row.get("market_code")), unit=unit, original_price=original,
                  original_currency=currency, price_sle=normalized, price_type=typ,
                  source_code=code(row.get("source_code")), evidence_url=url, host=host,
                  supersedes_id=int(predecessor) if predecessor else None)
    if result["market_code"] == "national" and typ != "official":
        raise ValueError("national scope is official only")
    identity = [observed.isoformat(), result["product_code"], result["market_code"], unit,
                currency, format(original.normalize(), "f"), typ, result["source_code"], url,
                result["supersedes_id"]]
    result["fingerprint"] = sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
    return result

def report(rows, asof):
    """Use latest observation day in each seven-day window, median across sources.
    Keep all approved daily aggregates as history. Never export private actor or note fields.
    """
    daily = defaultdict(list)
    for row in rows:
        day = row["observed_on"]
        if day > asof:
            continue
        daily[(row["product_code"], row["market_code"], row["price_type"], day)].append(row)
    series = defaultdict(list)
    for (product, market, typ, day), quotes in sorted(daily.items()):
        first = quotes[0]
        value = median([q["price_sle"] for q in quotes])
        record = dict(product_code=product, commodity=first["commodity"], market_code=market,
                      market=first["market"], district=first["district"], unit=first["unit"],
                      category=first["category"], price_type=typ, date=day.isoformat(),
                      price_nle=float(value), source_count=len(quotes),
                      sources=[{"source_name": q["source_name"], "source_url": q["source_url"]}
                               for q in sorted(quotes, key=lambda q: q["source_code"])])
        series[(product, market, typ)].append(record)
    current, historical, history = [], [], []
    for records in series.values():
        records.sort(key=lambda r: r["date"], reverse=True)
        history.extend(records)
        fresh = [r for r in records if (asof-date.fromisoformat(r["date"])).days <= 6]
        prior = [r for r in records if 7 <= (asof-date.fromisoformat(r["date"])).days <= 13]
        if not fresh:
            historical.append(records[0])
            continue
        latest, previous = fresh[0], prior[0] if prior else None
        change = (Decimal(str(latest["price_nle"])) - Decimal(str(previous["price_nle"]))) if previous else None
        pct = (change / Decimal(str(previous["price_nle"])) * 100) if previous else None
        current.append(dict(latest, previous_nle=previous["price_nle"] if previous else None,
                            previous_date=previous["date"] if previous else None,
                            previous_sources=previous["sources"] if previous else [],
                            change_nle=float(change) if change is not None else None,
                            change_pct=float(round(pct, 2)) if pct is not None else None,
                            status="BASELINE" if change is None else "UP" if change > 0 else "DOWN" if change < 0 else "UNCHANGED"))
    return dict(as_of=asof.isoformat(), currency="SLE", current=current, historical=historical, history=history)

