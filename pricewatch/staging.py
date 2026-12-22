"""Isolated, fail-closed pilot staging entrypoint. Legacy endpoints are not mounted."""
import os
import time
import threading
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from flask import Flask,jsonify,request,redirect,url_for
from .web import configure
from . import whatsapp

STAGE_DATABASE="pricewatch_staging"
FORBIDDEN_FLAGS=("ENABLE_OUTBOUND_MESSAGING","ENABLE_PRICE_ALERTS","ENABLE_LEGACY_COLLECTION")

def stage_config():
    failures=[]
    if os.environ.get("PRICEWATCH_STAGING")!="true":failures.append("staging_flag")
    if os.environ.get("PRICEWATCH_PILOT_MODE")!="true":failures.append("pilot_flag")
    if len(os.environ.get("PRICEWATCH_SESSION_SECRET",""))<32:failures.append("session_secret")
    if any(os.environ.get(k,"false").lower()!="false" for k in FORBIDDEN_FLAGS):
        failures.append("legacy_services_disabled")
    for key in ("PRICEWATCH_DATABASE_URL","PRICEWATCH_PUBLIC_DATABASE_URL"):
        value=os.environ.get(key,"")
        if key=="PRICEWATCH_PUBLIC_DATABASE_URL" and os.environ.get("PRICEWATCH_PUBLIC_LIVE")!="true":
            continue
        try:
            if not value or conninfo_to_dict(value).get("dbname")!=STAGE_DATABASE:
                failures.append(key.lower()+"_staging_database")
        except (ValueError,psycopg.Error):
            failures.append(key.lower()+"_staging_database")
    if whatsapp.enabled() and len(os.environ.get("PRICEWATCH_STAFF_PHONE_KEY",""))<32:failures.append("whatsapp_staff_key")
    if os.environ.get("PRICEWATCH_WHATSAPP_WEBHOOK")=="true" and (not whatsapp.webhook_enabled() or not whatsapp.config_valid()):failures.append("whatsapp_webhook_config")
    if os.environ.get("PRICEWATCH_PUBLIC_LIVE")=="true":
        if os.environ.get("PRICEWATCH_DATABASE_URL")==os.environ.get("PRICEWATCH_PUBLIC_DATABASE_URL"):
            failures.append("distinct_public_db_identity")
    return failures

def identity(conn):
    return conn.execute("""SELECT current_user AS username,rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,
                   has_schema_privilege(current_user,'pricewatch','CREATE') AS schema_create
        FROM pg_roles WHERE rolname=current_user""").fetchone()

def restricted(row):
    return bool(row and not any(row[key] for key in ("rolsuper","rolcreaterole","rolcreatedb","rolbypassrls","schema_create")))

