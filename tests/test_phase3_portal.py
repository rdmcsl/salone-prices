import json,os,re
from datetime import date
import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash
from app import app
from pricewatch import store,portal_accounts

BASE="https://localhost"
PREFIX="/price-watch"
TEST_PASSWORD="test-only-long-password"
def get(client,path):
    return client.get(PREFIX+path,base_url=BASE)
def post(client,path,data):
    return client.post(PREFIX+path,data=data,base_url=BASE)
def token(response):
    return re.search(r'name="csrf_token" value="([^"]+)"',response.get_data(as_text=True)).group(1)
def login(client,user,password=TEST_PASSWORD):
    return post(client,"/portal/login",dict(username=user,password=password,csrf_token=token(get(client,"/portal/login"))))

def test_public_static_and_fail_closed(monkeypatch):
    monkeypatch.delenv("PRICEWATCH_DATABASE_URL",raising=False)
    monkeypatch.setenv("PRICEWATCH_PUBLIC_LIVE","false")
    monkeypatch.setattr(app,"secret_key",None)
    client=app.test_client()
    assert client.get("/",base_url=BASE).status_code==302
    home=get(client,"/")
    assert home.status_code==200 and b'id="weekly-compare"' in home.data
    assert b"Which city is selling higher?" in home.data
    assert "script-src 'self'" in home.headers["Content-Security-Policy"]
    assert get(client,"/api/prices").json["history"]==[]
    assert get(client,"/api/prices.csv").status_code==200
    assert get(client,"/portal/login").status_code==503
    monkeypatch.setenv("PRICEWATCH_PUBLIC_LIVE","true")
    monkeypatch.delenv("PRICEWATCH_PUBLIC_DATABASE_URL",raising=False)
    assert get(client,"/api/prices").status_code==503

