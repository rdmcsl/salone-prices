from datetime import date,timedelta
from decimal import Decimal
import json
import os
import pytest
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from pricewatch import store
from pricewatch.model import validate,report,normalize_price,url_host
from pricewatch.cli import prototype_rows,atomic_export

TODAY=date.today()
def raw(days=0,price="100",**changes):
    return dict({"date":(TODAY-timedelta(days=days)).isoformat(),
                 "product_code":"rice-imported-50kg","market_code":"bo","unit":"50 kg bag",
                 "price":price,"currency":"SLE","price_type":"retail","source_code":"test-source",
                 "source_url":"https://example.org/report"},**changes)

@pytest.mark.parametrize("changes",[
    {"currency":""},{"currency":"USD"},{"currency":"SLL","price":"0.0001"},{"price":"NaN"},
    {"price":"0"},{"price":"-1"},{"price":"1.0000001"},{"date":(TODAY+timedelta(days=1)).isoformat()},
    {"price_type":"unknown"},{"source_url":"http://example.org/report"},
    {"source_url":"https://u:p@example.org/report"},{"source_url":"https://example.org/report?token=abc"},
    {"unit":""},{"supersedes_id":"-1"},{"market_code":"Bo / Kenema"},
])
def test_invalid_input(changes):
    with pytest.raises(ValueError): validate(raw(**changes),TODAY)

def test_exact_conversion_and_fingerprint():
    a=validate(raw(price="100000",currency="SLL"),TODAY)
    assert a["price_sle"]==Decimal("100")
    assert validate(raw(price="100.00"),TODAY)["fingerprint"]==validate(raw(price="100"),TODAY)["fingerprint"]
    assert a["fingerprint"]!=validate(raw(price="100"),TODAY)["fingerprint"]

def quote(days,price,source="a",ptype="retail",product="rice-imported-50kg"):
    return dict(observed_on=TODAY-timedelta(days=days),product_code=product,market_code="bo",
                price_type=ptype,price_sle=Decimal(price),source_code=source,source_name="Public institution",
                source_url="https://example.org/report",commodity="Imported rice",market="Bo",
                district="Bo",unit="50 kg bag",category="Food",submitted_by="private-actor",notes="private-note")

def test_weekly_snapshot_and_history():
    data=report([quote(1,"100"),quote(1,"120","b"),quote(8,"100"),
                 quote(30,"90"),quote(1,"500",ptype="official")],TODAY)
    retail=next(r for r in data["current"] if r["price_type"]=="retail")
    official=next(r for r in data["current"] if r["price_type"]=="official")
    assert (retail["price_nle"],retail["change_pct"],retail["source_count"])==(110,10,2)
    assert official["status"]=="BASELINE"
    assert len(data["history"])==4
    assert "private-actor" not in json.dumps(data) and "private-note" not in json.dumps(data)

def test_stale_and_baseline():
    data=report([quote(20,"100")],TODAY)
    assert data["current"]==[] and len(data["historical"])==1
    assert report([quote(0,"100")],TODAY)["current"][0]["status"]=="BASELINE"

def test_prototype_import_ignores_previous_approval():
    old={"date":TODAY.isoformat(),"commodity":"Imported rice","market":"Bo",
         "unit":"50 kg bag","price_nle":"100","price_type":"retail",
         "source_url":"https://example.org/report","verified_by":"private-person","notes":"private"}
    row=next(prototype_rows([old],"test-source"));assert row["product_code"]=="rice-imported-50kg"
    assert "verified_by" not in row and "notes" not in row
    with pytest.raises(ValueError): next(prototype_rows([dict(old,unit="bag")],"test-source"))

def test_export_atomic(tmp_path):
    path=tmp_path/"prices.json"; atomic_export(path,report([],TODAY))
    assert json.loads(path.read_text())["history"]==[]

@pytest.fixture
def db():
    dsn=os.getenv("PRICEWATCH_TEST_DATABASE_URL")
    if not dsn: pytest.skip("disposable PostgreSQL not configured")
    if conninfo_to_dict(dsn).get("dbname") != "pricewatch_test":
        pytest.fail("Refusing destructive tests unless database name is pricewatch_test")
    with psycopg.connect(dsn,row_factory=dict_row,autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS pricewatch CASCADE")
        store.bootstrap(conn)
        store.bootstrap(conn)  # idempotent
        store.add_source(conn,"test-source","Test institution","example.org")
        try: yield conn
        finally: conn.execute("DROP SCHEMA IF EXISTS pricewatch CASCADE")

def test_db_end_to_end_review_correction_and_export(db):
    original=raw(8,"100")
    assert store.ingest(db,[original,original],"submitter",TODAY)=={"inserted_pending":1,"duplicates_skipped":1}
    obs=store.pending(db)[0]["id"]
    assert store.snapshot(db,TODAY)["history"]==[]
    with pytest.raises(ValueError): store.review(db,obs,"approved","SUBMITTER","self review")
    store.review(db,obs,"approved","reviewer","checked public evidence")
    store.ingest(db,[raw(1,"110")],"submitter",TODAY)
    latest=store.pending(db)[0]["id"]
    store.review(db,latest,"approved","reviewer","checked public evidence")
    assert store.snapshot(db,TODAY)["current"][0]["change_pct"]==10
    store.ingest(db,[raw(1,"120",supersedes_id=str(latest))],"submitter",TODAY)
    corr=store.pending(db)[0]["id"]
    store.review(db,corr,"approved","reviewer","correction from source")
    result=store.snapshot(db,TODAY)
    assert result["current"][0]["change_pct"]==20
    assert len(result["history"])==2
    events=db.execute("SELECT decision FROM pricewatch.review_events ORDER BY id").fetchall()
    assert [r["decision"] for r in events]==["approved","approved","superseded","approved"]
    assert db.execute("SELECT status FROM pricewatch.observations WHERE id=%s",(latest,)).fetchone()["status"]=="superseded"
    with pytest.raises(psycopg.Error): db.execute("UPDATE pricewatch.observations SET price_sle=1 WHERE id=%s",(corr,))
    with pytest.raises(psycopg.Error): db.execute("DELETE FROM pricewatch.review_events")
    assert "submitter" not in json.dumps(result) and "reviewer" not in json.dumps(result)

def test_db_conflict_and_invalid_import_rollback(db):
    with pytest.raises(ValueError):
        store.ingest(db,[raw(),raw(price="120",unit="kg")],"submitter",TODAY)
    assert store.pending(db)==[]
    with pytest.raises(ValueError):
        store.ingest(db,[raw(source_url="https://wrong.example/report")],"submitter",TODAY)
    store.ingest(db,[raw(),raw(price="120")],"submitter",TODAY)
    first,second=store.pending(db)
    store.review(db,first["id"],"approved","reviewer","checked")
    with pytest.raises(psycopg.errors.UniqueViolation):
        store.review(db,second["id"],"approved","reviewer","conflicting unlinked quote")
    assert store.pending(db)[0]["id"]==second["id"]
    store.review(db,second["id"],"rejected","reviewer","conflicting quote")
    assert store.pending(db)==[]
    assert store.snapshot(db,TODAY)["current"][0]["price_nle"]==100

def test_db_research_never_published(db):
    store.save_leads(db,[("https://example.org/research","Unverified lead")])
    assert db.execute("SELECT count(*) AS n FROM pricewatch.research_leads").fetchone()["n"]==1
    assert store.snapshot(db,TODAY)["history"]==[]
