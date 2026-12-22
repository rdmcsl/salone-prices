"""Strict, private WhatsApp intake. No personal conversations or unverified prices are published."""
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import hmac
import json
import os
import re
from .catalog import PRODUCTS
from .field import site_city, phone_alias

HEADER = "SALONE PRICE WATCH 2027"
CITIES = {"bo", "freetown"}
ITEMS = {code:(name, unit, category) for code,name,category,unit in PRODUCTS if code != "fuel-oil-l"}
LABELS = {f"{name} ({unit})".lower():code for code,(name,unit,_) in ITEMS.items()}

def enabled():
    return os.environ.get("PRICEWATCH_WHATSAPP_INBOX") == "true"

def webhook_enabled():
    return enabled() and os.environ.get("PRICEWATCH_WHATSAPP_WEBHOOK") == "true"

def config_valid():
    return (len(os.environ.get("PRICEWATCH_WHATSAPP_APP_SECRET","")) >= 32
            and len(os.environ.get("PRICEWATCH_WHATSAPP_VERIFY_TOKEN","")) >= 32
            and len(os.environ.get("PRICEWATCH_STAFF_PHONE_KEY","")) >= 32
            and bool(re.fullmatch(r"[0-9]{5,32}",os.environ.get("PRICEWATCH_WHATSAPP_PHONE_ID",""))))

def signature_valid(raw, signature, secret):
    if len(secret) < 32 or not re.fullmatch(r"sha256=[0-9a-f]{64}",signature or ""):
        return False
    return hmac.compare_digest(signature, "sha256="+hmac.new(secret.encode(),raw,sha256).hexdigest())

def template(site="bo-site-your-registered-market", category=None):
    return "\n".join([HEADER,"Date: YYYY-MM-DD","Site: "+site,"Currency: NLE"]+
                     [f"{name} ({unit}): " for _,(name,unit,cat) in ITEMS.items() if not category or cat==category])

def parse_report(text, today):
    """Parse exact product labels or canonical codes. Missing values are not estimates."""
    if not isinstance(text,str) or len(text)>4096:
        raise ValueError("Report exceeds the 4096-character limit")
    lines=[line.strip().strip("*").strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0].upper()!=HEADER:
        raise ValueError("Use the official Salone Price Watch report header")
    fields, items = {}, {}
    seen=set()
    for number,line in enumerate(lines[1:],2):
        key, sep, value=line.partition(":")
        key=key.strip().lower();value=value.strip()
        if not sep: raise ValueError(f"Line {number}: expected a label and colon")
        code=key if key in ITEMS else LABELS.get(key)
        if key in ("date","site","currency"):
            if key in fields: raise ValueError(f"Line {number}: repeated field")
            fields[key]=value
        elif code:
            if code in seen: raise ValueError(f"Line {number}: repeated product")
            seen.add(code)
            if value.upper() in ("","N/A","NA"):continue
            if not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,6})?",value):
                raise ValueError(f"Line {number}: enter a positive NLe number or N/A")
            price=Decimal(value)
            if not 0 < price < Decimal("1e14"):raise ValueError(f"Line {number}: invalid price")
            items[code]=format(price.normalize(),"f")
        else:
            raise ValueError(f"Line {number}: unknown label; use the supplied template")
    if fields.get("currency","").upper() not in ("NLE","SLE"):
        raise ValueError("Currency must explicitly be NLE")
    market=fields.get("site","")
    if site_city(market) not in CITIES:raise ValueError("Use an assigned Bo or Freetown site code")
    try: day=date.fromisoformat(fields.get("date",""))
    except ValueError:raise ValueError("Date must be YYYY-MM-DD") from None
    if day.isoformat()!=fields["date"] or day>today or day.weekday()!=6:
        raise ValueError("Date must be an actual Sunday no later than today")
    if not items:raise ValueError("Enter at least one observed price")
    # Only store canonical structured fields; no free text, telephone or sender name.
    return dict(date=day.isoformat(),site=market,items=items)

def fingerprint(alias, report):
    return sha256(json.dumps([alias,report],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def incoming(payload, phone_id, today, key=None):
    """Yield only structured text reports addressed to this business phone ID.
    Invalid/unrelated/media-only messages are intentionally ignored, never persisted.
    """
    if not isinstance(payload,dict) or payload.get("object")!="whatsapp_business_account":return
    for entry in payload.get("entry",[]) if isinstance(payload.get("entry"),list) else []:
        if not isinstance(entry,dict):continue
        for change in entry.get("changes",[]) if isinstance(entry.get("changes"),list) else []:
            if not isinstance(change,dict) or change.get("field")!="messages":continue
            value=change.get("value")
            if not isinstance(value,dict) or not isinstance(value.get("metadata"),dict) or str(value["metadata"].get("phone_number_id"))!=phone_id:continue
            for message in value.get("messages",[]) if isinstance(value.get("messages"),list) else []:
                if not isinstance(message,dict) or message.get("type")!="text" or not isinstance(message.get("text"),dict):continue
                mid=message.get("id")
                if not isinstance(mid,str) or not 1<=len(mid)<=512:continue
                try:
                    alias=phone_alias(message.get("from"),key)
                    report=parse_report(message["text"].get("body"),today)
                except (ValueError,InvalidOperation):continue
                yield alias,report,sha256(mid.encode()).hexdigest()
