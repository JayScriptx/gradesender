import logging
import os
import secrets
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")

BACKEND_BASE_URL = os.getenv("BACKEND_BASE_URL", "http://localhost:8000").rstrip("/")
FRONTEND_BASE_URL = os.getenv("FRONTEND_BASE_URL", BACKEND_BASE_URL).rstrip("/")

_INSECURE_SESSION_KEYS = {"", "dev-insecure-key", "change-me-to-a-random-string"}
_raw_session_secret = os.getenv("SESSION_SECRET_KEY", "").strip()
if _raw_session_secret in _INSECURE_SESSION_KEYS:
    _is_local_http = BACKEND_BASE_URL.startswith(
        ("http://localhost", "http://127.0.0.1")
    )
    if not _is_local_http:
        raise RuntimeError(
            "SESSION_SECRET_KEY must be set to a strong random value outside localhost."
        )
    logger.warning(
        "SESSION_SECRET_KEY is unset or using a placeholder; generated an ephemeral "
        "secret for this local process (sessions will reset on restart)."
    )
    SESSION_SECRET_KEY = secrets.token_hex(32)
else:
    SESSION_SECRET_KEY = _raw_session_secret

TOKEN_ENCRYPTION_KEY = os.getenv("TOKEN_ENCRYPTION_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./gradesender.db")

STARTING_CREDITS = int(os.getenv("STARTING_CREDITS", "50"))
MAX_CSV_BYTES = int(os.getenv("MAX_CSV_BYTES", str(5 * 1024 * 1024)))
PREVIEW_TTL_SECONDS = int(os.getenv("PREVIEW_TTL_SECONDS", "3600"))

GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/gmail.send",
]
