import base64
import re
from email.mime.text import MIMEText

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleRequest
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import config

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def _sanitize_header(value: str) -> str:
    """Strip CR/LF characters so user-controlled values cannot inject email headers."""
    return value.replace("\r", " ").replace("\n", " ").strip()


def build_credentials(refresh_token: str) -> Credentials:
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=config.GOOGLE_CLIENT_ID,
        client_secret=config.GOOGLE_CLIENT_SECRET,
        scopes=["https://www.googleapis.com/auth/gmail.send"],
    )
    creds.refresh(GoogleRequest())
    return creds


def build_gmail_service(creds: Credentials):
    """Build a Gmail API client once so it can be reused across a batch."""
    return build("gmail", "v1", credentials=creds)


def render_template(template: str, format_values: dict) -> str:
    """
    Replaces {placeholder} tokens with values from format_values.
    Unknown placeholders are left untouched, and stray braces or Python
    format/attribute syntax never crash or traverse object attributes.
    """
    def _replace(match: re.Match) -> str:
        key = match.group(1)
        if key in format_values:
            return str(format_values[key])
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, template)


def build_grade_email(to_email: str, format_values: dict,
                       subject_template: str, body_template: str) -> dict:
    subject = _sanitize_header(render_template(subject_template, format_values))
    body = render_template(body_template, format_values)

    message = MIMEText(body, "plain", "utf-8")
    message["to"] = _sanitize_header(to_email)
    message["subject"] = subject

    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    return {"raw": raw}


def send_email(creds: Credentials, to_email: str, format_values: dict,
                subject_template: str, body_template: str,
                service=None) -> None:
    """Sends one email via Gmail API. Raises on failure."""
    client = service if service is not None else build_gmail_service(creds)
    message = build_grade_email(
        to_email=to_email, format_values=format_values,
        subject_template=subject_template, body_template=body_template,
    )
    try:
        client.users().messages().send(userId="me", body=message).execute()
    except HttpError as e:
        raise RuntimeError(f"Gmail API error: {e}") from e
