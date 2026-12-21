import hashlib
import hmac
from datetime import date, timedelta
from unittest.mock import Mock, patch

import app
import payments
import price_fetcher
import sheets
import sms
import ussd


def test_no_default_admin(monkeypatch):
    monkeypatch.delenv("ADMIN_API_KEY", raising=False)
    client = app.app.test_client()
    assert client.get("/admin/subscribers", headers={"X-Admin-Key": "saloneprices2024"}).status_code == 401
    assert client.get("/admin/subscribers").status_code == 401


def test_admin_header_only_and_count_only(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "test-only-key")
    client = app.app.test_client()
    assert client.get("/admin/subscribers?key=test-only-key").status_code == 401
    with patch("sheets.get_all_subscribers", return_value=[{"phone": "+23276000000"}]):
        response = client.get("/admin/subscribers", headers={"X-Admin-Key": "test-only-key"})
        assert response.json == {"count": 1}
        assert response.headers["Cache-Control"] == "no-store"


def test_callbacks_fail_closed(monkeypatch):
    monkeypatch.delenv("CALLBACK_API_KEY", raising=False)
    client = app.app.test_client()
    for path in ("/ussd", "/webhooks/whatsapp-incoming", "/webhooks/sms-delivery"):
        assert client.post(path).status_code == 401


def test_callback_requires_correct_header(monkeypatch):
    monkeypatch.setenv("CALLBACK_API_KEY", "callback-test")
    client = app.app.test_client()
    with patch("ussd.handle_ussd", return_value="CON test") as handle:
        assert client.post("/ussd", headers={"X-Callback-Key": "bad"}).status_code == 401
        assert not handle.called
        assert client.post("/ussd", headers={"X-Callback-Key": "callback-test"}).status_code == 200
        assert handle.called


def test_payment_signature_and_disabled_activation(monkeypatch):
    monkeypatch.setattr(payments, "ORANGE_CLIENT_SECRET", "")
    assert not payments._verify_signature(b"{}", "")
    monkeypatch.setattr(payments, "ORANGE_CLIENT_SECRET", "test-secret")
    sig = hmac.new(b"test-secret", b"{}", hashlib.sha256).hexdigest()
    assert payments._verify_signature(b"{}", sig)
    assert not payments._verify_signature(b'{"tampered":1}', sig)
    with patch("payments.set_paid_until") as activate:
        response = app.app.test_client().post("/webhooks/orange-money", data=b"{}", content_type="application/json", headers={"X-Orange-Signature": sig})
        assert response.status_code == 503
        assert not activate.called


def test_bulk_and_test_sms_disabled(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "test-key")
    monkeypatch.delenv("ENABLE_PRICE_ALERTS", raising=False)
    monkeypatch.delenv("ENABLE_OUTBOUND_MESSAGING", raising=False)
    client = app.app.test_client()
    headers = {"X-Admin-Key": "test-key"}
    assert client.post("/admin/trigger-blast", headers=headers).status_code == 503
    assert client.post("/admin/trigger-whatsapp-blast", headers=headers).status_code == 503
    assert client.get("/admin/test-sms", headers=headers).status_code == 405
    with patch("sms._send_via_twilio") as send:
        assert "error" in sms.send_sms("+15555550123", "test")
        assert not send.called


def test_signup_truthful_and_health():
    client = app.app.test_client()
    assert client.get("/health").status_code == 200
    assert client.get("/signup").status_code == 200
    assert client.post("/signup", json={}).status_code == 503


def test_currency_explicit():
    assert price_fetcher._convert_to_nle(5000, "SLL") == 5
    assert price_fetcher._convert_to_nle(5, "SLE") == 5
    import pytest
    for currency in ("USD", "", "OTHER"):
        with pytest.raises(ValueError):
            price_fetcher._convert_to_nle(5, currency)
    assert price_fetcher._map_market("Kailahun") == "kailahun"


def test_expired_subscribers_excluded():
    ws = Mock()
    ws.get_all_records.return_value = [
        {"phone": "23276000000", "status": "active", "paid_until": (date.today()-timedelta(days=1)).isoformat()},
        {"phone": "23276000001", "status": "active", "paid_until": (date.today()+timedelta(days=1)).isoformat()},
        {"phone": "23276000002", "status": "trial", "joined_date": (date.today()-timedelta(days=40)).isoformat()},
    ]
    with patch("sheets._open_subscribers_sheet", return_value=ws):
        assert [r["phone"] for r in sheets.get_active_subscribers()] == ["+23276000001"]


def test_ussd_finish_signal():
    with patch("ussd.add_subscriber", return_value=True) as add, patch("ussd.send_sms"):
        response = ussd.handle_ussd("s", "+23276000001", "1*Test*1*1*0", "*384*4321#")
        assert response.startswith("END")
        assert add.call_count == 1
        assert add.call_args.kwargs["crops"] == ["rice"]


def test_legacy_writes_disabled():
    import ministry_prices
    assert price_fetcher.update_sheet_with_wfp_prices({}) is False
    assert ministry_prices.update_cement_and_fuel_in_sheet() is False
    assert sms._px({"rice":{"Freetown": 100}}, "rice", "Bo") == "—"
