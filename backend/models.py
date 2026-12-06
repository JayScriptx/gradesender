import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship

from database import Base


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=True)
    picture = Column(String, nullable=True)

    # Encrypted Google OAuth refresh token, used to get fresh access tokens
    # so we can send Gmail on the user's behalf without asking them to log
    # in again every hour.
    encrypted_refresh_token = Column(Text, nullable=True)

    credits = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, default=_utcnow)

    jobs = relationship("SendJob", back_populates="user")


class SendJob(Base):
    """One CSV upload -> one batch send job."""
    __tablename__ = "send_jobs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    filename = Column(String, nullable=True)
    status = Column(String, default="pending")  # pending, running, completed, failed
    total_rows = Column(Integer, default=0)
    sent_count = Column(Integer, default=0)
    failed_count = Column(Integer, default=0)
    invalid_email_count = Column(Integer, default=0)
    credits_remaining = Column(Integer, nullable=True)

    created_at = Column(DateTime, default=_utcnow)
    completed_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="jobs")
    records = relationship("SendRecord", back_populates="job")


class SendRecord(Base):
    """Per-row outcome within a send job (for the 'failed list' the user sees)."""
    __tablename__ = "send_records"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("send_jobs.id"), nullable=False)

    email = Column(String, nullable=False)
    name = Column(String, nullable=True)
    # JSON-encoded dict of whatever extra columns this row's CSV had
    # (score, grade, quiz scores, remarks, etc. — varies per upload).
    extra_data = Column(Text, nullable=True)

    status = Column(String, nullable=False)  # "sent", "failed", "invalid_email"
    error_message = Column(Text, nullable=True)

    job = relationship("SendJob", back_populates="records")


class PurchaseRequest(Base):
    """GCash credit purchase submitted by a user and reviewed on /admin."""
    __tablename__ = "purchase_requests"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    plan_id = Column(String, nullable=False)
    plan_name = Column(String, nullable=False)
    amount_php = Column(Integer, nullable=False)
    credits = Column(Integer, nullable=False)
    reference_number = Column(String, nullable=False)

    status = Column(String, default="pending", nullable=False)  # pending, approved, rejected
    created_at = Column(DateTime, default=_utcnow)
    reviewed_at = Column(DateTime, nullable=True)

    user = relationship("User")


class CreditEvent(Base):
    """User-visible credit additions (approved purchases, admin grants) shown in History."""
    __tablename__ = "credit_events"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    description = Column(String, nullable=False)
    credits_delta = Column(Integer, nullable=False)
    credits_after = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=_utcnow)

    user = relationship("User")


class AppSetting(Base):
    """Persistent key-value settings stored in the DB (e.g. GCash QR image)."""
    __tablename__ = "app_settings"

    key = Column(String, primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)
