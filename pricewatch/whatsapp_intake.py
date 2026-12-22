"""Private intake repository. Separate operator acceptance and independent price review."""
import json
from . import pilot, store, portal_accounts, whatsapp

def queue(conn, alias, report, actor=None, message_key=None):
    if not pilot.assigned(conn,alias,report["site"]):
        raise ValueError("Collector is not enrolled and assigned to this site")
    identity=whatsapp.fingerprint(alias,report)
    row=conn.execute("""INSERT INTO pricewatch.whatsapp_intake
        (id, sender, market_code, observed_on, items, via, imported_by, message_key)
        VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
        (identity,alias,report["site"],report["date"],json.dumps(report["items"]),
         "webhook" if message_key else "paste",actor,message_key)).fetchone()
    if row and actor:portal_accounts.audit(conn,actor,"whatsapp-pasted",identity)
    return bool(row)

def list_reports(conn):
    return conn.execute("""SELECT i.id,i.observed_on,i.items,i.via,i.status,i.received_at,
        m.name AS market FROM pricewatch.whatsapp_intake i
        JOIN pricewatch.markets m ON m.code=i.market_code
        ORDER BY (i.status='queued') DESC,i.received_at DESC LIMIT 100""").fetchall()

def get_report(conn, identity, lock=False):
    return conn.execute("""SELECT i.*,m.name AS market FROM pricewatch.whatsapp_intake i
        JOIN pricewatch.markets m ON m.code=i.market_code WHERE i.id=%s"""+(" FOR UPDATE OF i" if lock else ""), (identity,)).fetchone()

def accept(conn, identity, actor, source_code, source_url, today):
    with conn.transaction():
        item=get_report(conn,identity,True)
        if not item or item["status"]!="queued":raise ValueError("Report is no longer awaiting intake")
        pilot.account(conn,actor,("admin",))
        if not pilot.assigned(conn,item["sender"],item["market_code"]):raise ValueError("Collector assignment no longer active")
        if not pilot.eligible_source(conn,source_code):raise ValueError("Approved public field evidence source required")
        rows=[]
        for code,amount in item["items"].items():
            if code not in whatsapp.ITEMS:raise ValueError("Unsupported product")
            unit=whatsapp.ITEMS[code][1]
            rows.append(dict(date=item["observed_on"].isoformat(),product_code=code,market_code=item["market_code"],
                unit=unit,price=amount,currency="SLE",price_type="retail",source_code=source_code,source_url=source_url,supersedes_id=""))
        result=store.ingest(conn,rows,item["sender"],today,return_ids=True)
        conn.execute("""UPDATE pricewatch.whatsapp_intake SET status='submitted',handled_by=%s,
          handled_at=now(),observation_ids=%s WHERE id=%s""",(actor,result["inserted_ids"],identity))
        portal_accounts.audit(conn,actor,"whatsapp-intake-submitted",identity)
        return result

def discard(conn,identity,actor):
    with conn.transaction():
        pilot.account(conn,actor,("admin",))
        if not conn.execute("""UPDATE pricewatch.whatsapp_intake SET status='discarded',handled_by=%s,handled_at=now()
            WHERE id=%s AND status='queued'""",(actor,identity)).rowcount:raise ValueError("Report is no longer awaiting intake")
        portal_accounts.audit(conn,actor,"whatsapp-intake-discarded",identity)
