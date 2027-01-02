"""Phase 3 public price intelligence and authenticated field/review portal."""
from datetime import date,timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit
import hashlib,hmac,json,os,secrets,csv,io
import psycopg
from psycopg.rows import dict_row
from flask import (Blueprint, current_app, request, session, g, render_template, redirect,
                   url_for, abort, flash, jsonify, make_response, Response)
from werkzeug.security import check_password_hash,generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from . import store,portal_accounts,pilot,field,whatsapp,whatsapp_intake,field_evidence
from .model import report,code
from . import market_sites, bulk_market
from .catalog import DISTRICTS, MARKETS
from .comparison import comparison, sponsor_link, EXCLUDED_PRODUCTS, CITIES, matched_history
from .catalog import FIELD_BASKET, UNCALIBRATED_PACKAGES
from .city_reports import bo_bulletin, freetown_bulletin, latest_city_prices, BO_DAY
from .weekly import weekly_dashboard

bp=Blueprint("watch",__name__,url_prefix="/price-watch",template_folder="web_templates",
             static_folder="web_static",static_url_path="/assets")
SNAPSHOT=Path(__file__).resolve().parents[1]/"docs"/"price-watch"/"prices.json"
# Equal-cost hash verification for unknown accounts. Random salt, no usable password.
DUMMY_HASH=generate_password_hash(secrets.token_urlsafe(32),method="scrypt")