@pytest.fixture
def db(monkeypatch):
    dsn=os.getenv("PRICEWATCH_TEST_DATABASE_URL")
    if not dsn:pytest.skip("disposable PostgreSQL not configured")
    if conninfo_to_dict(dsn).get("dbname")!="pricewatch_test":pytest.fail("Refusing test schema cleanup on non-test database")
    monkeypatch.setenv("PRICEWATCH_DATABASE_URL",dsn)
    monkeypatch.setenv("PRICEWATCH_PUBLIC_DATABASE_URL",dsn)
    monkeypatch.setenv("PRICEWATCH_PUBLIC_LIVE","true")
    monkeypatch.setattr(app,"secret_key","test-only-key-"+("x"*40))
    with psycopg.connect(dsn,row_factory=dict_row,autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS pricewatch CASCADE")
        store.bootstrap(conn);portal_accounts.migrate(conn);portal_accounts.migrate(conn)
        portal_accounts.create(conn,"reporter01",TEST_PASSWORD,"reporter")
        portal_accounts.create(conn,"reviewer01",TEST_PASSWORD,"reviewer")
        portal_accounts.create(conn,"admin01",TEST_PASSWORD,"admin")
        store.add_source(conn,"institution","Test institution","example.org")
        try:yield conn
        finally:conn.execute("DROP SCHEMA IF EXISTS pricewatch CASCADE")

def submission(csrf,price="100",**kwargs):
    return dict(dict(csrf_token=csrf,date=date.today().isoformat(),product_code="rice-imported-50kg",
                     market_code="bo",price=price,currency="SLE",price_type="retail",source_code="institution",
                     source_url="https://example.org/price-report",confirm="yes"),**kwargs)

def test_reporter_review_dashboard_flow(db):
    reporter=app.test_client();reviewer=app.test_client();public=app.test_client()
    assert reporter.get(PREFIX+"/portal/login",base_url="http://localhost").status_code==403
    assert get(reporter,"/portal").status_code==302
    response=login(reporter,"reporter01")
    assert response.status_code==302
    cookie=response.headers["Set-Cookie"]
    for flag in ("Secure","HttpOnly","SameSite=Strict"):assert flag in cookie
    assert get(reporter,"/portal/admin").status_code==403
    assert get(reporter,"/portal/review").status_code==403
    submit_page=get(reporter,"/portal/submit");assert submit_page.status_code==200
    assert post(reporter,"/portal/submit",submission("wrong")).status_code==400
    assert post(reporter,"/portal/submit",submission(token(submit_page),source_url="https://wrong.example/report")).status_code==400
    assert post(reporter,"/portal/submit",submission(token(submit_page),submitted_by="reviewer01",status="approved")).status_code==302
    row=db.execute("SELECT id,submitted_by,status FROM pricewatch.observations").fetchone()
    assert row["submitted_by"]=="reporter01" and row["status"]=="pending"
    assert get(public,"/api/prices").json["history"]==[]
    assert login(reviewer,"reviewer01").status_code==302
    assert get(reviewer,"/portal/submit").status_code==403
    queue=get(reviewer,"/portal/review");assert queue.status_code==200 and b"Imported rice" in queue.data
    decision={"csrf_token":token(queue),"decision":"approved","reason":"Evidence checked","confirm":"yes"}
    assert post(reporter,"/portal/review/"+str(row["id"]),decision).status_code==403
    assert post(reviewer,"/portal/review/"+str(row["id"]),dict(decision,csrf_token="wrong")).status_code==400
    assert post(reviewer,"/portal/review/"+str(row["id"]),dict(decision,confirm="")).status_code==302
    assert get(public,"/api/prices").json["history"]==[]
    assert post(reviewer,"/portal/review/"+str(row["id"]),decision).status_code==302
    data=get(public,"/api/prices").json
    assert data["current"]==[] and data["history"]==[]
    assert db.execute("SELECT status FROM pricewatch.observations WHERE id=%s",(row["id"],)).fetchone()["status"]=="approved"
    assert "reporter01" not in json.dumps(data) and "Evidence checked" not in json.dumps(data)
    csv_response=get(public,"/api/prices.csv")
    assert b"100.0" not in csv_response.data and b"reporter01" not in csv_response.data
    assert b"approved" in get(reporter,"/portal").data
    assert get(reviewer,"/portal/review").status_code==200

def test_admin_source_and_self_review_restrictions(db):
    admin=app.test_client()
    assert login(admin,"admin01").status_code==302
    page=get(admin,"/portal/admin")
    assert page.status_code==200 and b"reporter01" in page.data
    user=db.execute("SELECT password_hash FROM pricewatch.portal_users WHERE username='reporter01'").fetchone()
    assert TEST_PASSWORD not in user["password_hash"] and check_password_hash(user["password_hash"],TEST_PASSWORD)
    assert user["password_hash"].encode() not in page.data
    assert post(admin,"/portal/admin",dict(csrf_token=token(page),code="new-source",name="New institution",host="source.example.org")).status_code==302
    assert db.execute("SELECT code FROM pricewatch.sources WHERE code='new-source'").fetchone()
    assert post(admin,"/portal/admin/sources/new-source",dict(csrf_token=token(get(admin,"/portal/admin")),action="disable")).status_code==302
    assert not db.execute("SELECT enabled FROM pricewatch.sources WHERE code='new-source'").fetchone()["enabled"]
    s=get(admin,"/portal/submit");assert post(admin,"/portal/submit",submission(token(s))).status_code==302
    obs=db.execute("SELECT id FROM pricewatch.observations").fetchone()["id"]
    queue=get(admin,"/portal/review")
    assert b"No independent pending" in queue.data
    assert post(admin,"/portal/review/"+str(obs),dict(csrf_token=token(queue),decision="approved",confirm="yes",reason="self")).status_code==302
    assert db.execute("SELECT status FROM pricewatch.observations WHERE id=%s",(obs,)).fetchone()["status"]=="pending"

def test_login_csrf_rate_limit_and_session_revocation(db):
    client=app.test_client()
    assert post(client,"/portal/login",dict(username="reporter01",password=TEST_PASSWORD)).status_code==400
    assert login(client,"nobody","bad-password").status_code==401
    for _ in range(7):assert login(client,"nobody","bad-password").status_code==401
    assert login(client,"nobody","bad-password").status_code==429
    assert login(client,"reporter01").status_code==302
    page=get(client,"/portal")
    assert page.status_code==200 and page.headers["Cache-Control"]=="no-store"
    assert post(client,"/portal/logout",dict(csrf_token="bad")).status_code==400
    second=app.test_client();assert login(second,"reporter01").status_code==302
    assert post(client,"/portal/logout",dict(csrf_token=token(page))).status_code==302
    assert get(second,"/portal").status_code==302
    assert login(client,"reporter01").status_code==302
    portal_accounts.set_enabled(db,"reporter01",False)
    assert get(client,"/portal").status_code==302
    assert login(client,"reporter01").status_code==401

def test_review_rejection_never_public(db):
    reporter=app.test_client();reviewer=app.test_client()
    assert login(reporter,"reporter01").status_code==302
    assert post(reporter,"/portal/submit",submission(token(get(reporter,"/portal/submit")))).status_code==302
    obs=db.execute("SELECT id FROM pricewatch.observations").fetchone()["id"]
    assert login(reviewer,"reviewer01").status_code==302
    queue=get(reviewer,"/portal/review")
    assert post(reviewer,"/portal/review/"+str(obs),dict(csrf_token=token(queue),decision="rejected",reason="Source mismatch")).status_code==302
    assert get(app.test_client(),"/api/prices").json["history"]==[]
    assert db.execute("SELECT status FROM pricewatch.observations").fetchone()["status"]=="rejected"

def test_restricted_public_and_runtime_database_roles(db):
    from psycopg import sql
    import secrets
    operator="test_operator_"+secrets.token_hex(5)
    public="test_public_"+secrets.token_hex(5)
    def role_stmt(statement,role):
        db.execute(sql.SQL(statement).format(sql.Identifier(role)))
    role_stmt("CREATE ROLE {} NOLOGIN",operator)
    role_stmt("CREATE ROLE {} NOLOGIN",public)
    try:
        for statement in (
            "GRANT USAGE ON SCHEMA pricewatch TO {}",
            "GRANT SELECT ON pricewatch.districts,pricewatch.markets,pricewatch.products,pricewatch.sources,pricewatch.observations,pricewatch.portal_users,pricewatch.portal_login_attempts,pricewatch.portal_audit TO {}",
            "GRANT INSERT ON pricewatch.sources,pricewatch.observations,pricewatch.review_events,pricewatch.portal_login_attempts,pricewatch.portal_audit TO {}",
            "GRANT UPDATE (enabled) ON pricewatch.sources TO {}",
            "GRANT UPDATE (status) ON pricewatch.observations TO {}",
            "GRANT UPDATE (session_version) ON pricewatch.portal_users TO {}",
            "GRANT UPDATE,DELETE ON pricewatch.portal_login_attempts TO {}",
            "GRANT USAGE ON SEQUENCE pricewatch.observations_id_seq,pricewatch.review_events_id_seq,pricewatch.portal_audit_id_seq TO {}",
        ):role_stmt(statement,operator)
        role_stmt("GRANT USAGE ON SCHEMA pricewatch TO {}",public)
        role_stmt("GRANT SELECT ON pricewatch.public_quotes TO {}",public)
        role_stmt("SET ROLE {}",operator)
        row=submission("test")
        row["unit"]="50 kg bag"
        assert store.ingest(db,[row],"reporter01",date.today())["inserted_pending"]==1
        obs=db.execute("SELECT id FROM pricewatch.observations").fetchone()["id"]
        store.review(db,obs,"approved","reviewer01","public evidence checked")
        portal_accounts.audit(db,"reviewer01","review-approved",str(obs))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("DELETE FROM pricewatch.observations")
        db.execute("RESET ROLE")
        role_stmt("SET ROLE {}",public)
        assert len(db.execute("SELECT * FROM pricewatch.public_quotes").fetchall())==1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT * FROM pricewatch.portal_users")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT * FROM pricewatch.observations")
    finally:
        db.execute("RESET ROLE")
        for role in (operator,public):
            role_stmt("DROP OWNED BY {}",role)
            role_stmt("DROP ROLE {}",role)


