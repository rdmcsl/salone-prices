"""
SaloneMarket – SMS sender

Handles:
  - Formatting the weekly price alert SMS (fits in 160 chars)
  - Sending bulk SMS to all active subscribers via Africa's Talking
  - Sending individual confirmation / notification SMS
  - Weekly WhatsApp digest (Food, Fuel, Cement)
  - Logging send results to a dated CSV in logs/
"""

import logging
import os
from datetime import date
from typing import Optional

import africastalking
import re

from config import (
    AT_API_KEY, AT_SENDER_ID, AT_USERNAME,
    CROPS, LOG_DIR, MARKETS,
)
from sheets import get_active_subscribers, get_best_market
from cement_prices import CEMENT_PRICES, resolve_district

logger = logging.getLogger(__name__)

# Initialise Africa's Talking SDK once at import time
try:
    if not AT_API_KEY:
        raise RuntimeError("Messaging provider not configured")
    africastalking.initialize(AT_USERNAME, AT_API_KEY)
    _sms = africastalking.SMS
    _whatsapp = getattr(africastalking, "WhatsApp", None)
except Exception as e:
    logger.warning("AT not initialized")
    _sms = None
    _whatsapp = None


# ── SMS Message formatting ───────────────────────────────────────────────────

def format_price_sms(prices: dict, subscriber_crops: list[str]) -> str:
    """
    Builds a single SMS (<=160 chars) for the given subscriber's chosen crops.

    Example output:
        SaloneMarket 28 Apr
        RICE: Bo 420 | FTN 460 | Ken 410
        CASSAVA: Bo 80 | FTN 95
        Best: sell RICE in Freetown.
        Txt STOP to unsub
    """
    today = date.today().strftime("%-d %b")
    lines = [f"SaloneMarket report {today}"]

    best_crop = None
    best_market_name = None
    best_price = 0

    market_abbrev = {
        "freetown": "FTN",
        "bo":       "Bo",
        "kenema":   "Ken",
        "makeni":   "Mak",
        "koidu":    "Koi",
    }

    for crop_key in subscriber_crops:
        if crop_key not in prices:
            continue
        # Gracefully handle keys not in CROPS config (e.g. rice_local, rice_imported)
        crop_info  = CROPS.get(crop_key, {})
        crop_name  = crop_info.get("name", crop_key.replace("_", " ")).upper()
        unit       = crop_info.get("unit", "kg")
        emoji      = crop_info.get("emoji", "")
        crop_prices = prices[crop_key]
        if not crop_prices or not isinstance(crop_prices, dict):
            continue

        parts = []
        for mkt, price in sorted(crop_prices.items(), key=lambda x: -x[1]):
            abbrev = market_abbrev.get(mkt.lower(), mkt[:3].title())
            parts.append(f"{abbrev} {price:,}")
            if price > best_price:
                best_price = price
                best_crop = crop_name.title()
                best_market_name = MARKETS.get(mkt, {}).get("name", mkt.title())

        lines.append(f"{emoji} {crop_name}/{unit}: " + " | ".join(parts))

    if best_crop and best_market_name:
        lines.append(f"💡 Best: sell {best_crop} in {best_market_name}!")

    lines.append("Txt STOP to unsub")

    msg = "\n".join(lines)

    # Trim aggressively if over 160 chars
    if len(msg) > 160:
        lines_trimmed = lines[:3] + [lines[-1]]
        msg = "\n".join(lines_trimmed)

    suffix = "\nTxt STOP to unsub"
    if len(msg) > 160:
        msg = msg[:160-len(suffix)] + suffix
    return msg


def format_welcome_sms(name: str, crops: list[str]) -> str:
    crop_names = ", ".join(CROPS[c]["name"] for c in crops if c in CROPS)
    return (
        f"Welcome to SaloneMarket, {name}! "
        f"You'll get weekly prices for: {crop_names}. "
        f"First alert Monday 7am. Txt STOP to unsubscribe."
    )[:160]


def format_payment_confirmation_sms(name: str, paid_until: str) -> str:
    return (
        f"SaloneMarket: Payment confirmed, {name}. "
        f"Subscription active until {paid_until}. Thank you!"
    )[:160]