def readiness():
    failed=stage_config()
    if failed:return failed
    try:
        with psycopg.connect(os.environ["PRICEWATCH_DATABASE_URL"],row_factory=dict_row,connect_timeout=5,
                             options="-c statement_timeout=5000") as conn:
            user=identity(conn)
            if not restricted(user):failed.append("restricted_operator")
            versions=conn.execute("SELECT version FROM pricewatch.schema_version").fetchall()
            if not {1,2,3,4}<=set(v["version"] for v in versions):failed.append("schema_versions")
            # Check pilot tables/view and necessary operator grants without mutation.
            permissions=conn.execute("""SELECT
                 has_table_privilege(current_user,'pricewatch.pilot_assignments','SELECT') AS assignments_read,
                 has_table_privilege(current_user,'pricewatch.pilot_source_status','SELECT') AS source_read,
                 has_table_privilege(current_user,'pricewatch.observations','INSERT') AS observation_insert,
                 has_table_privilege(current_user,'pricewatch.observations','DELETE') AS observation_delete,
                 has_column_privilege(current_user,'pricewatch.observations','status','UPDATE') AS status_update,
                 has_table_privilege(current_user,'pricewatch.review_events','INSERT') AS review_insert,
                 has_table_privilege(current_user,'pricewatch.review_events','DELETE') AS review_delete,
                 has_table_privilege(current_user,'pricewatch.portal_users','SELECT') AS users_read,
                 has_table_privilege(current_user,'pricewatch.portal_users','INSERT') AS users_insert,
                 has_table_privilege(current_user,'pricewatch.portal_audit','INSERT') AS audit_insert""").fetchone()
            required=("assignments_read","source_read","observation_insert","status_update","review_insert","users_read","audit_insert")
            forbidden=("observation_delete","review_delete","users_insert")
            if not all(permissions[k] for k in required) or any(permissions[k] for k in forbidden):
                failed.append("operator_grants")
            if whatsapp.enabled():
                if 5 not in {v["version"] for v in versions}:failed.append("whatsapp_migration")
                else:
                    wa=conn.execute("""SELECT
                        has_table_privilege(current_user,'pricewatch.whatsapp_intake','SELECT') AS rd,
                        has_table_privilege(current_user,'pricewatch.whatsapp_intake','INSERT') AS ins,
                        has_column_privilege(current_user,'pricewatch.whatsapp_intake','status','UPDATE') AS upd,
                        has_table_privilege(current_user,'pricewatch.whatsapp_intake','DELETE') AS del,
                        has_column_privilege(current_user,'pricewatch.whatsapp_intake','items','UPDATE') AS edit""").fetchone()
                    if not (wa["rd"] and wa["ins"] and wa["upd"]) or wa["del"] or wa["edit"]:failed.append("whatsapp_grants")
            operator=user["username"] if user else None
        if os.environ.get("PRICEWATCH_PUBLIC_LIVE")=="true":
            with psycopg.connect(os.environ["PRICEWATCH_PUBLIC_DATABASE_URL"],row_factory=dict_row,connect_timeout=5,
                                 options="-c statement_timeout=5000 -c default_transaction_read_only=on") as conn:
                user=identity(conn)
                if not restricted(user) or user["username"]==operator:failed.append("restricted_public_identity")
                perms=conn.execute("""SELECT
                  has_table_privilege(current_user,'pricewatch.public_quotes','SELECT') AS view_read,
                  has_table_privilege(current_user,'pricewatch.observations','SELECT') AS raw_read,
                  has_table_privilege(current_user,'pricewatch.portal_users','SELECT') AS user_read,
                  has_table_privilege(current_user,'pricewatch.review_events','SELECT') AS reviews_read,
                  has_table_privilege(current_user,'pricewatch.research_leads','SELECT') AS leads_read,
                  has_table_privilege(current_user,'pricewatch.pilot_assignments','SELECT') AS assignments_read,
                  has_table_privilege(current_user,'pricewatch.pilot_source_reviews','SELECT') AS source_reviews_read,
                  has_table_privilege(current_user,'pricewatch.portal_audit','SELECT') AS audit_read,
                  has_table_privilege(current_user,'pricewatch.portal_login_attempts','SELECT') AS login_read""").fetchone()
                if not perms["view_read"] or any(perms[k] for k in ("raw_read","user_read","reviews_read","leads_read","assignments_read","source_reviews_read","audit_read","login_read")):
                    failed.append("public_grants")
                if conn.execute("SELECT to_regclass('pricewatch.whatsapp_intake') IS NOT NULL AS present").fetchone()["present"]:
                    if conn.execute("SELECT has_any_column_privilege(current_user,'pricewatch.whatsapp_intake','SELECT,INSERT,UPDATE') OR has_table_privilege(current_user,'pricewatch.whatsapp_intake','DELETE') AS exposed").fetchone()["exposed"]:
                        failed.append("whatsapp_public_grants")
                conn.execute("SELECT 1 FROM pricewatch.public_quotes LIMIT 1").fetchall()
    except (psycopg.Error,ValueError):
        failed.append("database_or_migration")
    return failed

def create_app():
    app=Flask(__name__,static_folder=None)
    app.config["MAX_CONTENT_LENGTH"]=64*1024
    configure(app)
    lock=threading.Lock()
    cache={"time":0.0,"failed":True}
    def ready_cached():
        with lock:
            now=time.monotonic()
            if cache["time"]==0 or now-cache["time"]>=10:
                cache.update(time=now,failed=bool(readiness()))
            return not cache["failed"]
    @app.before_request
    def guard():
        if request.path not in ("/live","/ready") and (stage_config() or not ready_cached()):
            return jsonify(error="Staging configuration incomplete"),503

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Referrer-Policy"]="no-referrer"
        if request.path in ("/live","/ready"):response.headers["Cache-Control"]="no-store"
        return response

    @app.get("/")
    def home():return redirect(url_for("watch.home"))

    @app.get("/live")
    def live():return jsonify(status="alive")

    @app.get("/ready")
    def ready():
        # Health endpoint does not expose config values, database names or diagnostic details.
        if readiness():return jsonify(status="not_ready"),503
        return jsonify(status="ready")
    return app

app=create_app()