def test_named_sunday_staff_login_and_public_fuel_comparison(db,monkeypatch):
    from pricewatch import field,field_admin,pilot
    monkeypatch.setenv("PRICEWATCH_STAFF_PHONE_KEY","test-only-key-"+("f"*40))
    monkeypatch.setenv("PRICEWATCH_PILOT_MODE","true")
    pilot.migrate(db)
    pilot.verify_source(db,"institution","reviewer01","approved","test survey methodology",True,True)
    bo=field_admin.register_site(db,"bo","test-station","Test Bo station","station")
    ft=field_admin.register_site(db,"freetown","test-station","Test Freetown station","station")
    for phone,site,amount in [("076123456",bo,"42"),("077123456",ft,"40")]:
        alias=field_admin.enroll(db,phone,TEST_PASSWORD,site,"admin01")
        client=app.test_client()
        response=login(client,phone)
        assert response.status_code==302 and response.headers["Location"].endswith("/portal/sunday")
        survey=get(client,"/portal/sunday")
        assert survey.status_code==200 and site.encode() in survey.data and b"Sunday price survey" in survey.data
        assert b"fuel-oil-l" not in survey.data
        assert get(client,"/portal/review").status_code==403
        payload=dict(csrf_token=token(survey),date=field.latest_sunday(field.today_sl()).isoformat(),
                     market_code=site,source_code="institution",source_url="https://example.org/survey",
                     price_petrol="") 
        payload["price_petrol-l"]=amount
        payload["confirm"]="yes"
        assert post(client,"/portal/sunday",dict(payload,market_code=ft if site==bo else bo)).status_code==400
        assert post(client,"/portal/sunday",dict(payload,date="2026-12-19")).status_code==400
        assert post(client,"/portal/sunday",payload).status_code==302
        pending=db.execute("SELECT id,status FROM pricewatch.observations WHERE submitted_by=%s",(alias,)).fetchone()
        assert pending["status"]=="pending"
        store.review(db,pending["id"],"approved","reviewer01","test evidence independently checked")
    public=app.test_client()
    home=get(public,"/?category=Fuel")
    assert home.status_code==200
    assert b"Test Bo station" in home.data and b"Test Freetown station" in home.data
    assert b"+5.0%" in home.data and b"+2.00" in home.data
    assert b"Bo vs Freetown" in home.data and b"Fuel oil" not in home.data
    assert b"076123456" not in home.data and b"077123456" not in home.data
    exported=get(public,"/api/comparison.csv?category=Fuel")
    assert exported.status_code==200 and bo.encode() in exported.data and ft.encode() in exported.data



