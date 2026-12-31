"""Public matched city-day retail quotes; unmatched observations remain in storage."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from statistics import median
from collections import defaultdict
from .field import site_city

from .catalog import PRODUCTS, UNCALIBRATED_PACKAGES
from .model import url_host

CITIES = (("bo", "Bo"), ("freetown", "Freetown"))
BASELINE = "freetown"
EXCLUDED_PRODUCTS = {"fuel-oil-l"}
COMPARISON_EXCLUDED_PRODUCTS = EXCLUDED_PRODUCTS | UNCALIBRATED_PACKAGES
CATEGORIES = ("Food", "Fuel", "Construction", "All")
MIN_BASKET = 3
CATALOG = {code: (name, category, unit) for code, name, category, unit in PRODUCTS}


def money(value):
    return f"{value:,.2f}" if value == value.quantize(Decimal(".01")) else f"{value:,.6f}".rstrip("0")


def difference(a, b):
    """A relative to B; no inference if either quote is missing."""
    return (a["value"] / b["value"] - 1) * 100 if a and b else None


def percent(value):
    return f"{value:+.1f}%" if value is not None else "—"


def sponsor_link(value):
    try:
        p = urlsplit(value)
        if p.scheme == "https" and p.hostname and not p.username and not p.password and not any(c.isspace() or ord(c) < 32 or c == "\\" for c in value):
            return value
    except ValueError:
        pass
    return None


def collect_quotes(snapshot, category="Food"):
    category = category if category in CATEGORIES else "Food"
    asof = date.fromisoformat(snapshot["as_of"]) if snapshot.get("as_of") else None
    quotes = {}
    site_quotes = defaultdict(dict)
    products = [p for p in PRODUCTS if p[0] not in COMPARISON_EXCLUDED_PRODUCTS and (category == "All" or p[2] == category)]
    codes = {p[0] for p in products}
    for r in snapshot.get("history", []):
        try:
            code, city, typ = r["product_code"], r["market_code"], r["price_type"]
            if code in COMPARISON_EXCLUDED_PRODUCTS:
                continue
            name, cat, unit = CATALOG[code]
            day = date.fromisoformat(r["date"])
            value = Decimal(str(r["price_nle"]))
            if not asof or day > asof or unit != r["unit"] or cat != r["category"] or not value.is_finite() or not 0 < value < Decimal("1e14"):
                continue
            sources = []
            for s in r["sources"]:
                try:
                    url_host(s["source_url"])
                    sources.append({"source_name": s["source_name"], "source_url": s["source_url"]})
                except (KeyError, ValueError, TypeError):
                    continue
            if not sources:
                continue
            quote = dict(value=value, price=money(value), date=day.isoformat(), sources=sources,
                         name=name, unit=unit, age=(asof-day).days,
                         location=r.get("market",city), site_code=city)
            if typ == "retail" and code in codes:
                named_city = site_city(city)
                if named_city in dict(CITIES) and r.get("market", "").strip() and r["market"] != city:
                    site_quotes[(code,named_city,day.isoformat())][city] = quote
                elif city == BASELINE:
                    quote["sites"] = []
                    quote["basis"] = "Freetown city-level source · named market unavailable"
                    quotes[(code,city,day.isoformat())] = quote
        except (KeyError, ValueError, TypeError, InvalidOperation):
            continue
    # Weight each distinct site equally; do not blend an existing city aggregate
    # with named sites, which might double-count its underlying observations.
    for key, locations in site_quotes.items():
        sites = sorted(locations.values(),key=lambda q:q["location"])
        value = median([q["value"] for q in sites])
        sources = list({(s["source_name"],s["source_url"]):s for q in sites for s in q["sources"]}.values())
        quotes[key] = dict(sites[0],value=value,price=money(value),sites=sites,sources=sources,
                           basis=(sites[0]["location"] if len(sites)==1 else f"Median of {len(sites)} named sites"))
    pairs = {(code, day) for code, city, day in quotes
             if city == "bo" and (code, BASELINE, day) in quotes}
    return asof, products, quotes, pairs


def comparison(snapshot, category="Food", selected_date=None, product=None):
    category = category if category in CATEGORIES else "Food"
    asof, products, quotes, pairs = collect_quotes(snapshot, category)
    days = sorted({day for _, day in pairs}, reverse=True)
    # An explicitly requested day with no pairs stays empty; never silently
    # use a different day for that request.
    selected = selected_date if selected_date in days else (None if selected_date else (days[0] if days else None))
    previous = (date.fromisoformat(selected)-timedelta(days=7)).isoformat() if selected else None
    rows = []
    for code, name, cat, unit in products:
        if (code, selected) not in pairs:
            continue
        cells = {city: quotes[(code, city, selected)] for city, _ in CITIES}
        changes = {}
        for city,_ in CITIES:
            current,prior = cells[city],quotes.get((code,city,previous))
            # Weekly variation is not comparable if the sampled site set changed.
            if (code, previous) in pairs and current and prior and {q["site_code"] for q in current["sites"]} == {q["site_code"] for q in prior["sites"]}:
                changes[city] = percent(difference(current,prior))
            else:
                changes[city] = "—"
        maximum = max([q["value"] for q in cells.values() if q] or [Decimal(1)])
        rows.append(dict(code=code, name=name, category=cat, unit=unit, cells=cells, weekly=changes,
                         maximum=maximum, available=sum(q is not None for q in cells.values()),
                         bo_ft=percent(difference(cells["bo"], cells[BASELINE])),
                         bo_ft_nle=(f'{cells["bo"]["value"]-cells[BASELINE]["value"]:+,.2f}' if cells["bo"] and cells[BASELINE] else "—")))
    rows.sort(key=lambda r: -r["available"])
    indices = []
    for city, label in CITIES:
        matched = [r for r in rows if r["cells"][city] and r["cells"][BASELINE]]
        n = len(matched)
        score = sum((r["cells"][city]["value"]/r["cells"][BASELINE]["value"]*100 for r in matched), Decimal(0))/n if n >= MIN_BASKET else None
        count = sum(r["cells"][city] is not None for r in rows)
        indices.append(dict(code=city, name=label, count=count, matched=n,
                            index=f"{score:.1f}" if score is not None else None,
                            change=percent(score-100) if score is not None else None))
    featured = next((r for r in rows if r["code"] == product), None)
    if featured is None:
        featured = next((r for r in rows if r["available"] >= 2), rows[0] if rows else None)
    return dict(category=category, categories=CATEGORIES, cities=CITIES, rows=rows, indices=indices,
                dates=days, selected=selected, requested=selected_date, as_of=asof.isoformat() if asof else None,
                age=(asof-date.fromisoformat(selected)).days if selected else None, previous=previous,
                featured=featured, national=[],
                total=sum(r["available"] for r in rows), min_basket=MIN_BASKET)


def matched_history(snapshot):
    """Public history contains the same city-level matched pairs as the dashboard.
    Site names and citations survive aggregation; underlying DB rows are untouched.
    """
    asof, _, quotes, pairs = collect_quotes(snapshot, "All")
    series = defaultdict(list)
    for code, day in sorted(pairs):
        name, category, unit = CATALOG[code]
        for city, label in CITIES:
            q = quotes[(code, city, day)]
            series[(code, city)].append(dict(
                product_code=code, commodity=name, market_code=city, market=q["basis"],
                district="Bo" if city=="bo" else "Western Area Urban",
                unit=unit, category=category, price_type="retail", date=day,
                price_nle=float(q["value"]), source_count=len(q["sources"]),
                sources=q["sources"], site_names=[site["location"] for site in q["sites"]]))
    current, historical, history = [], [], []
    for (code,city), records in sorted(series.items()):
        records.sort(key=lambda r:r["date"], reverse=True)
        history.extend(records)
        latest=records[0]
        if (asof-date.fromisoformat(latest["date"])).days > 6:
            historical.append(latest)
            continue
        prior_day=(date.fromisoformat(latest["date"])-timedelta(days=7)).isoformat()
        prior=next((r for r in records if r["date"]==prior_day),None)
        q=quotes[(code,city,latest["date"])]
        p=quotes.get((code,city,prior_day))
        if prior and {s["site_code"] for s in q["sites"]}!={s["site_code"] for s in p["sites"]}:
            prior=None
        delta=q["value"]-p["value"] if prior else None
        pct=delta/p["value"]*100 if prior else None
        current.append(dict(latest,previous_nle=prior["price_nle"] if prior else None,
            previous_date=prior["date"] if prior else None,previous_sources=prior["sources"] if prior else [],
            change_nle=float(delta) if delta is not None else None,
            change_pct=float(round(pct,2)) if pct is not None else None,
            status="BASELINE" if delta is None else "UP" if delta>0 else "DOWN" if delta<0 else "UNCHANGED"))
    return dict(as_of=asof.isoformat() if asof else None,currency="SLE",
                current=current,historical=historical,history=history)
