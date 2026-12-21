from datetime import date,timedelta
import os,csv,json,re
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict,make_conninfo
from psycopg.rows import dict_row
import pytest
from pricewatch import store,portal_accounts,pilot,staging,smoke,phase5_init,phase5_review

def test_templates_match_catalogue():
    root=Path(__file__).resolve().parents[1]/"docs/pilot"
    with (root/"market-plan.csv").open() as f:rows=list(csv.DictReader(f))
    assert {r["market_code"] for r in rows}==set(pilot.PILOT_MARKETS)
    assert sum(int(r["reporter_assignment_target"]) for r in rows)==10
    with (root/"priority-basket.csv").open() as f:products=list(csv.DictReader(f))
    assert {r["product_code"] for r in products}==set(pilot.PRIORITY_PRODUCTS)
    assert all(r["price_type"]=="retail" for r in products)
    assert len(products)==12
    from pricewatch.model import FIELDS
    assert (root/"field-price-template.csv").read_text().strip().split(",")==list(FIELDS)

def test_staging_fails_closed_without_config(monkeypatch):
    monkeypatch.delenv("PRICEWATCH_STAGING",raising=False)
    client=staging.create_app().test_client()
    assert client.get("/live").status_code==200
    assert client.get("/ready").status_code==503
    assert client.get("/ready").json=={"status":"not_ready"}
    assert client.get("/price-watch/").status_code==503
    monkeypatch.setenv("PRICEWATCH_STAGING","true")
    monkeypatch.setenv("PRICEWATCH_PILOT_MODE","true")
    monkeypatch.setenv("PRICEWATCH_SESSION_SECRET","x"*40)
    monkeypatch.setenv("PRICEWATCH_DATABASE_URL","postgresql://test@localhost/production")
    assert "pricewatch_database_url_staging_database" in staging.stage_config()
    monkeypatch.setenv("ENABLE_PRICE_ALERTS","true")
    assert "legacy_services_disabled" in staging.stage_config()

def test_smoke_rejects_private_fields():
    valid={"as_of":None,"currency":"SLE","current":[],"historical":[],"history":[]}
    smoke.validate_snapshot(valid)
    with pytest.raises(ValueError):smoke.validate_snapshot(dict(valid,history=[{"submitted_by":"private"}]))
    with pytest.raises(ValueError):smoke.validate_snapshot(dict(valid,current=[{"sources":[{"source_name":"x","source_url":"https://example.org","reviewer":"private"}]}]))