def test_public_comparison_and_history_exclude_kenema(monkeypatch):
    from pricewatch import web
    def row(market, name, amount):
        return dict(product_code="petrol-l",commodity="Petrol",market_code=market,
                    market=name,district=name,price_type="retail",category="Fuel",
                    unit="litre",date="2026-12-20",price_nle=amount,source_count=1,
                    sources=[dict(source_name="Test source",source_url="https://example.org/report")])
    rows=[row("bo-site-test","Test Bo market",42),row("freetown","Freetown",40),
          row("kenema","Kenema",99),row("kenema-site-test","Test Kenema site",99)]
    monkeypatch.setattr(web,"get_snapshot",lambda:dict(as_of="2026-12-21",currency="SLE",current=rows,historical=[],history=rows))
    client=app.test_client()
    assert b"Kenema" not in get(client,"/?category=Fuel").data
    assert b"Kenema" not in get(client,"/history/").data
    assert b"Kenema" not in get(client,"/api/comparison.csv?category=Fuel").data
    assert b"Kenema" not in get(client,"/api/prices.csv").data
    assert {r["market_code"] for r in get(client,"/api/prices").json["history"]}=={"bo","freetown"}



def test_whatsapp_private_queue_to_independent_review(db,monkeypatch):
    import hashlib,hmac
    from pricewatch import pilot,field,field_admin,whatsapp,whatsapp_init
    from test_whatsapp import payload,KEY,PHONE
    pilot.migrate(db)
    db.execute("INSERT INTO pricewatch.schema_version(version) VALUES (4) ON CONFLICT DO NOTHING")
    db.execute("CREATE ROLE wa_test_operator NOLOGIN")
    db.execute("CREATE ROLE wa_test_public NOLOGIN")
    try:
        whatsapp_init.migrate(db,"wa_test_operator","wa_test_public",test=True)
        whatsapp_init.migrate(db,"wa_test_operator","wa_test_public",test=True)
        assert not db.execute("SELECT has_table_privilege('wa_test_public','pricewatch.whatsapp_intake','SELECT') AS allowed").fetchone()["allowed"]
        assert not db.execute("SELECT has_column_privilege('wa_test_operator','pricewatch.whatsapp_intake','items','UPDATE') AS allowed").fetchone()["allowed"]
        monkeypatch.setenv("PRICEWATCH_STAFF_PHONE_KEY",KEY)
        monkeypatch.setenv("PRICEWATCH_WHATSAPP_INBOX","true")
        monkeypatch.setenv("PRICEWATCH_WHATSAPP_WEBHOOK","true")
        monkeypatch.setenv("PRICEWATCH_WHATSAPP_PHONE_ID","12345678")
        monkeypatch.setenv("PRICEWATCH_WHATSAPP_APP_SECRET","s"*40)
        monkeypatch.setenv("PRICEWATCH_WHATSAPP_VERIFY_TOKEN","t"*40)
        monkeypatch.setenv("PRICEWATCH_WHATSAPP_SOURCE_CODE","institution")
        pilot.verify_source(db,"institution","reviewer01","approved","Test evidence",True,True)
        site=field_admin.register_site(db,"bo","test","Test market","market")
        field_admin.enroll(db,PHONE,TEST_PASSWORD,site,"admin01")
        day=field.latest_sunday(field.today_sl()).isoformat()
        body=f"{whatsapp.HEADER}\nDate: {day}\nSite: {site}\nCurrency: NLE\nPetrol (litre): 40"
        admin=app.test_client(); public=app.test_client()
        assert login(admin,"admin01").status_code==302
        page=get(admin,"/portal/whatsapp")
        assert page.status_code==200
        assert post(admin,"/portal/whatsapp",dict(csrf_token=token(page),phone=PHONE,report=body)).status_code==302
        assert post(admin,"/portal/whatsapp",dict(csrf_token=token(page),phone=PHONE,report=body)).status_code==302
        assert PHONE.encode() not in get(admin,"/portal/whatsapp").data
        assert get(public,"/portal/whatsapp").status_code==302
        path=PREFIX+"/whatsapp/webhook"
        response=public.get(path,base_url=BASE,query_string={"hub.mode":"subscribe","hub.verify_token":"t"*40,"hub.challenge":"123"})
        assert response.status_code==200 and response.data==b"123"
        raw=json.dumps(payload(body)).encode()
        sig="sha256="+hmac.new(b"s"*40,raw,hashlib.sha256).hexdigest()
        assert public.post(path,base_url=BASE,data=raw).status_code==403
        assert public.post(path,base_url=BASE,data=raw,headers={"X-Hub-Signature-256":sig}).status_code==200
        rows=db.execute("SELECT id,status FROM pricewatch.whatsapp_intake").fetchall()
        assert len(rows)==1 and rows[0]["status"]=="queued"
        assert not store.pending(db)
        detail="/portal/whatsapp/"+rows[0]["id"]
        page=get(admin,detail)
        assert page.status_code==200
        assert post(admin,detail,dict(csrf_token=token(page),source_url="https://example.org/test-survey",action="submit",confirm="yes")).status_code==302
        obs=store.pending(db)
        assert len(obs)==1
        with pytest.raises(ValueError,match="transcriber"):
            store.review(db,obs[0]["id"],"approved","admin01","Self review")
        store.review(db,obs[0]["id"],"approved","reviewer01","Independent review")
        assert db.execute("SELECT status FROM pricewatch.observations WHERE id=%s",(obs[0]["id"],)).fetchone()["status"]=="approved"
    finally:
        db.execute("DROP OWNED BY wa_test_operator,wa_test_public")
        db.execute("DROP ROLE wa_test_operator,wa_test_public")


