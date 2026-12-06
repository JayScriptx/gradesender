import base64
import datetime
import os
import secrets

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

import config
import schemas
from database import get_db
from models import AppSetting, CreditEvent, PurchaseRequest, User

router = APIRouter()

_FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")
_GCASH_QR_KEY = "gcash_qr_data_url"
_ALLOWED_IMAGE_TYPES = {
    "image/png": "image/png",
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/webp": "image/webp",
    "image/gif": "image/gif",
}


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(dt: datetime.datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.isoformat()


def require_admin(request: Request) -> None:
    if request.session.get("is_admin") is not True:
        raise HTTPException(status_code=401, detail="Admin authentication required.")


def get_gcash_qr_data_url(db: Session) -> str | None:
    setting = db.query(AppSetting).filter(AppSetting.key == _GCASH_QR_KEY).first()
    return setting.value if setting else None


@router.get("/admin", include_in_schema=False)
def admin_page():
    admin_html = os.path.join(_FRONTEND_DIR, "admin.html")
    if not os.path.isfile(admin_html):
        raise HTTPException(status_code=404, detail="Admin page not found")
    return FileResponse(admin_html)


@router.get("/api/admin/me")
def admin_me(request: Request):
    return {"authenticated": request.session.get("is_admin") is True}


@router.post("/api/admin/login")
def admin_login(payload: schemas.AdminLoginRequest, request: Request):
    provided = payload.passcode.strip()
    if not secrets.compare_digest(provided, config.ADMIN_PASSCODE):
        raise HTTPException(status_code=401, detail="Invalid security pass.")
    request.session["is_admin"] = True
    return {"ok": True}


@router.post("/api/admin/logout")
def admin_logout(request: Request):
    request.session.pop("is_admin", None)
    return {"ok": True}


@router.get("/api/admin/dashboard")
def admin_dashboard(
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(PurchaseRequest, User)
        .join(User, PurchaseRequest.user_id == User.id)
        .order_by(PurchaseRequest.created_at.desc())
        .all()
    )
    # Show pending requests first while keeping newest-first ordering within each group.
    pending_items = []
    other_items = []
    for req, user in rows:
        item = {
            "id": req.id,
            "user_id": user.id,
            "user_email": user.email,
            "user_name": user.name,
            "user_credits": user.credits,
            "plan_id": req.plan_id,
            "plan_name": req.plan_name,
            "amount_php": req.amount_php,
            "credits": req.credits,
            "reference_number": req.reference_number,
            "status": req.status,
            "created_at": _iso(req.created_at),
            "reviewed_at": _iso(req.reviewed_at),
        }
        if req.status == "pending":
            pending_items.append(item)
        else:
            other_items.append(item)

    users = db.query(User).order_by(User.created_at.desc()).all()
    return {
        "requests": pending_items + other_items,
        "users": [
            {
                "id": u.id,
                "email": u.email,
                "name": u.name,
                "credits": u.credits,
                "created_at": _iso(u.created_at),
            }
            for u in users
        ],
        "gcash_qr_url": get_gcash_qr_data_url(db),
    }


@router.post("/api/admin/purchase-requests/{request_id}/accept")
def accept_purchase_request(
    request_id: int,
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    now = _utcnow()
    updated = (
        db.query(PurchaseRequest)
        .filter(PurchaseRequest.id == request_id, PurchaseRequest.status == "pending")
        .update(
            {PurchaseRequest.status: "approved", PurchaseRequest.reviewed_at: now},
            synchronize_session=False,
        )
    )
    if updated == 0:
        existing = db.query(PurchaseRequest).filter(PurchaseRequest.id == request_id).first()
        if not existing:
            raise HTTPException(status_code=404, detail="Purchase request not found.")
        raise HTTPException(status_code=409, detail=f"Request already {existing.status}.")

    req = db.query(PurchaseRequest).filter(PurchaseRequest.id == request_id).first()
    db.query(User).filter(User.id == req.user_id).update(
        {User.credits: User.credits + req.credits},
        synchronize_session=False,
    )
    db.flush()

    user = db.query(User).filter(User.id == req.user_id).first()
    description = f"Successfully purchased {req.plan_name} - {req.credits} credits added"
    db.add(
        CreditEvent(
            user_id=user.id,
            description=description,
            credits_delta=req.credits,
            credits_after=user.credits,
            created_at=now,
        )
    )
    db.commit()

    return {
        "ok": True,
        "request_id": req.id,
        "user_email": user.email,
        "credits_added": req.credits,
        "new_credits": user.credits,
        "description": description,
    }


@router.post("/api/admin/purchase-requests/{request_id}/reject")
def reject_purchase_request(
    request_id: int,
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    updated = (
        db.query(PurchaseRequest)
        .filter(PurchaseRequest.id == request_id, PurchaseRequest.status == "pending")
        .update(
            {PurchaseRequest.status: "rejected", PurchaseRequest.reviewed_at: _utcnow()},
            synchronize_session=False,
        )
    )
    if updated == 0:
        existing = db.query(PurchaseRequest).filter(PurchaseRequest.id == request_id).first()
        if not existing:
            raise HTTPException(status_code=404, detail="Purchase request not found.")
        raise HTTPException(status_code=409, detail=f"Request already {existing.status}.")

    db.commit()
    return {"ok": True, "request_id": request_id, "status": "rejected"}


@router.post("/api/admin/credits")
def adjust_user_credits(
    payload: schemas.AdminAdjustCreditsRequest,
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    email = payload.email.strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="Email is required.")

    user = db.query(User).filter(func.lower(User.email) == email).first()
    if not user:
        raise HTTPException(
            status_code=404,
            detail=f"No user found with email {email}. They must sign in at least once first.",
        )

    if payload.mode == "add":
        if payload.amount <= 0:
            raise HTTPException(status_code=400, detail="Amount to add must be greater than 0.")
        delta = payload.amount
        db.query(User).filter(User.id == user.id).update(
            {User.credits: User.credits + delta},
            synchronize_session=False,
        )
    elif payload.mode == "set":
        if payload.amount < 0:
            raise HTTPException(status_code=400, detail="Credit balance cannot be negative.")
        delta = payload.amount - user.credits
        db.query(User).filter(User.id == user.id).update(
            {User.credits: payload.amount},
            synchronize_session=False,
        )
    else:
        raise HTTPException(status_code=400, detail="Mode must be 'add' or 'set'.")

    db.flush()
    db.refresh(user)

    note = (payload.note or "").strip()
    if payload.mode == "add":
        action_text = f"+{delta} credits"
        description = f"{note} {action_text}" if note else f"Admin {action_text}"
    else:
        action_text = f"reset to {user.credits} credits"
        description = f"{note} {action_text}" if note else f"Admin {action_text}"

    db.add(
        CreditEvent(
            user_id=user.id,
            description=description,
            credits_delta=delta,
            credits_after=user.credits,
        )
    )
    db.commit()

    return {
        "ok": True,
        "email": user.email,
        "credits": user.credits,
        "description": description,
    }


@router.post("/api/admin/gcash-qr")
async def upload_gcash_qr(
    file: UploadFile = File(...),
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    mime = _ALLOWED_IMAGE_TYPES.get((file.content_type or "").lower())
    if not mime:
        raise HTTPException(
            status_code=400,
            detail="Please upload a PNG, JPEG, WEBP, or GIF image.",
        )

    contents = await file.read(config.MAX_QR_BYTES + 1)
    if not contents:
        raise HTTPException(status_code=400, detail="Uploaded image is empty.")
    if len(contents) > config.MAX_QR_BYTES:
        raise HTTPException(status_code=413, detail="QR image is too large (max 2 MB).")

    encoded = base64.b64encode(contents).decode("ascii")
    data_url = f"data:{mime};base64,{encoded}"

    setting = db.query(AppSetting).filter(AppSetting.key == _GCASH_QR_KEY).first()
    if setting is None:
        setting = AppSetting(key=_GCASH_QR_KEY, value=data_url)
        db.add(setting)
    else:
        setting.value = data_url
    db.commit()

    return {"ok": True, "gcash_qr_url": data_url}


@router.delete("/api/admin/gcash-qr")
def delete_gcash_qr(
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    db.query(AppSetting).filter(AppSetting.key == _GCASH_QR_KEY).delete()
    db.commit()
    return {"ok": True}
