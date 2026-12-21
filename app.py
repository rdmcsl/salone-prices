"""
SaloneMarket – Flask application entry point

Routes:
  POST /ussd                        Africa's Talking USSD callback
  POST /webhooks/orange-money       Orange Money payment webhook
  POST /webhooks/sms-delivery       SMS delivery report callback
  POST /webhooks/whatsapp-incoming  Inbound WhatsApp messages
  GET  /health                      Uptime check
  GET  /admin                       Admin dashboard (HTML)
  GET  /admin/subscribers           List all subscribers (JSON)
  GET  /admin/prices                Latest prices (JSON)
  GET  /admin/whatsapp-preview      Preview WhatsApp messages (JSON)
  POST /admin/trigger-blast         Manual SMS blast
  POST /admin/trigger-whatsapp-blast Manual WhatsApp blast
"""

import logging
import os
import hmac
import re

from flask import Flask, jsonify, request, send_from_directory, redirect, url_for
from dotenv import load_dotenv
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s – %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
from pricewatch.web import configure as configure_pricewatch
configure_pricewatch(app)


# ── Auth helper ───────────────────────────────────────────────────────────────

def _secret_ok(env_name: str, header: str) -> bool:
    expected = os.getenv(env_name, "")
    provided = request.headers.get(header, "")
    return bool(expected and provided and hmac.compare_digest(expected.encode(), provided.encode()))


def _admin_key_ok() -> bool:
    return _secret_ok("ADMIN_API_KEY", "X-Admin-Key")


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if request.path.startswith("/admin") or request.path.startswith("/webhooks"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/")
def public_home():
    return redirect(url_for("watch.home"))

@app.route("/signup.html")
@app.route("/signup", methods=["GET"])
def signup_page():
    return send_from_directory("templates", "signup.html")


@app.route("/signup", methods=["POST"])
def signup():
    # Public registration must establish phone ownership and consent first.
    return jsonify(status="error", reason="Web signup is not yet enabled; use the verified USSD channel."), 503


@app.route("/rdmc_logo.png")
def logo():
    return send_from_directory("templates", "rdmc_logo.png")


def _callback_ok():
    return _secret_ok("CALLBACK_API_KEY", "X-Callback-Key")



# ── Public routes ─────────────────────────────────────────────────────────────

@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "SaloneMarket"})


@app.route("/ussd", methods=["POST"])
def ussd_callback():
    if not _callback_ok():
        return jsonify(status="error", reason="unauthorized"), 401
    from ussd import handle_ussd
    session_id   = request.form.get("sessionId", "")
    phone_number = request.form.get("phoneNumber", "")
    text         = request.form.get("text", "")
    service_code = request.form.get("serviceCode", "")
    response_text = handle_ussd(session_id, phone_number, text, service_code)
    logger.info("USSD response generated")
    return response_text, 200, {"Content-Type": "text/plain"}


@app.route("/webhooks/orange-money", methods=["POST"])
def orange_money_webhook():
    from payments import handle_orange_webhook
    raw_body  = request.get_data()
    signature = request.headers.get("X-Orange-Signature", "")
    payload   = request.get_json(silent=True) or {}
    result    = handle_orange_webhook(payload, raw_body, signature)
    return jsonify(result), (200 if result.get("status") == "ok" else 503 if result.get("reason") == "payments_disabled" else 400)


@app.route("/webhooks/sms-delivery", methods=["POST"])
def sms_delivery_report():
    if not _callback_ok():
        return jsonify(status="error", reason="unauthorized"), 401
    data = request.get_json(silent=True) or request.form.to_dict()
    logger.info("SMS delivery callback received")
    return jsonify({"status": "received"}), 200


@app.route("/webhooks/whatsapp-incoming", methods=["POST"])
def whatsapp_incoming():
    if not _callback_ok():
        return jsonify(status="error", reason="unauthorized"), 401
    data  = request.get_json(silent=True) or request.form.to_dict()
    if not isinstance(data, dict):
        return jsonify(status="error", reason="invalid_payload"), 400
    phone = data.get("from", data.get("phoneNumber", ""))
    text = data.get("text", "")
    if not isinstance(text, str):
        return jsonify(status="error", reason="invalid_payload"), 400
    text = text.strip().upper()
    logger.info("Inbound WhatsApp callback received")

    if not isinstance(phone, str) or not re.fullmatch(r"\+[1-9]\d{7,14}", phone):
        return jsonify(status="error", reason="invalid_phone"), 400
    if text in ("STOP", "UNSUBSCRIBE"):
        from sheets import unsubscribe
        if not unsubscribe(phone):
            return jsonify(status="error", reason="unsubscribe_failed"), 503

    return jsonify({"status": "ok"}), 200


# ── Admin routes ──────────────────────────────────────────────────────────────

