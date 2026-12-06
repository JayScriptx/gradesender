import base64
import email as stdlib_email
import importlib
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from cryptography.fernet import Fernet

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import csv_utils  # noqa: E402
import gmail_service  # noqa: E402


# ===== csv_utils tests =====

def test_parse_sample_grades_csv():
    sample = (ROOT_DIR / "sample_grades.csv").read_bytes()
    rows, extra_cols = csv_utils.parse_and_validate_csv(sample)

    assert [c["key"] for c in extra_cols] == ["score", "grade"]
    assert len(rows) == 6
    valid = [r for r in rows if r["valid_email"]]
    invalid = [r for r in rows if not r["valid_email"]]
    assert len(valid) == 3
    assert len(invalid) == 3
    assert any("comma" in (r["reason"] or "").lower() for r in invalid)
    assert any("space" in (r["reason"] or "").lower() for r in invalid)


def test_parse_aliases_extra_columns_and_blank_rows():
    raw = (
        "Gmail,Student Name,Quiz 1,2nd Quarter (%),Score,Score!\n"
        "alice@example.com,Alice,10,95,88,A\n"
        ",,,,,\n"
        "bob@example.com,Bob,8,82,75,B\n"
    ).encode("utf-8")

    rows, extra_cols = csv_utils.parse_and_validate_csv(raw)
    assert [c["key"] for c in extra_cols] == [
        "quiz_1",
        "col_2nd_quarter",
        "score",
        "score_2",
    ]
    assert len(rows) == 2
    assert rows[0]["row_number"] == 1
    assert rows[1]["row_number"] == 3
    assert rows[0]["extra"]["col_2nd_quarter"] == "95"
    assert rows[0]["extra"]["score_2"] == "A"


def test_parse_header_only_and_missing_columns():
    with pytest.raises(csv_utils.CsvValidationError):
        csv_utils.parse_and_validate_csv(b"email,name,score\n")

    with pytest.raises(csv_utils.CsvValidationError):
        csv_utils.parse_and_validate_csv(b"email,score\na@b.com,90\n")


@pytest.mark.parametrize(
    "addr,expected",
    [
        ("student@school.edu", True),
        ("first.last+tag@sub.domain.com", True),
        ("", False),
        ("juan,delacruz@gmail.com", False),
        ("ana garcia@gmail.com", False),
        ("no-at-sign.com", False),
        ("a@b@c.com", False),
        ("user@localhost", False),
        ("user@.gmail.com", False),
        ("user@gmail.com.", False),
        ("user..name@gmail.com", False),
    ],
)
def test_validate_email_rules(addr, expected):
    valid, reason = csv_utils.validate_email(addr)
    assert valid is expected
    assert (reason is None) is expected


# ===== gmail_service tests =====

def test_render_template_safe_and_resilient():
    values = {"name": "Juan", "score": "92"}
    out = gmail_service.render_template(
        "Hi {name}, score={score}, missing={remarks}, literal={} {bad%} {name.__class__}",
        values,
    )
    assert out == "Hi Juan, score=92, missing={remarks}, literal={} {bad%} {name.__class__}"


def test_build_grade_email_strips_header_newlines_and_encodes_utf8():
    payload = gmail_service.build_grade_email(
        to_email="maria@example.com\r\nBcc: attacker@evil.com",
        format_values={"name": "María José", "remarks": "Excelente ✓"},
        subject_template="Grades for {name}\r\nInjected: yes",
        body_template="Hola {name}: {remarks}",
    )
    raw_bytes = base64.urlsafe_b64decode(payload["raw"])
    msg = stdlib_email.message_from_bytes(raw_bytes)
    assert "\n" not in msg["to"] and "\r" not in msg["to"]
    assert "\n" not in msg["subject"] and "\r" not in msg["subject"]
    body = msg.get_payload(decode=True).decode("utf-8")
    assert "María José" in body
    assert "Excelente ✓" in body


