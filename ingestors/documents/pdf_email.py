import logging
from email.utils import parseaddr

from ingestors.support.email import EmailIdentity, EmailSupport
from ingestors.support.pdf_email import extract_body, is_email_pdf, parse_email_headers

log = logging.getLogger(__name__)


class PDFEmailEnricher(EmailSupport):
    """Detects printed-email PDFs and emits an Email entity linked via proof."""

    def __init__(self, manager):
        self.manager = manager

    def enrich(self, pages_entity, page_texts: list[str]) -> None:
        text = "\n".join(page_texts[:4])

        if not is_email_pdf(text):
            return

        headers = parse_email_headers(text)
        if headers is None:
            return

        email_entity = self.manager.make_entity("Email")
        email_entity.make_id(pages_entity.id, "pdf-email")
        email_entity.add("subject", headers["subject"])
        email_entity.add("date", headers["date"])
        email_entity.add("bodyText", extract_body(text))

        for field, eprop, lprop in (
            ("from", "emitters", "from"),
            ("to", "recipients", "to"),
            ("cc", "recipients", "cc"),
            ("bcc", "recipients", "bcc"),
        ):
            raw = headers.get(field)
            if not raw:
                continue
            identities = list(self._parse_address_list(raw))
            self.apply_identities(email_entity, identities, eprop, lprop)

        email_entity.add("proof", pages_entity.id)

        self.manager.emit_entity(email_entity)

    def _parse_address_list(self, raw: str):
        """Split a comma-separated address string into EmailIdentity objects.

        Handles 'Display Name<email>' entries separated by commas. Skips
        entries where neither name nor email is usable.
        """
        # Split on ',' but not inside angle brackets.
        parts = []
        depth = 0
        current = []
        for ch in raw:
            if ch == "<":
                depth += 1
                current.append(ch)
            elif ch == ">":
                depth -= 1
                current.append(ch)
            elif ch == "," and depth == 0:
                parts.append("".join(current).strip())
                current = []
            else:
                current.append(ch)
        if current:
            parts.append("".join(current).strip())

        for part in parts:
            part = part.strip().rstrip(";").strip()
            if not part:
                continue
            name, addr = parseaddr(part)
            if not name and not addr:
                continue
            yield EmailIdentity(self.manager, name, addr or part)