@app.route("/admin")
def admin_dashboard():
    """Serve the admin HTML page."""
    import os
    html_path = os.path.join(app.root_path, "templates", "admin.html")
    if os.path.exists(html_path):
        with open(html_path, encoding="utf-8") as f:
            return f.read(), 200, {"Content-Type": "text/html"}
    return "<h1>SaloneMarket Admin</h1><p>admin.html not found in templates/</p>", 200


@app.route("/admin/subscribers")
def admin_subscribers():
    if not _admin_key_ok():
        return jsonify({"status": "error", "reason": "unauthorized"}), 401
    from sheets import get_all_subscribers
    subs = get_all_subscribers()
    return jsonify({"count": len(subs)})


@app.route("/admin/prices")
def admin_prices():
    if not _admin_key_ok():
        return jsonify({"status": "error", "reason": "unauthorized"}), 401
    from sheets import get_latest_prices
    prices = get_latest_prices()
    return jsonify(prices)


@app.route("/admin/whatsapp-preview")
def admin_whatsapp_preview():
    """
    Returns sample WhatsApp messages for each category so you can
    verify formatting before the Monday blast.
    Query params:
      ?district=Western Area   (default: Western Area)
      ?name=Aminata            (default: Test User)
      ?plan=pro                (default: free)
    """
    if not _admin_key_ok():
        return jsonify({"status": "error", "reason": "unauthorized"}), 401

    district = request.args.get("district", "Western Area")
    name     = request.args.get("name",     "Aminata")
    plan     = request.args.get("plan",     "free")

    try:
        from sheets import get_latest_prices
        from sms import format_whatsapp_food, format_whatsapp_fuel, format_whatsapp_cement

        prices = get_latest_prices()
        # Always have cement prices available even before Sheet is seeded
        merged = prices

        return jsonify({
            "status":   "ok",
            "district": district,
            "plan":     plan,
            "messages": {
                "food":   format_whatsapp_food(name, district, merged, plan),
                "fuel":   format_whatsapp_fuel(name, district, merged),
                "cement": format_whatsapp_cement(name, district, merged),
            },
        })

    except Exception as exc:
        logger.error("whatsapp-preview failed")
        return jsonify({"status": "error", "reason": "operation_failed"}), 500


@app.route("/admin/trigger-blast", methods=["POST"])
def admin_trigger_blast():
    """Manually fires the weekly SMS blast."""
    if not _admin_key_ok():
        return jsonify({"status": "error", "reason": "unauthorized"}), 401
    if os.getenv("ENABLE_PRICE_ALERTS") != "true":
        return jsonify(status="error", reason="price_alerts_disabled"), 503
    try:
        from sheets import get_latest_prices
        from sms import run_weekly_blast
        prices  = get_latest_prices()
        results = run_weekly_blast(prices)
        sent    = sum(1 for r in results if r.get("status") == "success")
        failed  = sum(1 for r in results if r.get("status") == "failed")
        return jsonify({"status": "ok", "sent": sent, "failed": failed, "total": len(results)})
    except Exception as exc:
        logger.error("trigger-blast failed")
        return jsonify({"status": "error", "reason": "operation_failed"}), 500


@app.route("/admin/trigger-whatsapp-blast", methods=["POST"])
def admin_trigger_whatsapp_blast():
    """Manually fires the weekly WhatsApp blast."""
    if not _admin_key_ok():
        return jsonify({"status": "error", "reason": "unauthorized"}), 401
    if os.getenv("ENABLE_PRICE_ALERTS") != "true":
        return jsonify(status="error", reason="price_alerts_disabled"), 503
    try:
        from sheets import get_latest_prices
        from sms import run_weekly_whatsapp_blast
        prices = get_latest_prices()
        merged = prices
        results = run_weekly_whatsapp_blast(merged)
        sent    = sum(1 for r in results if r.get("status") == "success")
        failed  = sum(1 for r in results if r.get("status") == "failed")
        return jsonify({"status": "ok", "sent": sent, "failed": failed, "total": len(results)})
    except Exception as exc:
        logger.error("trigger-whatsapp-blast failed")
        return jsonify({"status": "error", "reason": "operation_failed"}), 500


@app.route("/admin/test-sms", methods=["POST"])
def admin_test_sms():
    """Send a single test SMS to a specified number and return raw AT response."""
    if not _admin_key_ok():
        return jsonify({"status": "error", "reason": "unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    phone = data.get("phone", "") if isinstance(data, dict) else ""
    if not isinstance(phone, str) or not re.fullmatch(r"\+[1-9]\d{7,14}", phone):
        return jsonify({"status": "error", "reason": "valid E.164 phone required"}), 400
    try:
        from sms import send_sms
        resp = send_sms(phone, "SaloneMarket test message. Reply STOP to unsubscribe.")
        return jsonify({"status": "error" if "error" in resp else "ok"}), (502 if "error" in resp else 200)
    except Exception as exc:
        return jsonify({"status": "error", "reason": "operation_failed"}), 500


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
