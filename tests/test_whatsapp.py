import unittest
import hashlib
import hmac
from datetime import date
from pricewatch import whatsapp, field

DAY = date(2026,12,20)
KEY = "test-only-key-" + "x"*40
PHONE = "23276123456"
SITE = "bo-site-test"
REPORT = "SALONE PRICE WATCH 2027\nDate: 2026-12-20\nSite: bo-site-test\nCurrency: NLE\nPetrol (litre): 40.00\nDiesel (litre): N/A"

def payload(body=REPORT, phone_id="12345678", kind="text"):
    return {"object":"whatsapp_business_account","entry":[{"changes":[{"field":"messages","value":{
        "metadata":{"phone_number_id":phone_id},"messages":[{"id":"wamid.example","from":PHONE,"type":kind,"text":{"body":body}}]
    }}]}]}

class WhatsAppTest(unittest.TestCase):
    def test_parse_and_fingerprint(self):
        p=whatsapp.parse_report(REPORT,DAY)
        self.assertEqual(p,{"date":"2026-12-20","site":SITE,"items":{"petrol-l":"40"}})
        q=whatsapp.parse_report(REPORT.replace("40.00","40"),DAY)
        alias=field.phone_alias(PHONE,KEY)
        self.assertEqual(whatsapp.fingerprint(alias,p),whatsapp.fingerprint(alias,q))
        self.assertNotIn("Fuel oil",whatsapp.template(SITE))

    def test_invalid_reports(self):
        for body in ("Hello",REPORT.replace("NLE","SLL"),REPORT.replace("2026-12-20","2026-12-19"),
                     REPORT.replace("2026-12-20","2026-12-27"),REPORT.replace("bo-site","kenema-site"),
                     REPORT.replace("40.00","0"),REPORT.replace("40.00","40 per gallon"),
                     REPORT+"\nPetrol (litre): 41",REPORT+"\nFuel oil (litre): 33"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                whatsapp.parse_report(body,DAY)

    def test_signatures(self):
        secret="s"*40; raw=b'{"test":true}'
        sig="sha256="+hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
        self.assertTrue(whatsapp.signature_valid(raw,sig,secret))
        self.assertFalse(whatsapp.signature_valid(raw+b" ",sig,secret))
        self.assertFalse(whatsapp.signature_valid(raw,"sha256=bad",secret))

    def test_only_targeted_structured_text(self):
        entries=list(whatsapp.incoming(payload(),"12345678",DAY,KEY))
        self.assertEqual(len(entries),1)
        alias,report,message_key=entries[0]
        self.assertEqual(alias,field.phone_alias(PHONE,KEY))
        self.assertNotIn(PHONE,str(entries))
        self.assertNotIn("wamid.example",str(entries))
        self.assertEqual(message_key,hashlib.sha256(b"wamid.example").hexdigest())
        for value in (payload("ordinary conversation"),payload(phone_id="99999999"),payload(kind="image"),None,{"object":"whatsapp_business_account","entry":None}):
            self.assertEqual(list(whatsapp.incoming(value,"12345678",DAY,KEY)),[])
