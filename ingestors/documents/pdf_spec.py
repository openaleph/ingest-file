import logging
import re

from ingestors.support.email import EmailIdentity, EmailSupport
from ingestors.support.pdf_spec import PdfSpec, load_specs, match

log = logging.getLogger(__name__)

_MAILBOX = re.compile(r"^([^<>]*)<([^<>]+)>$")


class PDFSpecEnricher(EmailSupport):
    """Emits an entity parsed from PDF text by the best matching spec, linked
    to the PDF via proof."""

    def __init__(self, manager):
        self.manager = manager
        self.specs: list[PdfSpec] = load_specs(manager.settings.pdf_specs_path)

    def apply_addresses(self, entity, field, value: str) -> None:
        for chunk in value.split(";"):
            chunk = chunk.strip()
            if not chunk:
                continue
            if m := _MAILBOX.match(chunk):
                # one mailbox: a comma belongs to the name ("Last, First")
                name = m.group(1).strip(" \"'")
                identities = [EmailIdentity(self.manager, name, m.group(2))]
            else:
                identities = list(self.get_identities(chunk))
            self.apply_identities(
                entity, identities, field.entity_property, field.property
            )
            if all(identity.entity is None for identity in identities):
                # no usable address: keep what was printed
                if field.property is not None:
                    entity.add(field.property, chunk)
                if "@" not in chunk:
                    entity.add("namesMentioned", chunk)

    def enrich(self, pages_entity, page_texts: list[str]) -> None:
        result = match(self.specs, page_texts)
        if result is None:
            return
        spec, values, body = result

        entity = self.manager.make_entity(spec.schema_)
        if entity.schema.is_a("Document"):
            # placed below the PDF, like an attachment
            self.manager.make_child(pages_entity, entity)
        entity.make_id(pages_entity.id, spec.name)
        for name, value in values.items():
            field = spec.fields[name]
            if field.type == "address":
                self.apply_addresses(entity, field, value)
            elif field.property is not None:
                entity.add(field.property, value)
        if spec.body is not None:
            entity.add(spec.body, body)
        entity.add("proof", pages_entity.id)
        self.manager.apply_context(entity, pages_entity)
        self.manager.emit_entity(entity)