def format_trial_ending_sms(name: str, days_left: int) -> str:
    return (
        f"SaloneMarket: Your trial period ends in {days_left} day(s), {name}. "
        "Paid plans are not yet enabled."
    )[:160]


# ── SMS Sending ──────────────────────────────────────────────────────────────

def send_sms(phone: str, message: str) -> dict:
    """
    Sends a single SMS via Africa's Talking (Sierra Leone numbers)
    or Twilio (international/US numbers).
    """
    phone = str(phone).strip()   # coerce int/float from Sheet to string
    if os.getenv("ENABLE_OUTBOUND_MESSAGING") != "true":
        return {"error": "outbound_disabled"}
    if not re.fullmatch(r"\+[1-9]\d{7,14}", phone):
        return {"error": "invalid_phone"}
    is_salone = phone.startswith("+232")
    if not is_salone:
        return _send_via_twilio(phone, message)

    if _sms is None:
        logger.warning("AT SMS skipped (not initialized)")
        return _send_via_twilio(phone, message)
    try:
        response = _sms.send(message, [phone], sender_id=AT_SENDER_ID)
        logger.debug("AT SMS submitted")
        return response
    except Exception as exc:
        logger.warning("AT SMS failed; no automatic retry to avoid duplicates")
        return {"error": "provider_failed"}


def _send_via_twilio(phone: str, message: str) -> dict:
    """Fallback SMS via Twilio for international numbers."""
    try:
        import os
        from twilio.rest import Client
        sid   = os.getenv("TWILIO_ACCOUNT_SID")
        token = os.getenv("TWILIO_AUTH_TOKEN")
        frm   = os.getenv("TWILIO_FROM_NUMBER")
        if not sid or not token or not frm:
            return {"error": "Twilio not configured"}
        client = Client(sid, token)
        msg = client.messages.create(body=message, from_=frm, to=phone)
        logger.info("Twilio SMS submitted")
        return {"MessageData": {"Message": "Sent", "sid": msg.sid}}
    except Exception as exc:
        logger.error("Twilio SMS failed")
        return {"error": "provider_failed"}


def send_bulk_sms(recipients: list[dict], message_fn) -> list[dict]:
    """Sends personalised SMS to a list of subscriber dicts."""
    results = []
    for sub in recipients:
        phone = sub.get("phone", "")
        if not phone:
            continue
        msg = message_fn(sub)
        resp = send_sms(phone, msg)
        status = "success" if "error" not in resp else "failed"
        results.append({"phone": phone, "status": status, "message": msg, "response": resp})

    _log_results(results)
    logger.info("Bulk send complete: %d sent, %d failed",
                sum(1 for r in results if r["status"] == "success"),
                sum(1 for r in results if r["status"] == "failed"))
    return results


def send_broadcast(phones: list[str], message: str) -> dict:
    """Sends the SAME message to up to 1,000 numbers in a single API call."""
    if os.getenv("ENABLE_OUTBOUND_MESSAGING") != "true" or _sms is None:
        return {"error": "outbound_disabled"}
    try:
        response = _sms.send(message, phones, sender_id=AT_SENDER_ID)
        logger.info("Broadcast sent to %d numbers", len(phones))
        return response
    except Exception as exc:
        logger.error("Broadcast failed: %s", exc)
        return {"error": "provider_failed"}


# ── Weekly SMS blast entry point ─────────────────────────────────────────────

def run_weekly_blast(prices: dict) -> list[dict]:
    """
    Main function called by the cron scheduler every Monday at 07:00.
    Fetches active subscribers, builds personalised SMS, fires them all.
    """
    subscribers = get_active_subscribers()
    if not subscribers:
        logger.warning("No active subscribers – blast skipped")
        return []

    def build_message(sub: dict) -> str:
        raw = [c.strip() for c in str(sub.get("crops", "")).split(",") if c.strip()]
        # Only keep crop keys that exist in both CROPS config and prices dict
        crops = [c for c in raw if c in CROPS and c in prices]
        if not crops:
            # Fall back to whatever food items we have prices for
            crops = [c for c in ["rice_local", "rice_imported", "cassava", "palm_oil"] if c in prices]
        if not crops:
            crops = list(prices.keys())[:3]
        return format_price_sms(prices, crops)

    results = send_bulk_sms(subscribers, build_message)
    return results