def test_direct_field_evidence_approval_and_public_boundary(db,monkeypatch):
    from datetime import timedelta
    from pricewatch import field,field_admin,pilot,field_evidence
    from psycopg import sql
    from uuid import uuid4
    operator,public=("pw81_op_"+uuid4().hex[:10],"pw81_pub_"+uuid4().hex[:10])
    try:
        for role in (operator,public):
            db.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
        pilot.migrate(db)
        for v in (4,5):
            db.execute("INSERT INTO pricewatch.schema_version(version) VALUES (%s) ON CONFLICT DO NOTHING",(v,))
        field_evidence.migrate(db,operator,public,test=True)
        field_evidence.migrate(db,operator,public,test=True)
        assert not db.execute("SELECT has_table_privilege(%s,'pricewatch.field_evidence','SELECT') AS allowed",(public,)).fetchone()["allowed"]
        assert db.execute("SELECT has_table_privilege(%s,'pricewatch.public_field_evidence','SELECT') AS allowed",(public,)).fetchone()["allowed"]
        monkeypatch.setenv("PRICEWATCH_PILOT_MODE","true")
        monkeypatch.setenv("PRICEWATCH_FIELD_EVIDENCE_ORIGIN","https://example.org")
        monkeypatch.setenv("PRICEWATCH_FIELD_EVIDENCE_SOURCE_CODE","institution")
        portal_accounts.create(db,"admin02",TEST_PASSWORD,"admin")
        site=field_admin.register_site(db,"bo","test-market","Test Market","market")
        pilot.assign(db,"admin01",site,"admin02",True,True)
        pilot.verify_source(db,"institution","reviewer01","approved","test source evidence",True,True)
        day=field.latest_sunday(field.today_sl())-timedelta(days=4)
        raw=f"market_code,product_code,quotes_nle\n{site},rice-imported-50kg,850|820|800"
        admin,reviewer,visitor=(app.test_client() for _ in range(3))
        assert login(admin,"admin01").status_code==302
        page=get(admin,"/portal/field-report")
        assert page.status_code==200
        payload=dict(csrf_token=token(page),date=day.isoformat(),report=raw,confirm="yes")
        assert post(admin,"/portal/field-report",payload).status_code==302
        assert post(admin,"/portal/field-report",payload).status_code==302
        entry=db.execute("SELECT key,observation_id FROM pricewatch.field_evidence").fetchone()
        assert db.execute("SELECT count(*) AS n FROM pricewatch.field_evidence").fetchone()["n"]==1
        assert get(visitor,"/evidence/"+entry["key"]).status_code==404
        assert get(visitor,"/portal/field-evidence/"+entry["key"]).status_code==302
        assert login(reviewer,"reviewer01").status_code==302
        assert b"820" in get(reviewer,"/portal/field-evidence/"+entry["key"]).data
        with pytest.raises(ValueError):
            store.review(db,entry["observation_id"],"approved","admin01","self approval")
        store.review(db,entry["observation_id"],"approved","reviewer01","independent test review")
        evidence=get(visitor,"/evidence/"+entry["key"])
        assert evidence.status_code==200 and b"820" in evidence.data and b"850" in evidence.data
        assert b"admin01" not in evidence.data
        assert get(visitor,"/api/prices").json["history"]==[]
        unmatched_home=get(visitor,"/?date="+day.isoformat())
        assert b"Test Market" in unmatched_home.data  # separately approved city quote
        assert b"No matching approved prices yet" in unmatched_home.data
        assert b"820" not in get(visitor,"/api/comparison.csv?date="+day.isoformat()).data
        ft=field_admin.register_site(db,"freetown","test-market","Freetown Test Market","market")
        pilot.assign(db,"admin01",ft,"admin02",True,True)
        raw_ft=f"market_code,product_code,quotes_nle\n{ft},rice-imported-50kg,800"
        assert post(admin,"/portal/field-report",dict(payload,report=raw_ft)).status_code==302
        pending=db.execute("SELECT id FROM pricewatch.observations WHERE status='pending'").fetchone()
        assert get(visitor,"/api/prices").json["history"]==[]
        store.review(db,pending["id"],"approved","reviewer01","independent test review")
        assert b"Test Market" in get(visitor,"/?date="+day.isoformat()).data
        assert b"+2.5%" in get(visitor,"/?date="+day.isoformat()).data
        assert len(get(visitor,"/api/prices").json["history"])==2
        assert b"820" in get(visitor,"/api/comparison.csv?date="+day.isoformat()).data
    finally:
        for role in (operator,public):
            db.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


