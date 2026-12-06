import logging
from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import RedirectResponse
from authlib.integrations.starlette_client import OAuth
from sqlalchemy.orm import Session

import config
from database import get_db
from models import User
import crypto_utils

logger = logging.getLogger(__name__)
router = APIRouter()

oauth = OAuth()
oauth.register(
    name="google",
    client_id=config.GOOGLE_CLIENT_ID,
    client_secret=config.GOOGLE_CLIENT_SECRET,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": " ".join(config.GOOGLE_SCOPES)},
)


@router.get("/auth/login")
async def login(request: Request):
    redirect_uri = f"{config.BACKEND_BASE_URL}/auth/callback"
    # access_type=offline + prompt=consent -> guarantees we get a refresh_token,
    # which we need to send emails later without asking the user to log in
    # again every hour.
    return await oauth.google.authorize_redirect(
        request, redirect_uri, access_type="offline", prompt="consent"
    )


@router.get("/auth/callback")
async def auth_callback(request: Request, db: Session = Depends(get_db)):
    try:
        token = await oauth.google.authorize_access_token(request)
    except Exception as e:
        logger.warning("Google OAuth callback failed: %s", e)
        return RedirectResponse(f"{config.FRONTEND_BASE_URL}/?error=oauth_failed")

    userinfo = token.get("userinfo")
    if not userinfo:
        return RedirectResponse(f"{config.FRONTEND_BASE_URL}/?error=missing_userinfo")

    email = userinfo["email"]
    name = userinfo.get("name")
    picture = userinfo.get("picture")
    refresh_token = token.get("refresh_token")

    user = db.query(User).filter(User.email == email).first()
    if user is None:
        user = User(
            email=email,
            name=name,
            picture=picture,
            credits=config.STARTING_CREDITS,
        )
        db.add(user)

    user.name = name
    user.picture = picture
    if refresh_token:
        # Google only sends a refresh_token the first time a user consents,
        # or when prompt=consent forces re-consent. Only overwrite if we got one.
        user.encrypted_refresh_token = crypto_utils.encrypt(refresh_token)

    db.commit()
    db.refresh(user)

    if not user.encrypted_refresh_token:
        # First-ever login without a refresh token means something went wrong
        # with access_type=offline/prompt=consent — send them back through login.
        return RedirectResponse(f"{config.FRONTEND_BASE_URL}/?error=no_refresh_token")

    request.session["user_id"] = user.id
    return RedirectResponse(config.FRONTEND_BASE_URL)


@router.post("/auth/logout")
async def logout(request: Request):
    request.session.clear()
    return {"ok": True}


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not logged in")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user
