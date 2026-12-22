"""Phase 3 public price intelligence and authenticated field/review portal."""
from datetime import date,timedelta
from functools import wraps
from pathlib import Path
import hashlib,hmac,json,os,secrets,csv,io
import psycopg
from psycopg.rows import dict_row
from flask import (Blueprint, current_app, request, session, g, render_template, redirect,
                   url_for, abort, flash, jsonify, make_response, Response)
from werkzeug.security import check_password_hash,generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from . import store,portal_accounts,pilot,field
from .model import report,code
from .catalog import DISTRICTS, MARKETS
from .comparison import comparison, sponsor_link, EXCLUDED_PRODUCTS, CITIES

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
    return {"csrf_token":csrf, "portal_user":getattr(g,"portal_user",None),"pilot_mode":pilot.enabled(), "field_staff":field.staff(getattr(g,"portal_user",{}).get("username"))}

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
    data = comparison(snapshot, request.args.get("category", "Food"),
                      request.args.get("date"), request.args.get("product"))
    response = make_response(render_template("comparison.html", data=data, unavailable=error,
                      sponsor=sponsor_link(os.environ.get("PRICEWATCH_SPONSOR_URL", "")),
                      fuel=comparison(snapshot,"Fuel")), 503 if error else 200)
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
        data = comparison(get_snapshot(), request.args.get("category", "Food"), request.args.get("date"))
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
    def visible(r):
        market=r.get("market_code","")
        return (r.get("product_code") not in EXCLUDED_PRODUCTS and
                (market in ("bo","freetown","national") or field.site_city(market) in dict(CITIES)))
    return dict(snapshot, **{k:[r for r in snapshot.get(k,[]) if visible(r)] for k in ("current","historical","history")})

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
                result=store.ingest(conn,[form],g.portal_user["username"],date.today())
                portal_accounts.audit(conn,g.portal_user["username"],"submit", "duplicate" if result["duplicates_skipped"] else "pending")
                flash("Observation queued for independent review." if result["inserted_pending"] else "This exact observation already exists.","success")
                return redirect(url_for("watch.portal"))
        return render_template("submit.html",**options,form=form,today=date.today().isoformat())
    except (ValueError,psycopg.IntegrityError):
        return render_template("submit.html",**options,form=form,today=date.today().isoformat(),error="Observation not saved. Check the source verification, market assignment, evidence, date, product, amount, correction reference and confirmation."),400
    except psycopg.Error:abort(503)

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
            options["markets"]=[m for m in options["markets"] if field.site_city(m["code"]) in dict(CITIES) and pilot.assigned(conn,g.portal_user["username"],m["code"])]
            options["sources"]=[s for s in options["sources"] if pilot.eligible_source(conn,s["code"])]
            if request.method=="POST":
                form={k:request.form.get(k,"") for k in ("date","market_code","source_code","source_url")}
                if request.form.get("confirm")!="yes":
                    raise ValueError("Confirm the survey")
                if form["market_code"] not in {m["code"] for m in options["markets"]}:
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
                           sunday=field.latest_sunday(today).isoformat(),error=error),400 if error else 200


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





