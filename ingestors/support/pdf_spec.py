import re
import unicodedata
from datetime import datetime
from email.utils import parsedate_to_datetime
from functools import cache, cached_property
from pathlib import Path
from typing import Literal, Optional

import yaml
from followthemoney import model
from pydantic import BaseModel, ConfigDict, Field, model_validator

SPECS_PATH = Path(__file__).parent.parent / "specs" / "pdf"

# The header block has to start within this many non-blank lines.
HEADER_LINES = 20

# Any line containing @, < or > while inside an address field is a continuation.
_ADDR_CONTINUATION_RE = re.compile(r"[@<>]")

# PDF reflows addresses by inserting spaces mid-token and splitting HTML entities.
# Covers: "& gt;" "& lt;" "&g t;" and whitespace inside <...>.
_HTML_ENTITY = re.compile(r"&\s*(?:g\s*t|l\s*t|a\s*m\s*p)\s*;")
_BRACKETED = re.compile(r"<[^<>]*>")
_ENTITIES = {"&gt;": ">", "&lt;": "<", "&amp;": "&"}


def clean_address(value: str) -> str:
    """Remove whitespace injected into email addresses by PDF reflow."""
    value = _HTML_ENTITY.sub(lambda m: _ENTITIES["".join(m.group(0).split())], value)
    return _BRACKETED.sub(lambda m: "".join(m.group(0).split()), value)


def parse_date(value: str, formats: list[str]) -> datetime | str:
    """RFC 2822 first, then `formats`, else the raw string."""
    try:
        return parsedate_to_datetime(value)
    except Exception:
        pass
    for fmt in formats:
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            pass
    return value


def _norm(label: str) -> str:
    # page text is NFKD-normalised on extraction
    return unicodedata.normalize("NFKD", label).lower()


def _label_re(labels) -> re.Pattern:
    return re.compile(
        r"^\s*(" + "|".join(re.escape(_norm(k)) for k in labels) + r")\s*:\s*(.*)",
        re.IGNORECASE,
    )


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    labels: list[str] = Field(min_length=1)
    type: Literal["text", "date", "address"] = "text"
    property: Optional[str] = None
    entity_property: Optional[str] = None
    score: int = 0
    required: bool = False
    formats: list[str] = []