@pytest.fixture
def db(monkeypatch):
    dsn=os.getenv("PRICEWATCH_TEST_DATABASE_URL")
    if not dsn:pytest.skip("disposable PostgreSQL not configured")
    if conninfo_to_dict(dsn).get("dbname")!="pricewatch_test":pytest.fail("Refusing cleanup on non-test DB")
    monkeypatch.setenv("PRICEWATCH_PILOT_MODE","true")
    monkeypatch.setenv("PRICEWATCH_DATABASE_URL",dsn)
    with psycopg.connect(dsn,row_factory=dict_row,autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS pricewatch CASCADE")
        store.bootstrap(conn);portal_accounts.migrate(conn);pilot.migrate(conn);pilot.migrate(conn)
        monkeypatch.setattr(phase5_init,"STAGE_DATABASE","pricewatch_test")
        phase5_init.migrate(conn);phase5_init.migrate(conn)
        for user,role in [("reporter01","reporter"),("reviewer01","reviewer"),("admin01","admin")]:
            portal_accounts.create(conn,user,"test-only-long-password",role)
        store.add_source(conn,"institution","Synthetic test institution","example.org")
        try:yield conn
        finally:conn.execute("DROP SCHEMA IF EXISTS pricewatch CASCADE")

def raw(market="bo",price="100",ptype="retail",days=0):
    return dict(date=(date.today()-timedelta(days=days)).isoformat(),product_code="rice-imported-50kg",
                market_code=market,unit="50 kg bag",price=price,currency="SLE",price_type=ptype,
                source_code="institution",source_url="https://example.org/report")

def test_pilot_gates_assignments_and_sources(db):
    with pytest.raises(ValueError):pilot.assign(db,"reporter01","bo","admin01",False,True)
    with pytest.raises(ValueError):pilot.assign(db,"admin01","bo","admin01",True,True)
    with pytest.raises(ValueError):pilot.verify_source(db,"institution","reviewer01","approved","checked",True,False)
    with pytest.raises(ValueError):store.ingest(db,[raw()],"reporter01",date.today())
    pilot.assign(db,"reporter01","bo","admin01",True,True)
    assert pilot.assigned(db,"reporter01","bo")
    with pytest.raises(ValueError):store.ingest(db,[raw()],"reporter01",date.today())
    pilot.verify_source(db,"institution","reviewer01","approved","checked",True,True)
    assert pilot.eligible_source(db,"institution")
    with pytest.raises(ValueError):store.ingest(db,[raw("kenema")],"reporter01",date.today())
    assert store.ingest(db,[raw(),raw()],"reporter01",date.today())=={"inserted_pending":1,"duplicates_skipped":1}
    obs=store.pending(db)[0]["id"]
    with pytest.raises(ValueError):store.review(db,obs,"approved","reporter01","self")
    pilot.verify_source(db,"institution","reviewer01","revoked","rights no longer confirmed",False,False)
    with pytest.raises(ValueError):store.review(db,obs,"approved","reviewer01","revoked source")
    with pytest.raises(ValueError):store.ingest(db,[raw(price="120")],"reporter01",date.today())
    pilot.verify_source(db,"institution","reviewer01","approved","rights renewed",True,True)
    store.review(db,obs,"approved","reviewer01","checked")
    pilot.unassign(db,"reporter01","bo","admin01")
    with pytest.raises(ValueError):store.ingest(db,[raw(price="130")],"reporter01",date.today())
    assert store.snapshot(db,date.today())["current"][0]["price_nle"]==100

def test_source_review_independence_and_coverage(db):
    portal_accounts.audit(db,"admin01","source-added","institution")
    with pytest.raises(ValueError):pilot.verify_source(db,"institution","admin01","approved","own source",True,True)
    pilot.verify_source(db,"institution","reviewer01","approved","checked",True,True)
    pilot.assign(db,"reporter01","bo","admin01",True,True)
    store.ingest(db,[raw(),raw(ptype="official"),raw(days=10)],"reporter01",date.today())
    for row in store.pending(db):store.review(db,row["id"],"approved","reviewer01","checked")
    result=pilot.coverage(db,date.today());bo=next(m for m in result["markets"] if m["market"]=="bo")
    assert result["verified_sources"]==1 and len(result["markets"])==5
    assert bo["active_reporters"]==1 and bo["approved_basket_items"]==1 and len(bo["missing_products"])==11
    assert all(m["approved_basket_items"]==0 for m in result["markets"] if m["market"]!="bo")
    with pytest.raises(psycopg.Error):db.execute("DELETE FROM pricewatch.pilot_source_reviews")

def test_staging_role_readiness_and_isolation(db,monkeypatch):
    import secrets
    dsn=os.getenv("PRICEWATCH_TEST_DATABASE_URL")
    operator="pilot_operator_"+secrets.token_hex(5);public="pilot_public_"+secrets.token_hex(5)
    def execute(statement,role):db.execute(sql.SQL(statement).format(sql.Identifier(role)))
    execute("CREATE ROLE {} LOGIN",operator);execute("CREATE ROLE {} LOGIN",public)
    try:
        for statement in (
            "GRANT USAGE ON SCHEMA pricewatch TO {}",
            "GRANT SELECT ON pricewatch.districts,pricewatch.markets,pricewatch.products,pricewatch.sources,pricewatch.observations,pricewatch.portal_users,pricewatch.portal_login_attempts,pricewatch.portal_audit,pricewatch.schema_version,pricewatch.pilot_assignments,pricewatch.pilot_source_status TO {}",
            "GRANT INSERT ON pricewatch.sources,pricewatch.observations,pricewatch.review_events,pricewatch.portal_login_attempts,pricewatch.portal_audit TO {}",
            "GRANT UPDATE (enabled) ON pricewatch.sources TO {}",
            "GRANT UPDATE (status) ON pricewatch.observations TO {}",
            "GRANT UPDATE (session_version) ON pricewatch.portal_users TO {}",
            "GRANT UPDATE,DELETE ON pricewatch.portal_login_attempts TO {}",
            "GRANT USAGE ON SEQUENCE pricewatch.observations_id_seq,pricewatch.review_events_id_seq,pricewatch.portal_audit_id_seq TO {}",
        ):execute(statement,operator)
        execute("GRANT USAGE ON SCHEMA pricewatch TO {}",public)
        execute("GRANT SELECT ON pricewatch.public_quotes TO {}",public)
        for flag in staging.FORBIDDEN_FLAGS:monkeypatch.setenv(flag,"false")
        monkeypatch.setattr(staging,"STAGE_DATABASE","pricewatch_test")
        for key,value in {"PRICEWATCH_STAGING":"true","PRICEWATCH_PILOT_MODE":"true","PRICEWATCH_SESSION_SECRET":"x"*48,
                          "PRICEWATCH_DATABASE_URL":make_conninfo(dsn,user=operator),
                          "PRICEWATCH_PUBLIC_DATABASE_URL":make_conninfo(dsn,user=public),
                          "PRICEWATCH_PUBLIC_LIVE":"true"}.items():monkeypatch.setenv(key,value)
        # CI postgres requires password auth. Create disposable roles using the test DB's
        # password only if present, never a production credential.
        password=conninfo_to_dict(dsn).get("password")
        if password:
            for role in (operator,public):
                db.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role),sql.Literal(password)))
        assert staging.readiness()==[]
        client=staging.create_app().test_client()
        assert client.get("/ready",base_url="https://localhost").status_code==200
        assert client.get("/price-watch/",base_url="https://localhost").status_code==200
        assert client.get("/price-watch/api/prices",base_url="https://localhost").json["history"]==[]
        for path in ("/admin","/signup","/ussd","/webhooks/orange-money"):
            assert client.get(path,base_url="https://localhost").status_code==404
        assert client.get("/price-watch/portal",base_url="https://localhost").status_code==302
        # Exercise actual restricted runtime pilot intake and approval.
        pilot.assign(db,"reporter01","bo","admin01",True,True)
        pilot.verify_source(db,"institution","reviewer01","approved","evidence checked",True,True)
        reporter=staging.create_app().test_client()
        login=reporter.get("/price-watch/portal/login",base_url="https://localhost")
        token=re.search(r'name="csrf_token" value="([^"]+)"',login.get_data(as_text=True)).group(1)
        assert reporter.post("/price-watch/portal/login",data={"csrf_token":token,"username":"reporter01","password":"test-only-long-password"},base_url="https://localhost").status_code==302
        form=reporter.get("/price-watch/portal/submit",base_url="https://localhost")
        assert form.status_code==200 and b'value="bo"' in form.data and b'value="kenema"' not in form.data
        assert reporter.get("/price-watch/portal/pilot",base_url="https://localhost").status_code==403
        reviewer=staging.create_app().test_client()
        login=reviewer.get("/price-watch/portal/login",base_url="https://localhost")
        token=re.search(r'name="csrf_token" value="([^"]+)"',login.get_data(as_text=True)).group(1)
        assert reviewer.post("/price-watch/portal/login",data={"csrf_token":token,"username":"reviewer01","password":"test-only-long-password"},base_url="https://localhost").status_code==302
        dashboard=reviewer.get("/price-watch/portal/pilot",base_url="https://localhost")
        assert dashboard.status_code==200 and b"Five-market pilot readiness" in dashboard.data
        with store.connect() as restricted:
            store.ingest(restricted,[raw()],"reporter01",date.today())
            obs=store.pending(restricted)[0]["id"]
            store.review(restricted,obs,"approved","reviewer01","checked")
        assert client.get("/price-watch/api/prices",base_url="https://localhost").json["current"][0]["price_nle"]==100
        execute("GRANT SELECT ON pricewatch.portal_users TO {}",public)
        assert "public_grants" in staging.readiness()
        # Reject owner even with correct database name.
        monkeypatch.setenv("PRICEWATCH_DATABASE_URL",dsn)
        assert "restricted_operator" in staging.readiness()
    finally:
        for role in (operator,public):
            execute("DROP OWNED BY {}",role);execute("DROP ROLE {}",role)


