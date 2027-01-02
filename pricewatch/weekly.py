"""Separate weekly city comparison from same-day verified index and field reports."""
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from .comparison import collect_quotes, money, percent
from .city_reports import BO_DAY, BO_FIELD_QUOTES, FREETOWN_RECEIVED_DAY, FREETOWN_FIELD_QUOTES, FREETOWN_FUEL_QUOTES, bo_bulletin, freetown_bulletin, latest_city_prices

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
                fuel=fuel,provisional=provisional, matrix=field_matrix(fuel,provisional))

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
    default=weeks[0]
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
    # Display all reported packages in the selected week, including ones that cannot
    # enter the approved comparison because a counterpart or calibrated unit is missing.
    week_snapshot=dict(snapshot,history=[r for r in snapshot.get("history",[])
                        if isinstance(r,dict) and isinstance(r.get("date"),str) and selected<=r["date"]<=(start+timedelta(days=6)).isoformat()])
    inventory=latest_city_prices(week_snapshot)
    paired={r["code"] for r in rows}
    unpaired={}
    for city,items in inventory.items():
        for item in items:
            if item["code"] in paired:
                continue
            cell=unpaired.setdefault(item["code"],dict(code=item["code"],name=item["name"],unit=item["unit"],
                    group=item["group"],uncalibrated=item["uncalibrated"],bo=[],freetown=[]))
            cell[city].append(item)
    options=[dict(value=w,label=f"{w} to {(date.fromisoformat(w)+timedelta(days=6)).isoformat()}") for w in weeks]
    return dict(start=selected,end=(start+timedelta(days=6)).isoformat(),options=options,rows=rows,unpaired=list(unpaired.values()),
                field=field_week() if field_ready and selected==field_key else None)

def field_matrix(fuel, provisional):
    """Display each field quotation once. Ambiguous packages are not price gaps."""
    b={r["code"]:r for r in bo_bulletin(BO_DAY)}
    f={r["code"]:r for r in freetown_bulletin(FREETOWN_RECEIVED_DAY)["rows"]}
    comparisons={r["code"]:r for r in fuel+provisional}
    rows=[]
    def add(group,name,bc=None,fc=None,note="",unit="",kind=""):
        br=b.get(bc); fr=f.get(fc); comp=comparisons.get(bc)
        bp=br["quoted"] if br else None
        fp=fr["quoted"] if fr else None
        if kind=="fuel":
            fp=comp["range"] if comp else None
        rows.append(dict(group=group,name=name,code=bc or fc,bo=bp,ft=fp,
                         bo_unit=br["unit"] if br else "",ft_unit=(fr["unit"] if fr else "litre" if kind=="fuel" and comp else ""),
                         note=note,unit=unit,kind=kind,comparison=comp,
                         missing_price=bool(fr and fr["missing"])))
    add("Cooking oil","Vegetable oil","vegetable-oil-batta",note="Bo only · batta capacity unconfirmed")
    add("Cooking oil","Vegetable oil","vegetable-oil-2gal",note="Bo only · local gallon")
    add("Cooking oil","Vegetable oil","vegetable-oil-1gal",note="Bo only · local gallon")
    add("Cooking oil","Oil (type not supplied)",fc="ft-oil-20l",note="Freetown only · confirm oil type")
    add("Cooking oil","Palm oil",fc="ft-palm-oil-20l",note="Freetown only")
    add("Salt & pantry","Salt","salt-25kg","ft-salt-sachet",note="Different package sizes")
    add("Salt & pantry","Tin tomato",fc="ft-tin-tomato",note="Freetown only")
    add("Salt & pantry","Sugar (50 kg)",fc="ft-sugar-50kg",note="Freetown only")
    add("Salt & pantry","Sugar (25 kg)",fc="ft-sugar-25kg",note="Awaiting prices in both cities")
    add("Onions & peppers","Onions (bag)","onion-full-bag","ft-onion-bag",note="Confirm both bag weights")
    add("Onions & peppers","Onions (25 kg)","onion-25kg",note="Bo only")
    add("Onions & peppers","Dry pepper (cup)","pepper-dry-cup",note="Bo only")
    add("Onions & peppers","Raw pepper / unspecified pepper","pepper-raw-cup","ft-pepper-cup",note="Confirm pepper type and cup size")
    add("Onions & peppers","Dry pepper (full bag)","pepper-dry-full-bag",note="Bo only")
    add("Rice & grains","Rice (50 kg)","rice-imported-50kg","ft-rice-50kg",note="Bo imported · confirm Freetown rice type",kind="rice")
    add("Rice & grains","Rice (25 kg)","rice-imported-25kg","ft-rice-25kg",note="Bo imported · confirm Freetown rice type",kind="rice")
    add("Rice & grains","Native ruff rice / unspecified rice","rice-local-ruff-cup","ft-rice-cup",note="Confirm rice type and cup size")
    add("Rice & grains","Maize","maize-cup",note="Bo only")
    add("Petroleum","Petrol","petrol-l",kind="fuel",note="Bo: BP · Freetown: five stations")
    add("Petroleum","Diesel","diesel-l",kind="fuel",note="Bo: BP · Freetown: five stations")
    add("Petroleum","Kerosene","kerosene-l",note="Bo only")
    add("Construction","Imported cement",fc="ft-cement-imported",note="Freetown only · confirm package")
    add("Construction","Local cement",fc="ft-cement-local",note="Freetown only · confirm package")
    return rows
