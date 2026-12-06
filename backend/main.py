import datetime
import json
import logging
import os
import threading
import time
import uuid

from fastapi import FastAPI, Depends, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session

import config
from database import get_db, engine, Base
from models import User, SendJob, SendRecord
import schemas
import csv_utils
import gmail_service
import crypto_utils
from auth import router as auth_router, get_current_user

logger = logging.getLogger(__name__)


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def build_default_templates(extra_columns: list[dict]) -> tuple[str, str]:
    """
    Builds a sensible default subject/body from whatever extra columns this
    particular CSV has, so the template always matches the uploaded file
    (2 columns or 20, named anything).
    """
    subject = "Your Results"
    if not extra_columns:
        body = "Hi {name},\n\nThis is an update regarding your results.\n\nBest regards,\nYour Teacher"
        return subject, body

    lines = "\n".join(f"{col['label']}: {{{col['key']}}}" for col in extra_columns)
    body = (
        "Hi {name},\n\n"
        "Here are your latest results:\n\n"
        f"{lines}\n\n"
        "Best regards,\nYour Teacher"
    )
    return subject, body


Base.metadata.create_all(bind=engine)

app = FastAPI(title="GradeSender API")

# In production, frontend and backend live on different domains
# (e.g. gradesender-frontend.onrender.com vs gradesender-backend.onrender.com),
# so the session cookie must be marked SameSite=None + Secure to survive
# cross-site requests. Locally over plain http://localhost, browsers won't
# send Secure cookies at all, so we fall back to Lax + non-secure there.
_is_https = config.BACKEND_BASE_URL.startswith("https://")

app.add_middleware(
    SessionMiddleware,
    secret_key=config.SESSION_SECRET_KEY,
    same_site="none" if _is_https else "lax",
    https_only=_is_https,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.FRONTEND_BASE_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)

# In-memory store for previewed-but-not-yet-sent CSVs, keyed by upload_token.
# For a production deployment with multiple server processes, move this to
# the database or Redis instead of an in-process dict.
_PREVIEW_CACHE: dict[str, dict] = {}
_PREVIEW_LOCK = threading.Lock()
_MAX_PREVIEW_ENTRIES = 500


def _prune_preview_cache_locked(now: float | None = None) -> None:
    """Evict expired preview entries (and oldest if over cap). Caller must hold _PREVIEW_LOCK."""
    current = now if now is not None else time.time()
    cutoff = current - config.PREVIEW_TTL_SECONDS
    expired = [tok for tok, entry in _PREVIEW_CACHE.items() if entry["created_at"] < cutoff]
    for tok in expired:
        del _PREVIEW_CACHE[tok]

    if len(_PREVIEW_CACHE) > _MAX_PREVIEW_ENTRIES:
        by_age = sorted(_PREVIEW_CACHE.items(), key=lambda item: item[1]["created_at"])
        for tok, _ in by_age[: len(_PREVIEW_CACHE) - _MAX_PREVIEW_ENTRIES]:
            del _PREVIEW_CACHE[tok]


def _refund_credits(db: Session, user_id: int, amount: int) -> None:
    if amount <= 0:
        return
    db.query(User).filter(User.id == user_id).update(
        {User.credits: User.credits + amount},
        synchronize_session=False,
    )
    db.commit()


