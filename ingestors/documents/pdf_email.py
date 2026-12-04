import logging

from ingestors.support.email import EmailSupport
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
            identities = self.get_identities(raw.split(";"))
            self.apply_identities(email_entity, identities, eprop, lprop)

        email_entity.add("proof", pages_entity.id)

        self.manager.emit_entity(email_entity)