# ── WhatsApp message formatting ──────────────────────────────────────────────

def _px(prices: dict, crop: str, district: str):
    """Get price for a crop in a district with fallbacks."""
    d = prices.get(crop, {})
    if isinstance(d, dict):
        return d.get(district, d.get(district.lower(), "—"))
    return d or "—"


def format_whatsapp_food(name: str, district: str, prices: dict, plan: str = "free") -> str:
    """Formats the weekly Food & Agriculture WhatsApp digest."""
    today = date.today().strftime("%-d %b %Y")
    first = name.split()[0] if name else "there"
    is_pro = plan in ("pro", "biz", "individual")

    lines = [
        f"👋 Hi {first}!",
        "",
        "📊 *SL Market Tracker — Food & Agriculture*",
        f"📅 Prepared {today} (observation dates not verified) · {district}",
        "",
        "🌾 *FOOD PRICES (retail)*",
        f"Rice local 50kg.......NLe {_px(prices, 'rice_local', district)}",
        f"Rice imported 50kg....NLe {_px(prices, 'rice_imported', district)}",
        f"Palm oil 1L..............NLe {_px(prices, 'palm_oil', district)}",
        f"Sugar 50kg...............NLe {_px(prices, 'sugar', district)}",
        f"Onion 1kg.................NLe {_px(prices, 'onion', district)}",
    ]

    if is_pro:
        lines += [
            f"Tomato 1kg................NLe {_px(prices, 'tomato', district)}",
            f"Dried fish 1kg............NLe {_px(prices, 'dried_fish', district)}",
            f"Groundnut oil 1L.........NLe {_px(prices, 'groundnut_oil', district)}",
            f"Wheat flour 50kg.........NLe {_px(prices, 'wheat_flour', district)}",
            f"Cassava 50kg..............NLe {_px(prices, 'cassava', district)}",
        ]
    else:
        lines.append("_(Upgrade to Pro for all 15 items)_")

    lines += [
        "",
        f"📌 _Retail prices · {district}_",
        "",
        "",
        "_— = unavailable; verify before relying on these prices_",
        "_Reply STOP to unsubscribe_",
    ]
    return "\n".join(lines)


def format_whatsapp_fuel(name: str, district: str, prices: dict) -> str:
    """Formats the weekly Fuel & Energy WhatsApp digest."""
    today = date.today().strftime("%-d %b %Y")
    first = name.split()[0] if name else "there"

    return "\n".join([
        f"👋 Hi {first}!",
        "",
        "⛽ *SL Market Tracker — Fuel & Energy*",
        f"📅 Prepared {today} (observation dates not verified) · {district}",
        "",
        "🚗 *PUMP PRICES (per litre)*",
        f"Petrol (PMS).......NLe {_px(prices, 'petrol', district)}",
        f"Diesel (AGO).......NLe {_px(prices, 'diesel', district)}",
        f"Kerosene (DPK)...NLe {_px(prices, 'kerosene', district)}",
        "",
        f"📌 _Reported pump prices · {district}_",
        "",
        "",
        "_— = unavailable; verify before relying on these prices_",
        "_Reply STOP to unsubscribe_",
    ])


