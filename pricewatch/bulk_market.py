"""Google Sheets CSV intake, using the same independent evidence queue."""
import csv
import io
import re
from collections import defaultdict
from datetime import date
from . import field, field_evidence
from .catalog import FIELD_BASKET

CODES = tuple(code for _, codes in FIELD_BASKET for code in codes)
HEADER = ("observation_date","city","market",*CODES)

def key(value, city):
    value=re.sub(r"[^a-z0-9]","",value.lower())
    if city=="bo" and value in ("bocitycentralmarket","bobigmarket","bocentralmarketbobigmarket"):
        return "bocentralmarket"
    if city=="freetown" and value in ("bigmarkit","bigmarketbigmarkit"):
        return "bigmarket"
    return value

def resolve(city, label, markets):
    matches=[]
    for m in markets:
        if field.site_city(m["code"])!=city:
            continue
        for kind in ("market","shop","station"):
            suffix=f" ({kind}, {city.title()})"
            if m["name"].endswith(suffix) and (label==m["code"] or key(label,city)==key(m["name"][:-len(suffix)],city)):
                matches.append((m["code"],kind))
    if len(matches)!=1: raise ValueError("Register and assign the exact named site first")
    return matches[0]

def reports(raw, markets, today):
    if not isinstance(raw,str) or len(raw)>160000: raise ValueError("CSV too large")
    reader=csv.DictReader(io.StringIO(raw.lstrip("\ufeff")),strict=True)
    if tuple(reader.fieldnames or ())!=HEADER: raise ValueError("Use the exact Google Sheets template")
    by_date=defaultdict(list); seen=set()
    for index,row in enumerate(reader,2):
        if index>502 or None in row or any(v is None for v in row.values()):
            raise ValueError("Invalid CSV dimensions")
        values=[(code,row[code].strip()) for code in CODES if row[code].strip()]
        if not values: continue
        city=row["city"].strip().lower()
        observed=date.fromisoformat(row["observation_date"].strip())
        if city not in field.CITY_DISTRICTS or observed>today: raise ValueError("Invalid city/date")
        site,kind=resolve(city,row["market"].strip(),markets)
        for product,quotes in values:
            if (field_evidence.CATALOG[product][2]=="Fuel") != (kind=="station"):
                raise ValueError("Fuel requires a named station; food requires a market")
            identity=(observed,site,product)
            if identity in seen or len(seen)>=500: raise ValueError("Duplicate row or over 500 quotations")
            seen.add(identity)
            by_date[observed].append((site,product,quotes.replace("/","|")))
    if not seen: raise ValueError("No observed prices entered")
    batches=[]
    for observed, rows in sorted(by_date.items()):
        for i in range(0,len(rows),field_evidence.MAX_ROWS):
            buf=io.StringIO(); writer=csv.writer(buf)
            writer.writerow(field_evidence.HEADER); writer.writerows(rows[i:i+field_evidence.MAX_ROWS])
            value=buf.getvalue()
            field_evidence.parse(value,observed,today)
            batches.append((observed,value))
    return batches

def queue(conn,raw,markets,today,actor,origin,source):
    batches=reports(raw,markets,today)
    inserted=duplicates=0
    with conn.transaction():
        for day,value in batches:
            i,d=field_evidence.queue(conn,value,day,today,actor,origin,source)
            inserted+=i; duplicates+=d
    return inserted,duplicates