def test_phase5_national_scope_and_pending_projection(db):
    pilot.assign(db,"reporter01","national","admin01",True,True)
    pilot.verify_source(db,"institution","reviewer01","approved","checked",True,True)
    candidate=raw(market="national",ptype="official")
    candidate.update(product_code="petrol-l",unit="litre")
    with pytest.raises(ValueError):
        store.ingest(db,[dict(candidate,price_type="retail")],"reporter01",date.today())
    assert store.ingest(db,[candidate,candidate],"reporter01",date.today())=={"inserted_pending":1,"duplicates_skipped":1}
    assert db.execute("SELECT count(*) AS n FROM pricewatch.public_quotes").fetchone()["n"]==0
    obs=store.pending(db)[0]["id"]
    with pytest.raises(ValueError):
        phase5_review.approve(db,[candidate],"reviewer01","checked",True,False,date.today())
    with pytest.raises(ValueError):
        phase5_review.approve(db,[candidate],"reporter01","checked",True,True,date.today())
    assert phase5_review.approve(db,[candidate],"reviewer01","checked",True,True,date.today())==1
    assert phase5_review.approve(db,[candidate],"reviewer01","checked",True,True,date.today())==0
    snapshot=store.snapshot(db,date.today())
    assert snapshot["current"][0]["market_code"]=="national"
    assert snapshot["current"][0]["price_type"]=="official"
    assert len(pilot.coverage(db,date.today())["markets"])==5
    smoke.validate_snapshot(snapshot)
