"""Focused security checks for MigrateMate's web and API surface."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.api import app
from app.security import (
    create_jwt,
    hash_password,
    sanitize_filename,
    validate_json_upload,
    verify_password,
    verify_razorpay_webhook,
    verify_stripe_webhook,
)


def test_security_headers_and_admin_interception() -> None:
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "Strict-Transport-Security" in response.headers
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert "Referrer-Policy" in response.headers
    assert "Permissions-Policy" in response.headers

    denied = client.get("/admin/users")
    assert denied.status_code == 401


def test_admin_route_accepts_admin_and_rejects_user(monkeypatch) -> None:
    user_token = create_jwt("user@example.com", role="user")
    admin_token = create_jwt("admin@example.com", role="admin")
    client = TestClient(app)

    denied = client.get("/admin/users", headers={"Authorization": f"Bearer {user_token}"})
    assert denied.status_code == 403

    allowed = client.get("/admin/users", headers={"Authorization": f"Bearer {admin_token}"})
    assert allowed.status_code in {200, 404}


def test_cors_origin_verification(monkeypatch) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://app.example.com")
    client = TestClient(app)

    blocked = client.get("/health", headers={"Origin": "https://evil.example"})
    assert blocked.status_code == 403


def test_jwt_password_and_filename_guards() -> None:
    token = create_jwt("service@example.com", role="super_admin")
    assert token.count(".") == 2

    password_hash = hash_password("A-StrongPass123!")
    assert password_hash.startswith("$2")
    assert verify_password("A-StrongPass123!", password_hash)
    assert sanitize_filename("../../bad file.json") == "badfile.json"


def test_json_upload_validation_and_honeypot() -> None:
    from app.security import reject_honeypot
    from fastapi import HTTPException

    assert validate_json_upload("pipeline.json", b'{"name":"test"}') == b'{"name":"test"}'
    with pytest.raises(HTTPException):
        reject_honeypot({"honeypot": "bot-filled-field"})


def test_webhook_signature_verification() -> None:
    body = b'{"event":"payment.captured"}'
    razorpay_secret = "razorpay-test-secret"
    import hashlib
    import hmac

    razorpay_signature = hmac.new(razorpay_secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_razorpay_webhook(body, razorpay_signature, razorpay_secret)

    stripe_secret = "whsec_test"
    timestamp = str(int(__import__("time").time()))
    signed = f"{timestamp}.".encode() + body
    stripe_signature = hmac.new(stripe_secret.encode(), signed, hashlib.sha256).hexdigest()
    header = f"t={timestamp},v1={stripe_signature}"
    assert verify_stripe_webhook(body, header, stripe_secret)