def configure(app):
    key=os.environ.get("PRICEWATCH_SESSION_SECRET","")
    app.secret_key=key if len(key)>=32 else None
    app.config.update(SESSION_COOKIE_NAME="pricewatch_session",SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SECURE=True,SESSION_COOKIE_SAMESITE="Strict",
                      SESSION_COOKIE_PATH="/price-watch",SESSION_REFRESH_EACH_REQUEST=False,
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
    # Trust one HTTPS-terminating ingress only when explicitly configured and backend isolated.
    if os.environ.get("PRICEWATCH_TRUST_PROXY_PROTO")=="true":
        app.wsgi_app=ProxyFix(app.wsgi_app,x_proto=1)
    app.register_blueprint(bp)

@bp.after_request
def security(response):
    response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["X-Content-Type-Options"]="nosniff"
    if request.path.startswith("/price-watch/api/"):
        response.headers["Cache-Control"]="no-store"
    if request.path.startswith("/price-watch/portal"):
        response.headers["Cache-Control"]="no-store"
        if request.is_secure:response.headers["Strict-Transport-Security"]="max-age=31536000"
    return response

def portal_ready():
    if not current_app.secret_key or not os.environ.get("PRICEWATCH_DATABASE_URL"):
        abort(503)
    if not request.is_secure:abort(403)

def csrf():
    token=session.get("csrf")
    if not token:
        token=secrets.token_urlsafe(32);session["csrf"]=token
    return token

@bp.context_processor
def context():
    return {"csrf_token":csrf, "portal_user":getattr(g,"portal_user",None),"pilot_mode":pilot.enabled(), "whatsapp_enabled":whatsapp.enabled(), "field_evidence_enabled":bool(os.environ.get("PRICEWATCH_FIELD_EVIDENCE_ORIGIN") and os.environ.get("PRICEWATCH_FIELD_EVIDENCE_SOURCE_CODE")), "field_staff":field.staff(getattr(g,"portal_user",{}).get("username"))}

def require_csrf():
    expected=session.get("csrf",""); supplied=request.form.get("csrf_token","")
    if not expected or not supplied or not hmac.compare_digest(expected.encode(),supplied.encode()):
        abort(400)

def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def inner(*args,**kwargs):
            portal_ready()
            user=session.get("username")
            if not user:return redirect(url_for("watch.login"))
            try:
                with store.connect() as conn:
                    account=conn.execute("SELECT username,role,enabled,session_version FROM pricewatch.portal_users WHERE username=%s",(user,)).fetchone()
            except psycopg.Error:abort(503)
            if not account or not account["enabled"] or account["session_version"]!=session.get("version"):
                session.clear();return redirect(url_for("watch.login"))
            if account["role"] not in roles:abort(403)
            g.portal_user=account
            if request.method=="POST": require_csrf()
            return fn(*args,**kwargs)
        return inner
    return decorator

def rate_bucket(conn,bucket):
    # Fixed window, atomic across workers; stores only keyed hashes.
    row=conn.execute("""INSERT INTO pricewatch.portal_login_attempts(bucket,attempt_count,window_start)
        VALUES (%s,1,now()) ON CONFLICT(bucket) DO UPDATE
        SET attempt_count=CASE WHEN pricewatch.portal_login_attempts.window_start<now()-interval '15 minutes'
                     THEN 1 ELSE LEAST(pricewatch.portal_login_attempts.attempt_count+1,100000) END,
            window_start=CASE WHEN pricewatch.portal_login_attempts.window_start<now()-interval '15 minutes'
                     THEN now() ELSE pricewatch.portal_login_attempts.window_start END RETURNING attempt_count""",(bucket,)).fetchone()
    return row["attempt_count"]

def bucket_key(text):
    key=str(current_app.secret_key).encode()
    return hmac.new(key,text.encode(),hashlib.sha256).hexdigest()

@bp.route("/portal/login",methods=["GET","POST"])
def login():
    portal_ready()
    if request.method=="GET":return render_template("login.html")
    require_csrf()
    raw_user=request.form.get("username","")[:128]
    try:user=field.login_id(raw_user)
    except ValueError:user=""
    pw=request.form.get("password","")
    try:
        with store.connect() as conn:
            conn.execute("DELETE FROM pricewatch.portal_login_attempts WHERE window_start<now()-interval '1 day'")
            ip_count=rate_bucket(conn,bucket_key("client:"+str(request.remote_addr)))
            user_count=rate_bucket(conn,bucket_key("user:"+user))
            if ip_count>30 or user_count>8:
                return render_template("login.html",error="Too many attempts. Wait 15 minutes and retry."),429
            account=conn.execute("SELECT username,password_hash,role,enabled,session_version FROM pricewatch.portal_users WHERE username=%s",(user,)).fetchone()
            candidate=account["password_hash"] if account else DUMMY_HASH
            valid=len(pw)<=128 and check_password_hash(candidate,pw)
            if not account or not account["enabled"] or not valid:
                return render_template("login.html",error="Invalid telephone number, username or password."),401
            portal_accounts.audit(conn,user,"login")
    except psycopg.Error:abort(503)
    session.clear()
    session.permanent=True
    session["username"]=account["username"];session["version"]=account["session_version"]
    csrf()
    return redirect(url_for("watch.sunday_capture" if field.staff(account["username"]) else "watch.portal"))

@bp.post("/portal/logout")
@role_required("reporter","reviewer","admin")
def logout():
    try:
        with store.connect() as conn:
            conn.execute("UPDATE pricewatch.portal_users SET session_version=session_version+1 WHERE username=%s",(g.portal_user["username"],))
            portal_accounts.audit(conn,g.portal_user["username"],"logout")
    except psycopg.Error:abort(503)
    session.clear()
    return redirect(url_for("watch.login"))

def get_snapshot():
    if os.environ.get("PRICEWATCH_PUBLIC_LIVE")=="true":
        dsn=os.environ.get("PRICEWATCH_PUBLIC_DATABASE_URL")
        if not dsn:raise ValueError("public DB not configured")
        with psycopg.connect(dsn,row_factory=dict_row,connect_timeout=5,options="-c statement_timeout=10000 -c default_transaction_read_only=on") as conn:
            rows=conn.execute("SELECT * FROM pricewatch.public_quotes WHERE observed_on<=%s",(date.today(),)).fetchall()
            return report(rows,date.today())
    return json.loads(SNAPSHOT.read_text())

@bp.get("/")
def home():
    error = False
    try:
        snapshot = get_snapshot()
    except (OSError, ValueError, psycopg.Error):
        snapshot = {"history": []}
        error = True
    data = comparison(snapshot, request.args.get("category", "All"),
                      request.args.get("date"), request.args.get("product"))
    response = make_response(render_template("comparison.html", data=data, unavailable=error,
                      sponsor=sponsor_link(os.environ.get("PRICEWATCH_SPONSOR_URL", "")),
                      city_reports=latest_city_prices(snapshot), bo_report=bo_bulletin(field.today_sl()), bo_day=BO_DAY.isoformat(),
                      ft_report=freetown_bulletin(field.today_sl()),
                      weekly=weekly_dashboard(snapshot,field.today_sl(),request.args.get("week")),
                      fuel=comparison(snapshot,"Fuel",request.args.get("date"))), 503 if error else 200)
    response.headers["Cache-Control"] = "no-store"
    return response

@bp.get("/history/")
def history():
    return render_template("public.html",districts=[d for d in DISTRICTS if d[0] in ("bo","western-urban")])

def csv_text(value):
    value=str(value)
    return "\x27"+value if value.startswith(("=","+","-","@","\t","\r")) else value

@bp.get("/api/comparison.csv")
def comparison_csv():
    try:
        data = comparison(get_snapshot(), request.args.get("category", "All"), request.args.get("date"))
    except (OSError, ValueError, psycopg.Error):
        return jsonify(error="Verified prices temporarily unavailable"),503
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["observation_date","product","unit","city","price_nle","status","sources","basis","named_site_codes","named_market_names","bo_minus_freetown_nle","bo_vs_freetown_pct"])
    for row in data["rows"]:
        for city, name in data["cities"]:
            q = row["cells"][city]
            writer.writerow([data["selected"] or "",row["name"],row["unit"],name,
                             str(q["value"]) if q else "", "verified" if q else "missing",
                             " | ".join(s["source_url"] for s in q["sources"]) if q else "",
                             csv_text(q["basis"]) if q else "", " | ".join(site["site_code"] for site in q["sites"]) if q else "",
                             csv_text(" | ".join(site["location"] for site in q["sites"])) if q else "",
                             row["bo_ft_nle"] if row["bo_ft_nle"]!="—" else "",
                             row["bo_ft"] if row["bo_ft"]!="—" else ""])
    return Response(buf.getvalue(),mimetype="text/csv",
                    headers={"Content-Disposition":"attachment; filename=salone-market-comparison.csv"})

