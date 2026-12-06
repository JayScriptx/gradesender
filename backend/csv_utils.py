import csv
import io
import re
from typing import List, Dict, Tuple

# Standard, reasonably strict email pattern.
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# Only email and name are required. Every other column is optional and
# passed straight through as a template placeholder (e.g. score, grade,
# subject, remarks, absences — whatever columns the user's CSV happens
# to have).
EMAIL_ALIASES = {"email", "gmail", "e-mail", "student email", "student gmail", "mail"}
NAME_ALIASES = {"name", "student name", "student", "full name"}


class CsvValidationError(Exception):
    pass


def _normalize_header(header: str) -> str:
    return header.strip().lower()


def _to_placeholder_key(header: str) -> str:
    """
    Turns an arbitrary column header into a safe {placeholder} key for use
    in Python's str.format(), e.g. 'Score Percentage' -> 'score_percentage',
    '2nd Quarter (%)' -> 'col_2nd_quarter'.
    """
    key = header.strip().lower()
    key = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
    if not key:
        key = "field"
    if key[0].isdigit():
        key = f"col_{key}"
    return key


def parse_and_validate_csv(file_bytes: bytes) -> Tuple[List[Dict], List[Dict]]:
    """
    Parses the uploaded CSV. Only 'email' and 'name' columns are required;
    any other columns (any number, any names) are carried through as extra
    fields keyed by a normalized placeholder name.

    Returns (rows, extra_columns) where:
      - rows: list of dicts with row_number, email, name, valid_email,
              reason, and extra (dict of placeholder_key -> value)
      - extra_columns: list of {"key": ..., "label": ...} describing every
              extra column found, in CSV column order (deduplicated by key)

    Raises CsvValidationError if email/name columns are missing entirely.
    """
    text = file_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))

    if not reader.fieldnames:
        raise CsvValidationError("The CSV file appears to be empty.")

    email_header = None
    name_header = None
    extra_headers = []  # list of (raw_header, placeholder_key)
    seen_keys = set()

    for raw_header in reader.fieldnames:
        norm = _normalize_header(raw_header)
        if norm in EMAIL_ALIASES and email_header is None:
            email_header = raw_header
        elif norm in NAME_ALIASES and name_header is None:
            name_header = raw_header
        else:
            key = _to_placeholder_key(raw_header)
            # avoid collisions if two headers normalize to the same key
            base_key = key
            i = 2
            while key in seen_keys:
                key = f"{base_key}_{i}"
                i += 1
            seen_keys.add(key)
            extra_headers.append((raw_header, key))

    missing = []
    if email_header is None:
        missing.append("email")
    if name_header is None:
        missing.append("name")
    if missing:
        raise CsvValidationError(
            f"CSV is missing required column(s): {', '.join(missing)}. "
            f"Every other column is optional and can be named anything."
        )

    extra_columns = [{"key": key, "label": raw} for raw, key in extra_headers]

    rows = []
    for i, raw_row in enumerate(reader, start=1):
        # Skip completely blank lines (e.g. trailing empty rows from Excel/Sheets)
        if all(
            not (v or "").strip()
            for k, v in raw_row.items()
            if k is not None
        ) and not any((v or "").strip() for v in (raw_row.get(None) or [])):
            continue

        email = (raw_row.get(email_header) or "").strip()
        name = (raw_row.get(name_header) or "").strip()
        extra = {key: (raw_row.get(raw) or "").strip() for raw, key in extra_headers}

        valid, reason = validate_email(email)

        rows.append({
            "row_number": i,
            "email": email,
            "name": name,
            "extra": extra,
            "valid_email": valid,
            "reason": reason,
        })

    if not rows:
        raise CsvValidationError("The CSV file has headers but contains no student rows.")

    return rows, extra_columns


def validate_email(email: str) -> tuple[bool, str | None]:
    """
    Validates an email address and gives a specific reason on failure,
    including catching the common 'comma instead of dot' typo
    (e.g. 'juan,delacruz@gmail,com').
    """
    if not email:
        return False, "Email is empty"

    if "," in email:
        return False, "Contains a comma (,) — likely meant to be a period (.)"

    if " " in email:
        return False, "Contains a space"

    if email.count("@") != 1:
        return False, "Must contain exactly one '@'"

    local, _, domain = email.partition("@")

    if "." not in domain:
        return False, "Domain is missing a '.' (e.g. gmail.com)"

    if domain.startswith(".") or domain.endswith("."):
        return False, "Domain starts or ends with '.'"

    if ".." in email:
        return False, "Contains consecutive dots ('..')"

    if not EMAIL_RE.match(email):
        return False, "Doesn't match a valid email format"

    return True, None
