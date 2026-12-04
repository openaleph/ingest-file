import re
from email.utils import parsedate_to_datetime
from typing import Optional

# Minimum score to consider a PDF an email print-out.
DETECTION_THRESHOLD = 5

# Labels that anchor the header block. The value is the canonical field name.
_FIELD_LABELS = {
    "von": "from",
    "an": "to",
    "cc": "cc",
    "bcc": "bcc",
    "datum": "date",
    "subject": "subject",
    "attachments": "attachments",
}

# Only these fields count toward the detection score.
_REQUIRED = {"from", "to", "subject"}
_SCORED = {
    "from": 3,
    "to": 3,
    "subject": 2,
    "date": 2,
    "cc": 1,
    "bcc": 1,
}

# Calendar-only fields - presence means we should skip this PDF.
_CALENDAR_LABELS = {"start", "end", "place"}

_LABEL_RE = re.compile(
    r"^\s*(" + "|".join(re.escape(k) for k in _FIELD_LABELS) + r")\b\s*:?\s*(.*)",
    re.IGNORECASE,
)
_CALENDAR_RE = re.compile(
    r"^\s*(" + "|".join(re.escape(k) for k in _CALENDAR_LABELS) + r")\b\s*:?\s*",
    re.IGNORECASE,
)

# Address fields whose overflow lines may lose indentation across page breaks.
_ADDRESS_FIELDS = {"to", "cc", "bcc"}
# Any line containing @, < or > while inside an address field is a continuation.
_ADDR_CONTINUATION_RE = re.compile(r"[@<>]")

# PDF reflows addresses by inserting spaces mid-token and splitting HTML entities.
# Covers: "& gt;" "& lt;" "&g t;" and plain whitespace inside addr tokens.
_HTML_ENTITY = re.compile(r"&\s*(?:g\s*t|l\s*t|a\s*m\s*p)\s*;")
_ADDR_SPACE = re.compile(r"\s+(?=[^<>\s]*[@>])")


def _clean_address_artifacts(value: str) -> str:
    """Remove whitespace injected into email addresses by PDF reflow."""

    def _fix_entity(m: re.Match) -> str:
        s = m.group(0).replace(" ", "")
        if s == "&gt;":
            return ">"
        if s == "&lt;":
            return "<"
        if s == "&amp;":
            return "&"
        return s

    value = _HTML_ENTITY.sub(_fix_entity, value)
    value = _ADDR_SPACE.sub("", value)
    return value


def _parse_header_block(text: str) -> dict[str, list[str]]:
    """Extract the labeled header block from page text.

    Returns a dict mapping canonical field names to lists of raw value strings.
    Continuation lines (leading whitespace, no label) are appended to the
    previous field. The block ends when a blank line follows a line that is
    not a continuation (i.e. after the header fields are done).
    """
    fields: dict[str, list[str]] = {}
    current: Optional[str] = None
    last_was_continuation = False

    for line in text.splitlines():
        if not line.strip():
            # A blank line after a non-continuation line ends the block.
            if fields and not last_was_continuation:
                break
            last_was_continuation = False
            continue

        m = _LABEL_RE.match(line)
        if m:
            label, value = m.group(1).lower(), m.group(2).strip()
            current = _FIELD_LABELS[label]
            fields.setdefault(current, [])
            if value:
                fields[current].append(value)
            last_was_continuation = False
        elif current and line.startswith(" "):
            # Indented continuation of the previous field.
            if fields.get(current):
                fields[current][-1] += " " + line.strip()
            else:
                fields[current].append(line.strip())
            last_was_continuation = True
        elif current in _ADDRESS_FIELDS and _ADDR_CONTINUATION_RE.search(line):
            # Unindented address overflow across a page break.
            if fields.get(current):
                fields[current][-1] += " " + line.strip()
            else:
                fields[current].append(line.strip())
            last_was_continuation = True
        else:
            # Non-indented, non-labeled, non-address line = body.
            if fields:
                break
            last_was_continuation = False

    return fields


def is_email_pdf(text: str) -> bool:
    """Return True when the text looks like a printed email (not a calendar invite)."""
    lines = [ln for ln in text.splitlines() if ln.strip()][:20]
    head = "\n".join(lines)

    if _CALENDAR_RE.search(head):
        return False

    fields = _parse_header_block(text)
    if not fields:
        return False

    score = sum(_SCORED.get(f, 0) for f in fields)
    has_required = _REQUIRED.issubset(fields)
    return score >= DETECTION_THRESHOLD and has_required


def extract_body(text: str) -> str:
    """Return everything after the header block."""
    in_header = False
    last_was_continuation = False
    current = None
    body_lines = []
    past_header = False

    for line in text.splitlines():
        if past_header:
            body_lines.append(line)
            continue

        if not line.strip():
            if in_header and not last_was_continuation:
                past_header = True
            last_was_continuation = False
            continue

        m = _LABEL_RE.match(line)
        if m:
            in_header = True
            current = _FIELD_LABELS[m.group(1).lower()]
            last_was_continuation = False
        elif in_header and line.startswith(" "):
            last_was_continuation = True
        elif (
            in_header
            and current in _ADDRESS_FIELDS
            and _ADDR_CONTINUATION_RE.search(line)
        ):
            last_was_continuation = True
        else:
            if in_header:
                past_header = True
                body_lines.append(line)
            last_was_continuation = False

    return "\n".join(body_lines).strip()


def parse_email_headers(text: str) -> Optional[dict]:
    """Parse the header block into a dict ready for FTM entity assembly.

    Returns None if the minimum viable fields (to + subject) are absent.
    The 'from', 'to', 'cc', 'bcc' values are cleaned of PDF artifacts.
    'date' is a datetime when parseable, otherwise the raw string.
    """
    fields = _parse_header_block(text)

    to_raw = " ".join(fields.get("to", []))
    subject_raw = " ".join(fields.get("subject", []))
    if not to_raw.strip() or not subject_raw.strip():
        return None

    def clean_addrs(parts: list[str]) -> str:
        return _clean_address_artifacts(" ".join(parts))

    result: dict = {
        "from": None,
        "to": clean_addrs(fields.get("to", [])),
        "cc": clean_addrs(fields.get("cc", [])) or None,
        "bcc": clean_addrs(fields.get("bcc", [])) or None,
        "subject": subject_raw,
        "date": None,
    }

    from_raw = clean_addrs(fields.get("from", []))
    if from_raw and from_raw != "<>":
        result["from"] = from_raw

    date_raw = " ".join(fields.get("date", []))
    if date_raw:
        try:
            result["date"] = parsedate_to_datetime(date_raw)
        except Exception:
            # YYYY/MM/DD HH:MM format used by Outlook print-to-PDF
            try:
                from datetime import datetime

                result["date"] = datetime.strptime(date_raw.strip(), "%Y/%m/%d %H:%M")
            except Exception:
                result["date"] = date_raw

    return result
