import base64
from email.mime.text import MIMEText

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleRequest
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import config


class SafeFormatDict(dict):
    """Format dict that leaves {placeholder} untouched instead of raising
    KeyError when a template references a column this particular upload
    doesn't have."""
    def __missing__(self, key):
        return "{" + key + "}"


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


def render_template(template: str, format_values: dict) -> str:
    return template.format_map(SafeFormatDict(format_values))


def build_grade_email(to_email: str, format_values: dict,
                       subject_template: str, body_template: str) -> dict:
    subject = render_template(subject_template, format_values)
    body = render_template(body_template, format_values)

    message = MIMEText(body)
    message["to"] = to_email
    message["subject"] = subject

    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    return {"raw": raw}


def send_email(creds: Credentials, to_email: str, format_values: dict,
                subject_template: str, body_template: str) -> None:
    """Sends one email via Gmail API. Raises on failure."""
    service = build("gmail", "v1", credentials=creds)
    message = build_grade_email(
        to_email=to_email, format_values=format_values,
        subject_template=subject_template, body_template=body_template,
    )
    try:
        service.users().messages().send(userId="me", body=message).execute()
    except HttpError as e:
        raise RuntimeError(f"Gmail API error: {e}") from e