def test_grouped_market_entry_and_catalogue_migration(db,monkeypatch):
    from pricewatch import field,field_admin,pilot,field_evidence,market_catalogue
    from psycopg import sql
    from uuid import uuid4
    operator,public=("pw83_op_"+uuid4().hex[:10],"pw83_pub_"+uuid4().hex[:10])
    try:
        for role in (operator,public):
            db.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
        pilot.migrate(db)
        for v in (4,5):
            db.execute("INSERT INTO pricewatch.schema_version(version) VALUES (%s) ON CONFLICT DO NOTHING",(v,))
        field_evidence.migrate(db,operator,public,test=True)
        # Simulate an existing Phase 8.2 catalogue, with no new local package codes.
        from pricewatch.catalog import UNCALIBRATED_PACKAGES
        db.execute("DELETE FROM pricewatch.products WHERE code=ANY(%s)",(list(UNCALIBRATED_PACKAGES),))
        market_catalogue.migrate(db,test=True)
        market_catalogue.migrate(db,test=True)
        assert db.execute("SELECT count(*) AS n FROM pricewatch.products WHERE code=ANY(%s)",(list(UNCALIBRATED_PACKAGES),)).fetchone()["n"]==len(UNCALIBRATED_PACKAGES)
        monkeypatch.setenv("PRICEWATCH_PILOT_MODE","true")
        monkeypatch.setenv("PRICEWATCH_FIELD_EVIDENCE_ORIGIN","https://example.org")
        monkeypatch.setenv("PRICEWATCH_FIELD_EVIDENCE_SOURCE_CODE","institution")
        portal_accounts.create(db,"admin02",TEST_PASSWORD,"admin")
        bo=field_admin.register_site(db,"bo","test-market","Test Market","market")
        station=field_admin.register_site(db,"bo","test-bp","Test BP","station")
        for site in (bo,station):
            pilot.assign(db,"admin01",site,"admin02",True,True)
        pilot.verify_source(db,"institution","reviewer01","approved","test source evidence",True,True)
        admin=app.test_client()
        assert login(admin,"admin01").status_code==302
        page=get(admin,"/portal/field-report")
        assert b"Daily or weekly market prices" in page.data
        assert b"quote_vegetable-oil-batta" in page.data and b"quote_rice-imported-25kg" in page.data
        assert b"quote_palm-oil-20l" in page.data and b"quote_sugar-25kg" in page.data and b"quote_cement-local-unspecified" in page.data
        assert b"<strong>Vegetable oil</strong>" in page.data
        assert b"<strong>Native (ruff) rice</strong>" in page.data
        payload={"csrf_token":token(page),"mode":"basket","date":field.today_sl().isoformat(),
                 "food_market":bo,"fuel_market":station,"confirm":"yes",
                 "quote_vegetable-oil-batta":"870","quote_rice-imported-25kg":"440/420",
                 "quote_petrol-l":"40"}
        assert post(admin,"/portal/field-report",dict(payload,fuel_market=bo)).status_code==400
        assert db.execute("SELECT count(*) AS n FROM pricewatch.observations").fetchone()["n"]==0
        assert post(admin,"/portal/field-report",payload).status_code==302
        assert post(admin,"/portal/field-report",payload).status_code==302
        rows=db.execute("SELECT product_code,price_sle,market_code,status FROM pricewatch.observations").fetchall()
        assert len(rows)==3 and all(r["status"]=="pending" for r in rows)
        assert next(r for r in rows if r["product_code"]=="rice-imported-25kg")["price_sle"]==430
        assert next(r for r in rows if r["product_code"]=="petrol-l")["market_code"]==station
        assert get(app.test_client(),"/api/prices").json["history"]==[]
    finally:
        for role in (operator,public):
            db.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