def test_send_email_reuses_provided_service(monkeypatch):
    def fail_build(*args, **kwargs):
        raise AssertionError("build_gmail_service should not be called when service is passed")

    monkeypatch.setattr(gmail_service, "build_gmail_service", fail_build)
    mock_service = MagicMock()
    gmail_service.send_email(
        creds=MagicMock(),
        to_email="student@example.com",
        format_values={"name": "Student"},
        subject_template="Hi {name}",
        body_template="Hello {name}",
        service=mock_service,
    )
    mock_service.users().messages().send.assert_called_once()


# ===== config & crypto_utils tests =====

def test_crypto_roundtrip_and_missing_key(monkeypatch):
    import config
    import crypto_utils

    monkeypatch.setattr(crypto_utils, "_fernet", None)
    monkeypatch.setattr(config, "TOKEN_ENCRYPTION_KEY", "")
    with pytest.raises(RuntimeError):
        crypto_utils.encrypt("secret")

    key = Fernet.generate_key().decode()
    monkeypatch.setattr(crypto_utils, "_fernet", None)
    monkeypatch.setattr(config, "TOKEN_ENCRYPTION_KEY", key)
    token = crypto_utils.encrypt("my-refresh-token")
    assert token != "my-refresh-token"
    assert crypto_utils.decrypt(token) == "my-refresh-token"


def test_config_rejects_missing_session_secret_outside_localhost(monkeypatch):
    import config

    monkeypatch.setenv("BACKEND_BASE_URL", "https://gradesender.example.com")
    monkeypatch.setenv("SESSION_SECRET_KEY", "")
    try:
        with pytest.raises(RuntimeError):
            importlib.reload(config)
    finally:
        monkeypatch.setenv("BACKEND_BASE_URL", "http://localhost:8000")
        monkeypatch.setenv("SESSION_SECRET_KEY", "test-session-secret")
        importlib.reload(config)


# ===== API integration tests (run when full backend deps are installed) =====