@app.get("/api/me", response_model=schemas.UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@app.post("/api/upload-csv", response_model=schemas.CsvPreviewResponse)
async def upload_csv(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    contents = await file.read(config.MAX_CSV_BYTES + 1)
    if len(contents) > config.MAX_CSV_BYTES:
        max_mb = config.MAX_CSV_BYTES / (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"CSV file is too large (max {max_mb:.1f} MB).",
        )

    try:
        rows, extra_columns = csv_utils.parse_and_validate_csv(contents)
    except csv_utils.CsvValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    valid_rows = [r for r in rows if r["valid_email"]]
    invalid_rows = [r for r in rows if not r["valid_email"]]
    default_subject, default_body = build_default_templates(extra_columns)

    upload_token = str(uuid.uuid4())
    now = time.time()
    with _PREVIEW_LOCK:
        _prune_preview_cache_locked(now)
        _PREVIEW_CACHE[upload_token] = {
            "user_id": user.id,
            "rows": rows,
            "extra_columns": extra_columns,
            "filename": file.filename,
            "created_at": now,
        }

    return schemas.CsvPreviewResponse(
        upload_token=upload_token,
        total_rows=len(rows),
        valid_rows=len(valid_rows),
        invalid_rows=len(invalid_rows),
        rows=[schemas.CsvRowPreview(**r) for r in rows],
        extra_columns=[schemas.ExtraColumn(**c) for c in extra_columns],
        default_subject=default_subject,
        default_body=default_body,
        credits_available=user.credits,
        credits_required=len(valid_rows),
        enough_credits=user.credits >= len(valid_rows),
    )


@app.post("/api/send", response_model=schemas.SendJobResult)
def send_grades(
    payload: schemas.SendRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    upload_token = payload.upload_token

    with _PREVIEW_LOCK:
        _prune_preview_cache_locked()
        cached = _PREVIEW_CACHE.get(upload_token)
        if not cached or cached["user_id"] != user.id:
            raise HTTPException(
                status_code=400,
                detail="Upload not found or expired. Please re-upload the CSV.",
            )
        # Claim the token atomically so concurrent requests cannot double-send.
        del _PREVIEW_CACHE[upload_token]

    if not user.encrypted_refresh_token:
        with _PREVIEW_LOCK:
            _PREVIEW_CACHE[upload_token] = cached
        raise HTTPException(status_code=400, detail="Gmail access not authorized. Please log in again.")

    default_subject, default_body = build_default_templates(cached["extra_columns"])
    subject_template = payload.subject_template or default_subject
    body_template = payload.body_template or default_body

    rows = cached["rows"]
    valid_rows = [r for r in rows if r["valid_email"]]
    invalid_rows = [r for r in rows if not r["valid_email"]]
    needed_credits = len(valid_rows)

    if needed_credits > 0:
        updated = (
            db.query(User)
            .filter(User.id == user.id, User.credits >= needed_credits)
            .update(
                {User.credits: User.credits - needed_credits},
                synchronize_session=False,
            )
        )
        if updated == 0:
            db.rollback()
            with _PREVIEW_LOCK:
                _PREVIEW_CACHE[upload_token] = cached
            current_credits = db.query(User.credits).filter(User.id == user.id).scalar() or 0
            raise HTTPException(
                status_code=402,
                detail=(
                    f"Not enough credits. You have {current_credits}, "
                    f"but sending to {needed_credits} students requires {needed_credits} credits."
                ),
            )
        db.commit()

    job = SendJob(
        user_id=user.id,
        filename=cached.get("filename"),
        status="running",
        total_rows=len(rows),
        invalid_email_count=len(invalid_rows),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # Record invalid-email rows up front — they were never attempted.
    for r in invalid_rows:
        db.add(SendRecord(
            job_id=job.id, email=r["email"], name=r["name"],
            extra_data=json.dumps(r["extra"]),
            status="invalid_email", error_message=r["reason"],
        ))
    db.commit()

    sent_count = 0
    failed_count = 0

    try:
        try:
            refresh_token = crypto_utils.decrypt(user.encrypted_refresh_token)
            creds = gmail_service.build_credentials(refresh_token)
            service = gmail_service.build_gmail_service(creds)
        except Exception as e:
            logger.warning("Failed to initialize Gmail credentials for user %s: %s", user.id, e)
            raise HTTPException(
                status_code=400,
                detail="Gmail authorization failed or was revoked. Please sign in again.",
            ) from e

        for r in valid_rows:
            format_values = {"name": r["name"] or r["email"], "email": r["email"], **r["extra"]}
            try:
                gmail_service.send_email(
                    creds=creds,
                    to_email=r["email"],
                    format_values=format_values,
                    subject_template=subject_template,
                    body_template=body_template,
                    service=service,
                )
                db.add(SendRecord(
                    job_id=job.id, email=r["email"], name=r["name"],
                    extra_data=json.dumps(r["extra"]), status="sent",
                ))
                sent_count += 1
                db.commit()
                # Gentle pacing to stay well under Gmail API rate limits.
                time.sleep(0.15)
            except Exception as e:
                db.add(SendRecord(
                    job_id=job.id, email=r["email"], name=r["name"],
                    extra_data=json.dumps(r["extra"]), status="failed", error_message=str(e),
                ))
                failed_count += 1
                db.commit()
    except HTTPException:
        _refund_credits(db, user.id, needed_credits - sent_count)
        job.status = "failed"
        job.sent_count = sent_count
        job.failed_count = failed_count
        job.completed_at = _utcnow()
        db.commit()
        raise
    except Exception:
        _refund_credits(db, user.id, needed_credits - sent_count)
        job.status = "failed"
        job.sent_count = sent_count
        job.failed_count = failed_count
        job.completed_at = _utcnow()
        db.commit()
        raise

    # Refund any reserved credits for rows that failed during sending.
    _refund_credits(db, user.id, needed_credits - sent_count)
    credits_remaining = db.query(User.credits).filter(User.id == user.id).scalar() or 0

    job.status = "completed"
    job.sent_count = sent_count
    job.failed_count = failed_count
    job.completed_at = _utcnow()
    db.commit()

    failed_records = (
        db.query(SendRecord)
        .filter(SendRecord.job_id == job.id, SendRecord.status != "sent")
        .all()
    )

    return schemas.SendJobResult(
        job_id=job.id,
        status=job.status,
        total_rows=job.total_rows,
        sent_count=job.sent_count,
        failed_count=job.failed_count,
        invalid_email_count=job.invalid_email_count,
        failed_rows=[
            schemas.SendResultRow(
                email=rec.email, name=rec.name, status=rec.status,
                error_message=rec.error_message,
            )
            for rec in failed_records
        ],
        credits_remaining=credits_remaining,
    )


@app.get("/api/jobs", response_model=list[dict])
def list_jobs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    jobs = db.query(SendJob).filter(SendJob.user_id == user.id).order_by(SendJob.created_at.desc()).all()
    return [
        {
            "id": j.id,
            "filename": j.filename,
            "status": j.status,
            "total_rows": j.total_rows,
            "sent_count": j.sent_count,
            "failed_count": j.failed_count,
            "invalid_email_count": j.invalid_email_count,
            "created_at": j.created_at.isoformat() if j.created_at else None,
            "completed_at": j.completed_at.isoformat() if j.completed_at else None,
        }
        for j in jobs
    ]


# ===== Serve the frontend from this same service =====
# Mounted LAST (after every /api and /auth route above) so those routes are
# matched first — this catch-all only handles what's left, i.e. the actual
# frontend files. This keeps frontend + backend on one origin, avoiding
# cross-site cookie issues entirely when deployed.
_FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")
if os.path.isdir(_FRONTEND_DIR):
    app.mount("/", StaticFiles(directory=_FRONTEND_DIR, html=True), name="frontend")
