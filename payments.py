"""
SaloneMarket – Orange Money payment webhook

Orange Money sends a POST to ORANGE_NOTIF_URL when a payment is confirmed.
This module validates the notification and activates the subscriber.

Orange Money WebPay notification payload (Sierra Leone):
{
  "status": "SUCCESS" | "FAILED" | "PENDING",
  "txnId": "...",
  "amount": 5000,
  "currency": "SLE",
  "subscriberMsisdn": "23276XXXXXXX",
  "orderId": "SALONE-23276XXXXXXX-20240428",
  "message": "..."
}

orderId format: SALONE-{phone_without_plus}-{YYYYMMDD}
This lets us identify which subscriber to activate without a database lookup.
"""

import hashlib
import hmac
import logging
import re
import os
from datetime import date, timedelta

from config import (
    ASSOCIATION_FEE_NLE, ORANGE_CLIENT_SECRET,
    ORANGE_CURRENCY, SUBSCRIPTION_FEE_NLE,
)
from sheets import set_paid_until
from sms import format_payment_confirmation_sms, send_sms

logger = logging.getLogger(__name__)


# ── Payment initiation (called from USSD or web) ──────────────────────────────

def build_orange_payment_url(phone: str, amount_nle: int, plan: str = "individual") -> dict:
    """
    Returns the data needed to initiate an Orange Money Web Payment.
    The caller (USSD flow or web frontend) uses this to redirect/prompt the user.

    In production you POST this to:
        https://api.orange.com/orange-money-webpay/sl/v1/webpayment
    with your Bearer token in the Authorization header.

    Returns:
        {
          "order_id": "SALONE-23276XXXXXXX-20240428",
          "amount": 5000,
          "currency": "SLE",
          "return_url": "...",
          "notif_url": "...",
          "cancel_url": "...",
          "lang": "en",
          "reference": "SaloneMarket monthly subscription"
        }
    """
    from config import ORANGE_NOTIF_URL
    clean_phone = phone.lstrip("+")
    order_id = f"SALONE-{clean_phone}-{date.today().strftime('%Y%m%d')}"

    return {
        "merchant_key": __import__("config").ORANGE_MERCHANT_KEY,
        "order_id":     order_id,
        "amount":       amount_nle,
        "currency":     ORANGE_CURRENCY,
        "return_url":   "https://salonemarket.sl/payment/success",
        "cancel_url":   "https://salonemarket.sl/payment/cancel",
        "notif_url":    ORANGE_NOTIF_URL,
        "lang":         "en",
        "reference":    f"SaloneMarket {plan} subscription",
    }


# ── Webhook handler ───────────────────────────────────────────────────────────

def handle_orange_webhook(payload: dict, raw_body: bytes, signature: str) -> dict:
    """
    Called by the Flask route when Orange Money POSTs a payment notification.

    Args:
        payload:   Parsed JSON body
        raw_body:  Raw bytes (for HMAC verification)
        signature: X-Orange-Signature header value

    Returns:
        {"status": "ok"} or {"status": "error", "reason": "..."}
    """
    if not _verify_signature(raw_body, signature):
        return {"status": "error", "reason": "invalid_signature"}
    if not isinstance(payload, dict):
        return {"status": "error", "reason": "invalid_payload"}
    # Never activate or acknowledge a payment without a verified merchant
    # contract, persisted order, transaction ledger and reconciliation.
    return {"status": "error", "reason": "payments_disabled"}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _verify_signature(raw_body: bytes, signature: str) -> bool:
    """HMAC-SHA256 verification using ORANGE_CLIENT_SECRET as the key."""
    if not ORANGE_CLIENT_SECRET or not signature:
        return False
    expected = hmac.new(
        ORANGE_CLIENT_SECRET.encode(),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def _plan_from_amount(amount_nle: int) -> tuple[str, int]:
    """Returns (plan_name, months) based on payment amount."""
    if amount_nle < SUBSCRIPTION_FEE_NLE:
        raise ValueError("payment below minimum")
    if amount_nle == ASSOCIATION_FEE_NLE:
        return ("association", 1)
    elif amount_nle >= SUBSCRIPTION_FEE_NLE * 12:
        return ("individual_annual", 12)
    elif amount_nle >= SUBSCRIPTION_FEE_NLE * 3:
        return ("individual_quarterly", 3)
    else:
        return ("individual", 1)


def _get_name(phone: str) -> str:
    """Quick lookup of subscriber name for the confirmation SMS."""
    try:
        from sheets import get_all_subscribers
        for sub in get_all_subscribers():
            if sub.get("phone") == phone:
                return sub.get("name", "Farmer").split()[0]
    except Exception:
        pass
    return "Farmer"