def test_public_bo_field_bulletin_is_not_verified_data(monkeypatch):
    from datetime import date
    from pricewatch import field,web
    monkeypatch.setattr(field,"today_sl",lambda:date(2026,12,31))
    monkeypatch.setattr(web,"get_snapshot",lambda:{"as_of":"2026-12-31","history":[]})
    client=app.test_client()
    home=get(client,"/")
    assert home.status_code==200
    assert b"Bo City Market Prices" in home.data and b"Freetown Market Prices" in home.data
    assert b"Field verified" in home.data and b"BCGC Smart Intelligence" in home.data and b"Bo City Central Market" in home.data
    assert home.data.index(b'id="bo-market-gallery-title"') < home.data.index(b'class="bo-board"')
    assert home.data.count(b'class="bo-gallery-photo"')==3
    assert b"870.00" in home.data and b"2,500.00" in home.data and b"Median: 820.00" in home.data
    assert home.data.count(b'class="bo-quote" data-product=')==16
    assert b"bo-fuel" in home.data and b"800.00" in home.data and b"450.00" in home.data
    assert b"does not enter the price index" not in home.data
    assert get(client,"/api/prices").json["history"]==[]
    assert b"870" not in get(client,"/api/comparison.csv").data


def test_public_freetown_bulletin_is_separate_from_comparisons(monkeypatch):
    from datetime import date
    from pricewatch import field,web
    monkeypatch.setattr(field,"today_sl",lambda:date(2027,1,2))
    monkeypatch.setattr(web,"get_snapshot",lambda:{"as_of":"2027-01-02","history":[]})
    client=app.test_client()
    home=get(client,"/")
    assert home.status_code==200
    assert home.data.count(b'data-station=')==5
    assert b"Zala" in home.data and b"39.00" in home.data and b"44.00" in home.data
    assert b"Collection date and market name not yet supplied" in home.data
    assert b"929.00" in home.data and b"Not reported" in home.data
    assert get(client,"/api/prices").json["history"]==[]
    assert b"860" not in get(client,"/api/comparison.csv").data


