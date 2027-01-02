"""Weekly field survey rules and privacy-preserving Sierra Leone phone aliases."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import hashlib
import hmac
import os
import re

CITY_DISTRICTS = {"bo": "bo", "freetown": "western-urban", "kenema": "kenema", "makeni": "bombali", "koidu": "kono"}
SITE_TYPES = ("market", "station", "shop")
STAFF_PREFIX = "field-"


def normalize_phone(value):
    """Sierra Leone registered numbers: +232, 00232, or local 0 + eight digits."""
    s = str(value or "").strip()
    if not re.fullmatch(r"[+0-9 ()-]{8,32}", s):
        raise ValueError("Enter a Sierra Leone telephone number")
    s = re.sub(r"[ ()-]", "", s)
    if s.startswith("00232"):
        s = "+" + s[2:]
    elif re.fullmatch(r"0[0-9]{8}", s):
        s = "+232" + s[1:]
    elif re.fullmatch(r"232[0-9]{8}", s):
        s = "+" + s
    if not re.fullmatch(r"\+232[1-9][0-9]{7}", s):
        raise ValueError("Enter a valid Sierra Leone number")
    return s


def phone_alias(phone, key=None):
    secret = key if key is not None else os.environ.get("PRICEWATCH_STAFF_PHONE_KEY", "")
    if len(secret) < 32:
        raise ValueError("Staff phone key must be configured")
    return STAFF_PREFIX + hmac.new(secret.encode(), normalize_phone(phone).encode(), hashlib.sha256).hexdigest()[:40]


def login_id(raw):
    """Keep established usernames working; phone numbers map to opaque staff IDs."""
    try:
        phone = normalize_phone(raw)
    except ValueError:
        from .portal_accounts import username
        return username(raw)
    return phone_alias(phone)


def staff(user):
    return bool(re.fullmatch(r"field-[0-9a-f]{40}", str(user)))


def site_city(market):
    for city in CITY_DISTRICTS:
        if re.fullmatch(city + r"-site-[a-z0-9][a-z0-9-]{0,49}", str(market)):
            return city
    return None


def site_code(city, slug):
    if city not in CITY_DISTRICTS or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", slug):
        raise ValueError("Invalid city or site identifier")
    return city + "-site-" + slug


def today_sl():
    return datetime.now(ZoneInfo("Africa/Freetown")).date()


def latest_sunday(today):
    return today - timedelta(days=(today.weekday()+1) % 7)


def validate_field_quote(user, market, observed_on, price_type, *, manual_admin=False):
    if staff(user) and not site_city(market):
        raise ValueError("Staff must use an assigned named survey site")
    if site_city(market) and (price_type != "retail" or (observed_on.weekday() != 6 and (not manual_admin or staff(user)))):
        raise ValueError("Named survey sites require retail observations; only authorized manual administrators may enter non-Sunday dates")