class PdfSpec(BaseModel):
    """A labelled header block followed by a body, mapped onto one entity."""

    model_config = ConfigDict(extra="forbid")

    name: str
    schema_: str = Field(alias="schema")
    pages: int = Field(4, ge=1)
    threshold: int = 0
    reject: list[str] = []
    body: Optional[str] = None
    fields: dict[str, FieldSpec]

    @model_validator(mode="after")
    def _check_model(self):
        schema = model.get(self.schema_)
        if schema is None:
            raise ValueError(f"{self.name}: unknown schema {self.schema_!r}")
        props = [self.body]
        for field in self.fields.values():
            props.extend((field.property, field.entity_property))
        for prop in props:
            if prop is not None and schema.get(prop) is None:
                raise ValueError(f"{self.name}: {self.schema_} has no {prop!r}")
        return self

    @cached_property
    def _labels(self) -> dict[str, str]:
        return {
            _norm(label): name
            for name, field in self.fields.items()
            for label in field.labels
        }

    @cached_property
    def _label_re(self) -> re.Pattern:
        return _label_re(self._labels)

    @cached_property
    def _reject_re(self) -> Optional[re.Pattern]:
        return _label_re(self.reject) if self.reject else None

    def _continues(self, name: str, value: list[str], line: str, gap: bool) -> bool:
        address = self.fields[name].type == "address" and bool(
            _ADDR_CONTINUATION_RE.search(line)
        )
        if gap:
            # past a blank line only an address list that was left open goes on
            return address and bool(value) and value[-1].endswith((";", ","))
        return address or line.startswith(" ")

    def _scan(
        self, lines: list[str], start: int, limit: int
    ) -> Optional[tuple[dict[str, list[str]], int]]:
        """Find the next labelled header block from `start` on.

        Returns its raw fields and the index of the first line after it, or
        None if a `reject` label comes first. Continuation lines (leading
        whitespace, or address characters inside an address field) are
        appended to the previous field. The block ends at an unlabelled line
        or at a blank line, unless that follows a continuation line: then it
        only goes on with a new label or the rest of an address list.
        """
        fields: dict[str, list[str]] = {}
        current: Optional[str] = None
        continuation = gap = False

        for idx in range(start, len(lines)):
            line = lines[idx]
            if not line.strip():
                if fields and not continuation:
                    return fields, idx + 1
                continuation = False
                gap = bool(fields)
                continue
            if not fields and idx > limit:
                break
            if self._reject_re is not None and self._reject_re.match(line):
                return None

            m = self._label_re.match(line)
            name = self._labels[m.group(1).lower()] if m else None
            # a known label past a blank line is a quoted header in the body
            if name is not None and not (gap and name in fields):
                current = name
                fields.setdefault(current, [])
                if value := m.group(2).strip():
                    fields[current].append(value)
                continuation = False
            elif (
                name is None
                and current
                and self._continues(current, fields[current], line, gap)
            ):
                if fields[current]:
                    fields[current][-1] += " " + line.strip()
                else:
                    fields[current].append(line.strip())
                continuation = True
            elif fields:
                return fields, idx
            gap = False

        return fields, len(lines)

    def _values(self, raw: dict[str, list[str]]) -> Optional[tuple[int, dict]]:
        score = sum(self.fields[name].score for name in raw)
        if score < self.threshold:
            return None

        values = {}
        for name, parts in raw.items():
            field = self.fields[name]
            value = " ".join(parts).strip()
            if field.type == "address":
                value = clean_address(value)
                if value == "<>":
                    value = ""
            if not value:
                continue
            if field.type == "date":
                value = parse_date(value, field.formats)
            values[name] = value

        if any(f.required and n not in values for n, f in self.fields.items()):
            return None
        return score, values

    def parse(self, text: str) -> Optional[tuple[int, dict, str]]:
        """Return (score, values, body) if the text matches this spec.

        Values are cleaned per field type: address fields of PDF reflow, date
        fields parsed. Fields without a value are left out.
        """
        lines = unicodedata.normalize("NFKD", text).splitlines()
        nonblank = [idx for idx, line in enumerate(lines) if line.strip()]
        limit = nonblank[:HEADER_LINES][-1] if nonblank else 0

        start = 0
        while block := self._scan(lines, start, limit):
            raw, start = block
            if not raw:
                break
            if result := self._values(raw):
                return *result, "\n".join(lines[start:]).strip()
        return None


def _read(path: Path) -> PdfSpec:
    with open(path) as fh:
        return PdfSpec.model_validate(yaml.safe_load(fh))


@cache
def load_specs(extra_dir: Optional[Path] = None) -> list[PdfSpec]:
    """Bundled specs, then those in `extra_dir`, which replace same-named ones."""
    specs = {}
    for directory in (SPECS_PATH, extra_dir):
        if directory is None:
            continue
        directory = Path(directory)
        if not directory.is_dir():
            raise NotADirectoryError(f"PDF specs path: {directory}")
        for path in sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")]):
            spec = _read(path)
            specs[spec.name] = spec
    return list(specs.values())


def match(specs: list[PdfSpec], page_texts: list[str]):
    """Return (spec, values, body) of the highest scoring matching spec.

    The header is looked for in the first `pages` of a spec, the body runs
    to the end of the document.
    """
    best = None
    for spec in specs:
        result = spec.parse("\n".join(page_texts[: spec.pages]))
        if result is not None and (best is None or result[0] > best[0]):
            score, values, body = result
            body = "\n".join([body, *page_texts[spec.pages :]]).strip()
            best = (score, spec, values, body)
    if best is not None:
        return best[1:]
    return None