def _load_app_for_test(tmp_path: Path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("sqlalchemy")
    pytest.importorskip("authlib")
    from fastapi.testclient import TestClient

    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("SESSION_SECRET_KEY", "test-secret-key-for-pytest")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("BACKEND_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("FRONTEND_BASE_URL", "http://localhost:8000")

    def _import_or_reload(name: str):
        if name in sys.modules:
            return importlib.reload(sys.modules[name])
        return importlib.import_module(name)

    _import_or_reload("config")
    crypto_utils = _import_or_reload("crypto_utils")
    crypto_utils._fernet = None
    database = _import_or_reload("database")
    models = _import_or_reload("models")
    _import_or_reload("auth")
    main = _import_or_reload("main")

    return main, models, database, crypto_utils, TestClient(main.app)


def test_upload_send_double_submit_and_credit_refunds(tmp_path, monkeypatch):
    main, models, database, crypto_utils, client = _load_app_for_test(tmp_path, monkeypatch)

    db = database.SessionLocal()
    user = models.User(
        email="teacher@example.com",
        name="Prof. Test",
        encrypted_refresh_token=crypto_utils.encrypt("fake-refresh"),
        credits=5,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    user_id = user.id
    db.close()

    def _override_user():
        s = database.SessionLocal()
        try:
            yield s.query(models.User).filter(models.User.id == user_id).first()
        finally:
            s.close()

    main.app.dependency_overrides[main.get_current_user] = _override_user

    csv_bytes = (
        b"email,name,score\n"
        b"ok1@example.com,One,90\n"
        b"ok2@example.com,Two,85\n"
        b"bad,email@example.com,Three,70\n"
    )
    res = client.post("/api/upload-csv", files={"file": ("roster.csv", csv_bytes, "text/csv")})
    assert res.status_code == 200
    preview = res.json()
    assert preview["valid_rows"] == 2
    assert preview["invalid_rows"] == 1
    assert preview["enough_credits"] is True

    monkeypatch.setattr(main.gmail_service, "build_credentials", lambda rt: object())
    monkeypatch.setattr(main.gmail_service, "build_gmail_service", lambda creds: object())
    monkeypatch.setattr(main.time, "sleep", lambda _: None)

    def fake_send_email(*, to_email, **kwargs):
        if to_email == "ok2@example.com":
            raise RuntimeError("Simulated API error")

    monkeypatch.setattr(main.gmail_service, "send_email", fake_send_email)

    send_res = client.post("/api/send", json={"upload_token": preview["upload_token"]})
    assert send_res.status_code == 200
    data = send_res.json()
    assert data["sent_count"] == 1
    assert data["failed_count"] == 1
    assert data["invalid_email_count"] == 1
    assert data["credits_remaining"] == 4  # started with 5, 1 sent -> 4 left

    # Re-submitting the same upload_token must fail (double-send prevention)
    dup_res = client.post("/api/send", json={"upload_token": preview["upload_token"]})
    assert dup_res.status_code == 400

    jobs_res = client.get("/api/jobs")
    assert jobs_res.status_code == 200
    jobs = jobs_res.json()
    assert len(jobs) == 1
    assert jobs[0]["status"] == "completed"
    assert jobs[0]["completed_at"] is not None


def test_upload_rejects_oversized_file(tmp_path, monkeypatch):
    main, models, database, crypto_utils, client = _load_app_for_test(tmp_path, monkeypatch)

    db = database.SessionLocal()
    user = models.User(email="t@example.com", credits=10)
    db.add(user)
    db.commit()
    db.refresh(user)
    user_id = user.id
    db.close()

    def _override_user():
        s = database.SessionLocal()
        try:
            yield s.query(models.User).filter(models.User.id == user_id).first()
        finally:
            s.close()

    main.app.dependency_overrides[main.get_current_user] = _override_user
    monkeypatch.setattr(main.config, "MAX_CSV_BYTES", 32)

    res = client.post("/api/upload-csv", files={"file": ("big.csv", b"email,name\n" + b"a@b.com,x\n" * 5, "text/csv")})
    assert res.status_code == 413


def test_insufficient_credits_and_credential_failure_refunds(tmp_path, monkeypatch):
    main, models, database, crypto_utils, client = _load_app_for_test(tmp_path, monkeypatch)

    db = database.SessionLocal()
    user = models.User(
        email="t2@example.com",
        encrypted_refresh_token=crypto_utils.encrypt("fake-refresh"),
        credits=1,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    user_id = user.id
    db.close()

    def _override_user():
        s = database.SessionLocal()
        try:
            yield s.query(models.User).filter(models.User.id == user_id).first()
        finally:
            s.close()

    main.app.dependency_overrides[main.get_current_user] = _override_user

    csv_bytes = b"email,name,score\na@example.com,A,90\nb@example.com,B,80\n"
    preview = client.post("/api/upload-csv", files={"file": ("r.csv", csv_bytes, "text/csv")}).json()
    assert preview["enough_credits"] is False

    res_402 = client.post("/api/send", json={"upload_token": preview["upload_token"]})
    assert res_402.status_code == 402

    # Top up credits and simulate revoked OAuth credentials -> should fail cleanly and refund all credits
    db = database.SessionLocal()
    db.query(models.User).filter(models.User.id == user_id).update({models.User.credits: 2})
    db.commit()
    db.close()

    monkeypatch.setattr(main.gmail_service, "build_credentials", lambda rt: (_ for _ in ()).throw(RuntimeError("revoked")))
    res_400 = client.post("/api/send", json={"upload_token": preview["upload_token"]})
    assert res_400.status_code == 400

    me_res = client.get("/api/me")
    assert me_res.json()["credits"] == 2
    jobs = client.get("/api/jobs").json()
    assert jobs[0]["status"] == "failed"
    assert jobs[0]["completed_at"] is not None


def test_database_url_normalization_for_postgres(tmp_path, monkeypatch):
    pytest.importorskip("sqlalchemy")
    pytest.importorskip("psycopg2")

    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@localhost:5432/neondb?sslmode=require")
    import config
    import database

    importlib.reload(config)
    importlib.reload(database)
    try:
        assert database.DATABASE_URL == "postgresql://user:pass@localhost:5432/neondb?sslmode=require"
        assert database.engine.pool._pre_ping is True
    finally:
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'restore.db'}")
        importlib.reload(config)
        importlib.reload(database)


def test_pricing_purchase_admin_approval_qr_and_history(tmp_path, monkeypatch):
    main, models, database, crypto_utils, client = _load_app_for_test(tmp_path, monkeypatch)

    db = database.SessionLocal()
    user = models.User(
        email="teacher@example.com",
        name="Teacher One",
        encrypted_refresh_token=crypto_utils.encrypt("fake-refresh"),
        credits=10,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    user_id = user.id
    db.close()

    def _override_user():
        s = database.SessionLocal()
        try:
            yield s.query(models.User).filter(models.User.id == user_id).first()
        finally:
            s.close()

    main.app.dependency_overrides[main.get_current_user] = _override_user

    # /admin page loads and admin API requires passcode
    assert client.get("/admin").status_code == 200
    assert client.get("/api/admin/dashboard").status_code == 401
    assert client.post("/api/admin/login", json={"passcode": "00000"}).status_code == 401
    assert client.post("/api/admin/login", json={"passcode": "14344"}).status_code == 200

    # Admin uploads GCash QR code
    png_stub = b"\x89PNG\r\n\x1a\nfake-qr"
    qr_res = client.post(
        "/api/admin/gcash-qr",
        files={"file": ("qr.png", png_stub, "image/png")},
    )
    assert qr_res.status_code == 200
    assert qr_res.json()["gcash_qr_url"].startswith("data:image/png;base64,")

    pricing = client.get("/api/pricing").json()
    assert len(pricing["plans"]) == 3
    assert pricing["gcash_qr_url"].startswith("data:image/png;base64,")

    # User submits Pro Plan purchase request
    req_res = client.post(
        "/api/purchase-requests",
        json={"plan_id": "pro", "reference_number": "GCASH-99887766"},
    )
    assert req_res.status_code == 200
    req_id = req_res.json()["id"]

    # Admin sees request in dashboard and accepts it
    dash = client.get("/api/admin/dashboard").json()
    assert len(dash["requests"]) == 1
    assert dash["requests"][0]["reference_number"] == "GCASH-99887766"

    accept_res = client.post(f"/api/admin/purchase-requests/{req_id}/accept")
    assert accept_res.status_code == 200
    assert accept_res.json()["new_credits"] == 1010

    # Double-accept is rejected
    assert client.post(f"/api/admin/purchase-requests/{req_id}/accept").status_code == 409

    # Admin manual credit adjustment (add + reset with custom text)
    adj_res = client.post(
        "/api/admin/credits",
        json={"email": "teacher@example.com", "mode": "add", "amount": 13, "note": "Bonus"},
    )
    assert adj_res.status_code == 200
    assert adj_res.json()["credits"] == 1023
    assert adj_res.json()["description"] == "Bonus +13 credits"

    reset_res = client.post(
        "/api/admin/credits",
        json={"email": "teacher@example.com", "mode": "set", "amount": 1000, "note": "Monthly"},
    )
    assert reset_res.status_code == 200
    assert reset_res.json()["credits"] == 1000
    assert reset_res.json()["description"] == "Monthly reset to 1000 credits"

    # Send a CSV and confirm history shows send job, purchase credit event, and manual overrides
    monkeypatch.setattr(main.gmail_service, "build_credentials", lambda rt: object())
    monkeypatch.setattr(main.gmail_service, "build_gmail_service", lambda creds: object())
    monkeypatch.setattr(main.gmail_service, "send_email", lambda **kwargs: None)
    monkeypatch.setattr(main.time, "sleep", lambda _: None)

    preview = client.post(
        "/api/upload-csv",
        files={"file": ("hums.csv", b"email,name,score\na@b.com,Student,95\n", "text/csv")},
    ).json()
    send_res = client.post("/api/send", json={"upload_token": preview["upload_token"]})
    assert send_res.status_code == 200
    assert send_res.json()["credits_remaining"] == 999

    history = client.get("/api/history").json()
    assert any(
        item["type"] == "send"
        and item["filename"] == "hums.csv"
        and item["sent_count"] == 1
        and item["credits_left"] == 999
        for item in history
    )
    assert any(
        item["type"] == "credit"
        and item["description"] == "Successfully purchased Pro Plan - 1000 credits added"
        for item in history
    )
    assert any(
        item["type"] == "credit"
        and item["description"] == "Bonus +13 credits"
        for item in history
    )
    assert any(
        item["type"] == "credit"
        and item["description"] == "Monthly reset to 1000 credits"
        for item in history
    )