def public_history(snapshot):
    return matched_history(snapshot)

@bp.get("/api/prices")
def prices():
    try:return jsonify(public_history(get_snapshot()))
    except (OSError,ValueError,psycopg.Error):return jsonify(error="Verified prices temporarily unavailable"),503

@bp.get("/api/prices.csv")
def download():
    try:data=public_history(get_snapshot())
    except (OSError,ValueError,psycopg.Error):return jsonify(error="Verified prices temporarily unavailable"),503
    buf=io.StringIO();writer=csv.writer(buf)
    writer.writerow(["date","district","market","commodity","unit","price_type","price_sle","source_count","sources"])
    def safe(value):
        value=str(value)
        return "'"+value if value.startswith(("=","+","-","@","\t","\r")) else value
    for r in data["history"]:
        writer.writerow([safe(r[k]) for k in ("date","district","market","commodity","unit","price_type","price_nle","source_count")]+[safe(" | ".join(s["source_url"] for s in r["sources"]))])
    return Response(buf.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=salone-price-history.csv"})

def pagination():
    try:offset=max(0,min(int(request.args.get("offset","0")),100000))
    except ValueError:offset=0
    return offset

@bp.get("/portal")
@role_required("reporter","reviewer","admin")
def portal():
    user=g.portal_user; offset=pagination()
    try:
        with store.connect() as conn:
            mine=conn.execute("""SELECT id,observed_on,product_code,market_code,price_sle,price_type,status
                FROM pricewatch.observations WHERE submitted_by=%s ORDER BY id DESC LIMIT 51 OFFSET %s""",(user["username"],offset)).fetchall()
            counts=conn.execute("""SELECT status,count(*) AS n FROM pricewatch.observations
               WHERE submitted_by=%s GROUP BY status""",(user["username"],)).fetchall()
            if user["role"] in ("reviewer","admin"):
                total=conn.execute("SELECT status,count(*) AS n FROM pricewatch.observations GROUP BY status").fetchall()
            else:total=[]
        return render_template("portal.html",mine=mine[:50],counts=counts,total=total,offset=offset,more=len(mine)>50)
    except psycopg.Error:abort(503)

def catalog(conn):
    options={"products":conn.execute("SELECT code,name,unit,category FROM pricewatch.products ORDER BY category,name,unit").fetchall(),
            "markets":conn.execute("SELECT code,name FROM pricewatch.markets ORDER BY name").fetchall(),
            "sources":conn.execute("SELECT code,name,host FROM pricewatch.sources WHERE enabled ORDER BY name").fetchall()}
    if pilot.enabled():
        options["markets"]=[m for m in options["markets"] if pilot.assigned(conn,g.portal_user["username"],m["code"])]
        options["sources"]=[s for s in options["sources"] if pilot.eligible_source(conn,s["code"])]
    return options

@bp.route("/portal/submit",methods=["GET","POST"])
@role_required("reporter","admin")
def submit():
    if field.staff(g.portal_user["username"]):
        if request.method=="POST": abort(403)
        return redirect(url_for("watch.sunday_capture"))
    form={}; options={"products":[],"markets":[],"sources":[]}
    try:
        with store.connect() as conn:
            options=catalog(conn)
            options["products"]=[p for p in options["products"] if p["code"] not in EXCLUDED_PRODUCTS]
            if request.method=="POST":
                form={k:request.form.get(k,"") for k in ("date","product_code","market_code","price","currency","price_type","source_code","source_url","supersedes_id")}
                chosen=next((p for p in options["products"] if p["code"]==form["product_code"]),None)
                form["unit"]=chosen["unit"] if chosen else ""
                if request.form.get("confirm")!="yes":raise ValueError("confirmation required")
                result=store.ingest(conn,[form],g.portal_user["username"],field.today_sl(),
                                    manual_admin=g.portal_user["role"]=="admin")
                portal_accounts.audit(conn,g.portal_user["username"],"submit", "duplicate" if result["duplicates_skipped"] else "pending")
                flash("Observation queued for independent review." if result["inserted_pending"] else "This exact observation already exists.","success")
                return redirect(url_for("watch.portal"))
        return render_template("submit.html",**options,form=form,today=date.today().isoformat())
    except (ValueError,psycopg.IntegrityError):
        return render_template("submit.html",**options,form=form,today=date.today().isoformat(),error="Observation not saved. Check the source verification, market assignment, evidence, date, product, amount, correction reference and confirmation."),400
    except psycopg.Error:abort(503)

def basket_sites(markets):
    # field_admin.register_site appends the explicit site kind to its name.
    def kind(m, kinds):
        city=field.site_city(m["code"])
        return any(m["name"].endswith(f"({value}, {city.title()})") for value in kinds) if city else False
    return [m for m in markets if kind(m,("market","shop"))], [m for m in markets if kind(m,("station",))]


@bp.route("/portal/field-report", methods=["GET","POST"])
@role_required("admin")
def direct_field_report():
    error=None; raw=""; observed=field.today_sl().isoformat(); basket_values={}; food_market=""; fuel_market=""
    configured=True
    try:
        origin, source=field_evidence.settings()
    except (ValueError,csv.Error):
        configured=False
        origin,source="",""
    try:
        with store.connect() as conn:
            options=catalog(conn)
            markets=[m for m in options["markets"] if field.site_city(m["code"]) in field.CITY_DISTRICTS
                     and pilot.assigned(conn,g.portal_user["username"],m["code"])]
            products=[p for p in options["products"] if p["code"] not in EXCLUDED_PRODUCTS and p["code"] in field_evidence.CATALOG]
            ready=configured and pilot.eligible_source(conn,source)
            if request.method=="POST":
                raw=request.form.get("report","");observed=request.form.get("date","")
                if request.form.get("mode")=="spreadsheet":
                    if request.form.get("confirm")!="yes" or not ready:
                        raise ValueError("Confirm actual observations and source")
                    upload=request.files.get("spreadsheet")
                    if not upload: raise ValueError("Select a CSV file")
                    value=upload.stream.read(160001).decode("utf-8-sig")
                    inserted,duplicates=bulk_market.queue(conn,value,markets,field.today_sl(),g.portal_user["username"],origin,source)
                    flash(f"{inserted} field quotes queued for independent review; {duplicates} duplicates skipped.","success")
                    return redirect(url_for("watch.portal"))
                if request.form.get("mode")=="basket":
                    basket_values={code:request.form.get("quote_"+code,"") for _, codes in FIELD_BASKET for code in codes}
                    food_market=request.form.get("food_market",""); fuel_market=request.form.get("fuel_market","")
                    food_sites,fuel_sites=basket_sites(markets)
                    raw=field_evidence.basket_csv(request.form,{p["code"] for p in products},
                        {m["code"] for m in food_sites},{m["code"] for m in fuel_sites})
                if request.form.get("mode")=="single":
                    if request.form.get("city") and field.site_city(request.form.get("market_code","")) != request.form.get("city"):
                        raise ValueError("City does not match selected site")
                    buf=io.StringIO()
                    writer=csv.writer(buf)
                    writer.writerow(field_evidence.HEADER)
                    writer.writerow([request.form.get("market_code",""),request.form.get("product_code",""),request.form.get("quotes_nle","")])
                    raw=buf.getvalue()
                if request.form.get("confirm")!="yes" or not ready:
                    raise ValueError("Confirm the actual observations and approved source")
                inserted,duplicates=field_evidence.queue(conn,raw,date.fromisoformat(observed),field.today_sl(),
                    g.portal_user["username"],origin,source)
                flash(f"{inserted} field quotes queued for independent review; {duplicates} duplicates skipped.","success")
                return redirect(url_for("watch.portal"))
    except (ValueError,csv.Error):
        if request.method=="GET":
            abort(503)
        error="Report not saved. Check date, named site assignment, approved source, precise package, NLe amounts and confirmation."
        markets=[];products=[];ready=False
        # Preserve the form for correction without logging or storing the draft.
        try:
            with store.connect() as conn:
                options=catalog(conn)
                markets=[m for m in options["markets"] if field.site_city(m["code"]) in field.CITY_DISTRICTS
                         and pilot.assigned(conn,g.portal_user["username"],m["code"])]
                products=[p for p in options["products"] if p["code"] not in EXCLUDED_PRODUCTS and p["code"] in field_evidence.CATALOG]
                ready=pilot.eligible_source(conn,source)
        except (ValueError,UnboundLocalError,psycopg.Error):
            pass
    except psycopg.Error:
        abort(503)
    available={p["code"]:p for p in products}
    basket=[(label, [dict(code=code,name=field_evidence.CATALOG[code][1],
             unit=field_evidence.CATALOG[code][3], installed=code in available,
             uncalibrated=code in UNCALIBRATED_PACKAGES) for code in codes]) for label,codes in FIELD_BASKET]
    food_sites,fuel_sites=basket_sites(markets)
    return render_template("field_report.html",markets=markets,products=products,ready=ready,basket=basket,
        food_sites=food_sites,fuel_sites=fuel_sites,
        basket_values=basket_values,food_market=food_market,fuel_market=fuel_market,
        cities=field.CITY_DISTRICTS, selected_city=request.form.get("city",""), observed=observed,today=field.today_sl().isoformat(),raw=raw,error=error,configured=configured),400 if error else 200


@bp.route("/portal/markets",methods=["GET","POST"])
@role_required("admin")
def city_market_directory():
    try:
        with store.connect() as conn:
            installed=market_sites.ready(conn)
            if request.method=="POST":
                if not installed: raise ValueError("Directory migration required")
                actor=g.portal_user["username"]
                if request.form.get("action")=="register":
                    market_sites.register(conn,actor,request.form.get("city",""),request.form.get("name",""),request.form.get("kind","market"))
                    flash("Site registered. A different administrator must assign it before prices can be entered.","success")
                elif request.form.get("action")=="assign" and request.form.get("confirm")=="yes":
                    if field.site_city(request.form.get("site","")) != request.form.get("city"):
                        raise ValueError("City does not match site")
                    market_sites.assign(conn,actor,request.form.get("username",""),request.form.get("site",""))
                    flash("Site assignment saved.","success")
                else: raise ValueError("Confirm assignment")
                return redirect(url_for("watch.city_market_directory"))
            sites=[m for m in conn.execute("SELECT code,name FROM pricewatch.markets ORDER BY name").fetchall() if field.site_city(m["code"])]
            people=conn.execute("SELECT username FROM pricewatch.portal_users WHERE enabled AND role IN ('admin','reporter') AND username<>%s ORDER BY username",(g.portal_user["username"],)).fetchall()
        return render_template("city_markets.html",cities=field.CITY_DISTRICTS,sites=sites,people=people,installed=installed)
    except (ValueError,psycopg.errors.InvalidParameterValue,psycopg.IntegrityError):
        flash("Market or assignment not saved. Check the city, name, account and independent assignment confirmation.","error")
        return redirect(url_for("watch.city_market_directory"))
    except psycopg.Error: abort(503)


@bp.get("/portal/field-evidence/<key>")
@role_required("reviewer","admin")
def private_field_evidence(key):
    if not field_evidence.KEY.fullmatch(key):abort(404)
    try:
        with store.connect() as conn:
            row=conn.execute("""SELECT e.quotes_nle,o.observed_on,o.price_sle,o.status,
                       p.name AS product,p.unit,m.name AS market,s.name AS source
                FROM pricewatch.field_evidence e JOIN pricewatch.observations o ON o.id=e.observation_id
                JOIN pricewatch.products p ON p.code=o.product_code
                JOIN pricewatch.markets m ON m.code=o.market_code
                JOIN pricewatch.sources s ON s.code=o.source_code WHERE e.key=%s""",(key,)).fetchone()
    except psycopg.Error:abort(503)
    if not row:abort(404)
    return render_template("field_evidence.html",row=row,private=True)


@bp.get("/evidence/<key>")
def public_field_evidence(key):
    if not field_evidence.KEY.fullmatch(key) or os.environ.get("PRICEWATCH_PUBLIC_LIVE")!="true":abort(404)
    dsn=os.environ.get("PRICEWATCH_PUBLIC_DATABASE_URL")
    if not dsn:abort(503)
    try:
        with psycopg.connect(dsn,row_factory=dict_row,connect_timeout=5,
                options="-c statement_timeout=10000 -c default_transaction_read_only=on") as conn:
            row=conn.execute("SELECT * FROM pricewatch.public_field_evidence WHERE key=%s",(key,)).fetchone()
    except psycopg.Error:abort(503)
    if not row:abort(404)
    response=make_response(render_template("field_evidence.html",row=row,private=False))
    response.headers["Cache-Control"]="no-store"
    return response


@bp.route("/portal/sunday", methods=["GET","POST"])
@role_required("reporter","admin")
def sunday_capture():
    today=field.today_sl()
    form={}
    options={"products":[],"markets":[],"sources":[]}
    error=None
    try:
        with store.connect() as conn:
            options=catalog(conn)
            options["products"]=[p for p in options["products"] if p["code"] not in EXCLUDED_PRODUCTS]
            options["markets"]=[m for m in options["markets"] if field.site_city(m["code"]) in field.CITY_DISTRICTS and pilot.assigned(conn,g.portal_user["username"],m["code"])]
            options["sources"]=[s for s in options["sources"] if pilot.eligible_source(conn,s["code"])]
            if request.method=="POST":
                form={k:request.form.get(k,"") for k in ("date","market_code","source_code","source_url")}
                if request.form.get("confirm")!="yes":
                    raise ValueError("Confirm the survey")
                if (request.form.get("city") and field.site_city(form["market_code"]) != request.form.get("city")) or form["market_code"] not in {m["code"] for m in options["markets"]}:
                    raise ValueError("Select an assigned survey site")
                observed=date.fromisoformat(form["date"])
                field.validate_field_quote(g.portal_user["username"],form["market_code"],observed,"retail")
                rows=[]
                for item in options["products"]:
                    key="price_"+item["code"]
                    amount=request.form.get(key,"").strip()
                    form[key]=amount
                    if amount:
                        rows.append(dict(form, date=observed.isoformat(), product_code=item["code"],unit=item["unit"], price=amount,currency="SLE",price_type="retail",supersedes_id=""))
                if not rows:
                    raise ValueError("Enter at least one observed price")
                result=store.ingest(conn,rows,g.portal_user["username"],today)
                portal_accounts.audit(conn,g.portal_user["username"],"weekly-survey","submitted")
                flash(f'{result["inserted_pending"]} quotes queued for review; {result["duplicates_skipped"]} duplicates skipped.',"success")
                return redirect(url_for("watch.portal"))
    except (ValueError,psycopg.IntegrityError):
        error="Survey not saved. Select an assigned site, an actual Sunday date, approved evidence, and positive NLe prices. Leave unknown prices blank."
    except psycopg.Error:
        abort(503)
    return render_template("sunday.html",**options,form=form,today=today.isoformat(),
                           cities=field.CITY_DISTRICTS, selected_city=request.form.get("city",""), sunday=field.latest_sunday(today).isoformat(),error=error),400 if error else 200


@bp.route("/whatsapp/webhook",methods=["GET","POST"])
def whatsapp_webhook():
    # Meta webhook is separate from the browser session/CSRF flow.
    if not whatsapp.webhook_enabled():abort(404)
    if not whatsapp.config_valid() or not request.is_secure:abort(503)
    if request.method=="GET":
        challenge=request.args.get("hub.challenge","")
        token=request.args.get("hub.verify_token","")
        if (request.args.get("hub.mode")!="subscribe" or not challenge.isascii()
                or not challenge.isdecimal() or len(challenge)>128
                or not hmac.compare_digest(token.encode(),os.environ["PRICEWATCH_WHATSAPP_VERIFY_TOKEN"].encode())):
            abort(403)
        return Response(challenge,mimetype="text/plain",headers={"Cache-Control":"no-store"})
    if request.content_length is None or request.content_length>65536:abort(413)
    raw=request.get_data(cache=False)
    if not whatsapp.signature_valid(raw,request.headers.get("X-Hub-Signature-256",""),os.environ["PRICEWATCH_WHATSAPP_APP_SECRET"]):
        abort(403)
    try:payload=json.loads(raw)
    except (ValueError,UnicodeError):abort(400)
    try:
        with store.connect() as conn:
            for alias,report,mid in whatsapp.incoming(payload,os.environ["PRICEWATCH_WHATSAPP_PHONE_ID"],field.today_sl()):
                try:
                    with conn.transaction():whatsapp_intake.queue(conn,alias,report,message_key=mid)
                except ValueError:
                    # Unknown sender, invalid assignment or unrelated message: no stored personal data.
                    continue
    except psycopg.Error:abort(503)
    return Response("OK",mimetype="text/plain",headers={"Cache-Control":"no-store"})

@bp.route("/portal/whatsapp",methods=["GET","POST"])
@role_required("admin")
def whatsapp_inbox():
    if not whatsapp.enabled():abort(404)
    error=None
    try:
        with store.connect() as conn:
            sites=[r for r in conn.execute("SELECT code,name FROM pricewatch.markets ORDER BY name").fetchall()
                   if field.site_city(r["code"]) in whatsapp.CITIES]
            if request.method=="POST":
                try:
                    report=whatsapp.parse_report(request.form.get("report",""),field.today_sl())
                    alias=field.phone_alias(request.form.get("phone",""))
                    with conn.transaction():
                        added=whatsapp_intake.queue(conn,alias,report,actor=g.portal_user["username"])
                    flash("Report saved in private intake. Verify evidence before submission." if added else "Duplicate report already in intake.","success")
                    return redirect(url_for("watch.whatsapp_inbox"))
                except ValueError:
                    error="Report not saved. Check the exact template, registered collector number, site assignment, Sunday date and NLe values."
            reports=whatsapp_intake.list_reports(conn)
            templates=[dict(code=s["code"],name=s["name"],text=whatsapp.template(s["code"])) for s in sites]
        return render_template("whatsapp_inbox.html",reports=reports,templates=templates,error=error,webhook=whatsapp.webhook_enabled()),400 if error else 200
    except psycopg.Error:abort(503)

@bp.route("/portal/whatsapp/<identity>",methods=["GET","POST"])
@role_required("admin")
def whatsapp_report(identity):
    if not whatsapp.enabled():abort(404)
    if len(identity)!=64 or any(c not in "0123456789abcdef" for c in identity):abort(404)
    error=None
    try:
        with store.connect() as conn:
            item=whatsapp_intake.get_report(conn,identity)
            if not item:abort(404)
            source_code=os.environ.get("PRICEWATCH_WHATSAPP_SOURCE_CODE","")
            source=conn.execute("SELECT code,name,host FROM pricewatch.sources WHERE code=%s AND enabled",(source_code,)).fetchone()
            if source and not pilot.eligible_source(conn,source_code):source=None
            if request.method=="POST":
                try:
                    action=request.form.get("action")
                    if action=="discard":
                        if request.form.get("confirm")!="yes":raise ValueError("Confirmation required")
                        whatsapp_intake.discard(conn,identity,g.portal_user["username"])
                        flash("Report discarded.","success")
                    elif action=="submit":
                        if request.form.get("confirm")!="yes" or not source:raise ValueError("Evidence confirmation required")
                        result=whatsapp_intake.accept(conn,identity,g.portal_user["username"],source_code,request.form.get("source_url",""),field.today_sl())
                        flash(f'{result["inserted_pending"]} observations sent for independent review; {result["duplicates_skipped"]} duplicates skipped.',"success")
                    else:raise ValueError("Invalid action")
                    return redirect(url_for("watch.whatsapp_inbox"))
                except (ValueError,psycopg.IntegrityError):
                    error="Action not saved. Check collector assignment, source approval, evidence URL and confirmation."
            entries=[]
            from decimal import Decimal
            for code,value in item["items"].items():
                name,unit,_=whatsapp.ITEMS[code]
                prior=conn.execute("""SELECT observed_on, percentile_cont(0.5) WITHIN GROUP (ORDER BY price_sle) AS price
                    FROM pricewatch.observations WHERE status='approved' AND price_type='retail'
                    AND market_code=%s AND product_code=%s AND observed_on<%s
                    GROUP BY observed_on ORDER BY observed_on DESC LIMIT 1""",
                    (item["market_code"],code,item["observed_on"])).fetchone()
                change=((Decimal(value)/Decimal(str(prior["price"]))-1)*100) if prior else None
                entries.append(dict(name=name,unit=unit,value=value,prior=prior,
                    change=f"{change:+.1f}%" if change is not None else None,flag=change is not None and abs(change)>=25))
        return render_template("whatsapp_report.html",item=item,entries=entries,source=source,error=error),400 if error else 200
    except psycopg.Error:abort(503)


@bp.get("/portal/review")
@role_required("reviewer","admin")
def review_queue():
    offset=pagination()
    try:
        with store.connect() as conn:
            rows=conn.execute("""SELECT o.id,o.observed_on,o.price_sle,o.original_price,o.original_currency,
                    o.price_type,o.evidence_url,o.submitted_by,o.supersedes_id,
                    p.name AS product,p.unit,m.name AS market,s.name AS source
                FROM pricewatch.observations o JOIN pricewatch.products p ON p.code=o.product_code
                JOIN pricewatch.markets m ON m.code=o.market_code JOIN pricewatch.sources s ON s.code=o.source_code
                WHERE o.status='pending' AND lower(o.submitted_by)<>%s ORDER BY o.id LIMIT 51 OFFSET %s""",
                (g.portal_user["username"],offset)).fetchall()
        for row in rows:
            path=urlsplit(row["evidence_url"]).path
            suffix=path.removeprefix("/price-watch/evidence/")
            row["field_evidence_key"]=suffix if path.startswith("/price-watch/evidence/") and field_evidence.KEY.fullmatch(suffix) else None
        return render_template("review.html",rows=rows[:50],offset=offset,more=len(rows)>50)
    except psycopg.Error:abort(503)

@bp.post("/portal/review/<int:observation_id>")
@role_required("reviewer","admin")
def review_decision(observation_id):
    decision=request.form.get("decision","")
    reason=request.form.get("reason","")
    if decision=="approved" and request.form.get("confirm")!="yes":
        flash("Approval requires evidence and public-sharing confirmation.","error");return redirect(url_for("watch.review_queue"))
    try:
        with store.connect() as conn:
            store.review(conn,observation_id,decision,g.portal_user["username"],reason)
            portal_accounts.audit(conn,g.portal_user["username"],"review-"+decision,str(observation_id))
        flash("Review recorded.","success")
    except (ValueError,psycopg.IntegrityError):
        flash("Review not recorded. Check the current status, correction reference, source conflict and reason.","error")
    except psycopg.Error:abort(503)
    return redirect(url_for("watch.review_queue"))

@bp.route("/portal/admin",methods=["GET","POST"])
@role_required("admin")
def administration():
    try:
        with store.connect() as conn:
            if request.method=="POST":
                store.add_source(conn,request.form.get("code",""),request.form.get("name",""),request.form.get("host",""))
                portal_accounts.audit(conn,g.portal_user["username"],"source-added",request.form.get("code",""))
                flash("Source registered.","success")
                return redirect(url_for("watch.administration"))
            sources=conn.execute("SELECT code,name,host,enabled FROM pricewatch.sources ORDER BY name").fetchall()
            accounts=conn.execute("SELECT username,role,enabled FROM pricewatch.portal_users ORDER BY username").fetchall()
            events=conn.execute("SELECT username,action,target,happened_at FROM pricewatch.portal_audit ORDER BY id DESC LIMIT 30").fetchall()
        return render_template("admin_portal.html",sources=sources,accounts=accounts,events=events)
    except (ValueError,psycopg.IntegrityError):
        flash("Source not registered. Verify code, name, hostname and uniqueness.","error")
        return redirect(url_for("watch.administration"))
    except psycopg.Error:abort(503)


@bp.post("/portal/admin/sources/<source_code>")
@role_required("admin")
def source_status(source_code):
    action=request.form.get("action","")
    try:
        source_code=code(source_code)
        if action not in ("enable","disable"):raise ValueError("invalid action")
        with store.connect() as conn:
            count=conn.execute("UPDATE pricewatch.sources SET enabled=%s WHERE code=%s",
                               (action=="enable",source_code)).rowcount
            if not count:raise ValueError("source not found")
            portal_accounts.audit(conn,g.portal_user["username"],"source-"+action,source_code)
        flash("Source status updated. Previously approved observations are retained.","success")
    except (ValueError,psycopg.IntegrityError):
        flash("Source status not changed.","error")
    except psycopg.Error:abort(503)
    return redirect(url_for("watch.administration"))


@bp.get("/portal/pilot")
@role_required("reviewer","admin")
def pilot_status():
    if not pilot.enabled():abort(404)
    try:
        with store.connect() as conn:
            summary=pilot.coverage(conn,date.today())
            sources=conn.execute("SELECT code,name,enabled,decision,reviewed_at FROM pricewatch.pilot_source_status ORDER BY name").fetchall()
        return render_template("pilot_status.html",summary=summary,sources=sources)
    except psycopg.Error:abort(503)







