"""Separate weekly city comparison from same-day verified index and field reports."""
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from .comparison import collect_quotes, money, percent
from .city_reports import BO_DAY, BO_FIELD_QUOTES, FREETOWN_RECEIVED_DAY, FREETOWN_FIELD_QUOTES, FREETOWN_FUEL_QUOTES

def week_start(day):
    return day-timedelta(days=day.weekday())

def gap(bo, ft):
    delta=bo-ft
    return dict(delta=money(abs(delta)),pct=f"{abs(delta)/ft*100:.2f}%",
                higher="Bo" if delta>0 else "Freetown" if delta<0 else "Equal",
                tone="bo-higher" if delta>0 else "ft-higher" if delta<0 else "equal",
                signed=money(delta))

def field_week():
    bo={code:median([Decimal(q) for q in qs]) for code,qs in BO_FIELD_QUOTES}
    ft={code:Decimal(q) for code,_,_,_,q in FREETOWN_FIELD_QUOTES if q is not None}
    fuel=[]
    for code,label,index in (("petrol-l","Petrol",1),("diesel-l","Diesel",2)):
        station_values=[Decimal(s[index]) for s in FREETOWN_FUEL_QUOTES]
        value=median(station_values)
        min_price=min(station_values)
        low_stations=", ".join(s[0] for s in FREETOWN_FUEL_QUOTES if Decimal(s[index])==min_price)
        fuel.append(dict(code=code,name=label,unit="litre",bo=money(bo[code]),ft=money(value),
                         range=f"{money(min_price)}–{money(max(station_values))}",
                         low_station=low_stations,low_price=money(min_price),
                         low_gap=gap(bo[code],min_price),**gap(bo[code],value)))
    provisional=[]
    for code,ft_code,label,unit in (("rice-imported-50kg","ft-rice-50kg","Rice","50 kg"),
                                    ("rice-imported-25kg","ft-rice-25kg","Rice","25 kg")):
        provisional.append(dict(code=code,name=label,unit=unit,bo=money(bo[code]),ft=money(ft[ft_code]),
                                **gap(bo[code],ft[ft_code])))
    return dict(bo_date=BO_DAY.isoformat(),ft_received=FREETOWN_RECEIVED_DAY.isoformat(),
                fuel=fuel,provisional=provisional)

def weekly_dashboard(snapshot,today,requested=None):
    """Latest approved daily city quote within each Monday–Sunday reporting week.
    No stale carry-forward, package conversion, or blending field with approved data.
    Week-over-week deltas require the same cited sites and exact product.
    """
    try:
        _, products, quotes, _ = collect_quotes(snapshot,"All")
    except (ValueError,TypeError):
        products,quotes=[],{}
    latest={}
    for (code,city,day),q in quotes.items():
        observed=date.fromisoformat(day)
        if observed>today:
            continue
        week=week_start(observed).isoformat()
        key=(week,code,city)
        if key not in latest or day>latest[key]["date"]:
            latest[key]=q
    weeks={key[0] for key in latest}
    field_key=week_start(FREETOWN_RECEIVED_DAY).isoformat()
    field_ready=today>=FREETOWN_RECEIVED_DAY
    if field_ready:
        weeks.add(field_key)
    if not weeks:
        weeks.add(week_start(today).isoformat())
    weeks=sorted(weeks,reverse=True)
    matched_weeks={week for week,code,city in latest if city=="bo" and (week,code,"freetown") in latest}
    if field_ready:
        matched_weeks.add(field_key)
    default=max(matched_weeks) if matched_weeks else weeks[0]
    selected=requested if requested in weeks else default
    start=date.fromisoformat(selected)
    prior=(start-timedelta(days=7)).isoformat()
    rows=[]
    for code,name,category,unit in products:
        b=latest.get((selected,code,"bo")); f=latest.get((selected,code,"freetown"))
        if not b or not f:
            continue
        def previous(city,q):
            p=latest.get((prior,code,city))
            if not p or not q["sites"] or {s["site_code"] for s in q["sites"]}!={s["site_code"] for s in p["sites"]}:
                return "—"
            return percent((q["value"]/p["value"]-1)*100)
        rows.append(dict(code=code,name=name,unit=unit,category=category,bo=b,ft=f,
                         bo_weekly=previous("bo",b),ft_weekly=previous("freetown",f),
                         **gap(b["value"],f["value"])))
    options=[dict(value=w,label=f"{w} to {(date.fromisoformat(w)+timedelta(days=6)).isoformat()}") for w in weeks]
    return dict(start=selected,end=(start+timedelta(days=6)).isoformat(),options=options,rows=rows,
                field=field_week() if field_ready and selected==field_key else None)
