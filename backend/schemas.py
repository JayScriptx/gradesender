from pydantic import BaseModel, ConfigDict
from typing import Optional, List, Dict


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: Optional[str]
    picture: Optional[str]
    credits: int


class ExtraColumn(BaseModel):
    key: str      # safe placeholder name, e.g. "score_percentage"
    label: str    # original CSV header, e.g. "Score Percentage"


class CsvRowPreview(BaseModel):
    row_number: int
    email: str
    name: Optional[str]
    extra: Dict[str, str] = {}
    valid_email: bool
    reason: Optional[str] = None


class CsvPreviewResponse(BaseModel):
    upload_token: str
    total_rows: int
    valid_rows: int
    invalid_rows: int
    rows: List[CsvRowPreview]
    extra_columns: List[ExtraColumn]
    default_subject: str
    default_body: str
    credits_available: int
    credits_required: int
    enough_credits: bool


class SendRequest(BaseModel):
    upload_token: str
    subject_template: Optional[str] = None
    body_template: Optional[str] = None


class SendResultRow(BaseModel):
    email: str
    name: Optional[str]
    status: str
    error_message: Optional[str] = None


class SendJobResult(BaseModel):
    job_id: int
    status: str
    total_rows: int
    sent_count: int
    failed_count: int
    invalid_email_count: int
    failed_rows: List[SendResultRow]
    credits_remaining: int


class PurchaseRequestCreate(BaseModel):
    plan_id: str
    reference_number: str


class AdminLoginRequest(BaseModel):
    passcode: str


class AdminAdjustCreditsRequest(BaseModel):
    email: str
    amount: int
    mode: str = "add"  # "add" or "set"
    note: Optional[str] = None