def format_whatsapp_cement(name: str, district: str, prices: dict) -> str:
    """Formats the weekly Cement & Construction WhatsApp digest."""
    today = date.today().strftime("%-d %b %Y")
    first = name.split()[0] if name else "there"

    # Resolve district to canonical name; merge hardcoded defaults so prices
    # are always populated even before the Sheet is seeded.
    canon  = resolve_district(district)
    merged = prices   # live Sheet prices override defaults

    imp_whl    = merged.get("cement_imported_wholesale", "—")
    loc_whl    = merged.get("cement_local_wholesale", "—")
    imp_retail = _px(merged, "cement_imported", canon)
    loc_retail = _px(merged, "cement_local",    canon)

    return "\n".join([
        f"👋 Hi {first}!",
        "",
        "🏗 *SL Market Tracker — Cement & Construction*",
        f"📅 Prepared {today} (observation dates not verified) · {canon}",
        "",
        "💰 *WHOLESALE — national (per 50kg bag)*",
        f"Imported 42.5R......NLe {imp_whl}",
        f"Local 32.5R...........NLe {loc_whl}",
        "",
        f"🏪 *RETAIL · {canon} (per 50kg bag)*",
        f"Imported 42.5R......NLe {imp_retail}",
        f"Local 32.5R...........NLe {loc_retail}",
        "",
        "📌 _Reported prices; source date not yet verified_",
        "",
        "",
        "_— = unavailable; verify before relying on these prices_",
        "_Reply STOP to unsubscribe_",
    ])


# ── WhatsApp sender ──────────────────────────────────────────────────────────

def send_whatsapp_msg(phone: str, message: str) -> dict:
    """
    Sends a single WhatsApp message via Africa's Talking SDK.
    Phone must be in E.164 format: +23276XXXXXXX
    """
    phone = str(phone).strip()   # coerce int/float from Sheet to string
    if os.getenv("ENABLE_OUTBOUND_MESSAGING") != "true" or _whatsapp is None:
        return {"error": "outbound_disabled"}
    if not re.fullmatch(r"\+[1-9]\d{7,14}", phone):
        return {"error": "invalid_phone"}
    try:
        response = _whatsapp.send(
            message=message,
            to=[phone],
        )
        logger.info("WhatsApp submitted")
        return response
    except Exception as exc:
        logger.error("WhatsApp failed")
        return {"error": "provider_failed"}


# ── Weekly WhatsApp blast ────────────────────────────────────────────────────

def run_weekly_whatsapp_blast(prices: dict) -> list[dict]:
    """
    Sends personalised WhatsApp digests to all active subscribers every Monday.
    Each subscriber gets messages for their subscribed categories:
      - Food  → all plans
      - Fuel  → pro / biz only
      - Cement → pro / biz only
    """
    subscribers = get_active_subscribers()
    if not subscribers:
        logger.warning("No active subscribers — WhatsApp blast skipped")
        return []

    results = []
    for sub in subscribers:
        phone    = sub.get("phone", "")
        name     = sub.get("name", "")
        district = sub.get("district", "Western Area") or "Western Area"
        plan     = sub.get("plan", "free")
        cats_raw = str(sub.get("categories", "food"))
        cats     = [c.strip() for c in cats_raw.split(",")]

        if not phone:
            continue

        # Food — all plans
        if "food" in cats or not cats:
            msg  = format_whatsapp_food(name, district, prices, plan)
            resp = send_whatsapp_msg(phone, msg)
            results.append({
                "phone": phone, "category": "food",
                "status": "success" if "error" not in resp else "failed",
            })

        # Fuel — pro/biz only
        if "fuel" in cats and plan in ("pro", "biz"):
            msg  = format_whatsapp_fuel(name, district, prices)
            resp = send_whatsapp_msg(phone, msg)
            results.append({
                "phone": phone, "category": "fuel",
                "status": "success" if "error" not in resp else "failed",
            })

        # Cement — pro/biz only
        if "cement" in cats and plan in ("pro", "biz"):
            msg  = format_whatsapp_cement(name, district, prices)
            resp = send_whatsapp_msg(phone, msg)
            results.append({
                "phone": phone, "category": "cement",
                "status": "success" if "error" not in resp else "failed",
            })

    _log_results(results)
    sent   = sum(1 for r in results if r["status"] == "success")
    failed = sum(1 for r in results if r["status"] == "failed")
    logger.info("WhatsApp blast complete: %d sent, %d failed", sent, failed)
    return results


# ── Logging ──────────────────────────────────────────────────────────────────

def _log_results(results: list[dict]) -> None:
    """Log aggregate counts only (no phone numbers, message bodies or provider payloads)."""
    logger.info("Send batch: %d accepted, %d failed",
                sum(r.get("status") == "success" for r in results),
                sum(r.get("status") == "failed" for r in results))