def test_weekly_field_comparison_is_at_top(monkeypatch):
    from datetime import date
    from pricewatch import field,web
    monkeypatch.setattr(field,"today_sl",lambda:date(2027,1,2))
    monkeypatch.setattr(web,"get_snapshot",lambda:{"as_of":"2027-01-02","history":[]})
    client=app.test_client()
    home=get(client,"/")
    assert home.status_code==200
    assert home.data.index(b'id="weekly-compare"') < home.data.index(b'id="bo-prices"')
    assert home.data.count(b'data-weekly-fuel=')==2
    assert home.data.count(b'data-weekly-rice=')==2
    assert b"Bo costs NLe 1.00 more (2.56%)" in home.data
    assert b"Freetown higher" in home.data
    assert get(client,"/api/prices").json["history"]==[]



def test_city_market_directory_migration(db):
    from pricewatch import market_sites, field_admin, pilot
    from psycopg import sql
    from uuid import uuid4
    operator,public=("pw9_op_"+uuid4().hex[:10],"pw9_pub_"+uuid4().hex[:10])
    try:
        for role in (operator,public):
            db.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
        pilot.migrate(db)
        db.execute("INSERT INTO pricewatch.schema_version(version) VALUES (8) ON CONFLICT DO NOTHING")
        portal_accounts.create(db,"cityadmin02",TEST_PASSWORD,"admin")
        old=field_admin.register_site(db,"bo","city-central","Bo City Central Market","market")
        market_sites.migrate(db,operator,public,test=True)
        market_sites.migrate(db,operator,public,test=True)
        assert market_sites.register(db,"admin01","bo","Bo Central Market","market")==old
        site=market_sites.register(db,"admin01","makeni","New Test Market","market")
        assert site.startswith("makeni-site-")
        assert market_sites.register(db,"admin01","makeni","New Test Market","market")==site
        with pytest.raises(ValueError):
            market_sites.assign(db,"admin01","admin01",site)
        assert not pilot.assigned(db,"admin01",site)
        market_sites.assign(db,"cityadmin02","admin01",site)
        assert pilot.assigned(db,"admin01",site)
        assert db.execute("SELECT has_function_privilege(%s,'pricewatch.register_city_site(text,text,text,text)','EXECUTE') AS allowed",(operator,)).fetchone()["allowed"]
        assert not db.execute("SELECT has_function_privilege(%s,'pricewatch.register_city_site(text,text,text,text)','EXECUTE') AS allowed",(public,)).fetchone()["allowed"]
        assert not db.execute("SELECT has_function_privilege(%s,'pricewatch.ensure_city_site(text,text,text)','EXECUTE') AS allowed",(operator,)).fetchone()["allowed"]
    finally:
        for role in (operator,public):
            db.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
