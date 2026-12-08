import unicodedata
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from ingestors.documents.pdf_spec import PDFSpecEnricher
from ingestors.settings import Settings
from ingestors.support.pdf_spec import load_specs, match
from tests.support import TestCase

EMAIL = """Von: Jane Doe <jane@example.com>
An: John Roe <john@example.com>; Max Muster <max@example.org>
Cc: Erika <erika@example.net>
Datum: 2024/03/05 14:30
Subject: Quarterly figures
  and outlook
Attachments: figures.xlsx

Hi John,
please find the figures attached.
"""

CALENDAR = """Subject: Weekly sync
Start: 2024/03/05 14:30
End: 2024/03/05 15:00
Von: Jane Doe <jane@example.com>
An: John Roe <john@example.com>

Agenda
"""

# address overflow on a new page loses its indentation, reflow splits tokens
REFLOW = """Von: Jane Doe & lt;jane@exa mple.com& gt;
An: John Roe <john@example.com>;
Max Muster <max@exa mple.org>
Subject: Reflow
Datum: not a date

Body
"""

MEMO_SPEC = """
name: memo
schema: Document
threshold: 2
body: bodyText
fields:
  title: {labels: [memo], property: title, score: 2, required: true}
  date: {labels: [dated], type: date, property: date}
"""


class PdfSpecTest(TestCase):
    def setUp(self):
        super().setUp()
        load_specs.cache_clear()

    def write_spec(self, name, content) -> Path:
        directory = Path(self.tmp_dir) / "specs"
        directory.mkdir(exist_ok=True)
        (directory / name).write_text(content)
        return directory

    def test_email(self):
        spec, values, body = match(load_specs(), [EMAIL])
        self.assertEqual(spec.name, "outlook-email")
        self.assertEqual(values["from"], "Jane Doe <jane@example.com>")
        self.assertIn("max@example.org", values["to"])
        self.assertEqual(values["subject"], "Quarterly figures and outlook")
        self.assertEqual(values["date"], datetime(2024, 3, 5, 14, 30))
        self.assertTrue(body.startswith("Hi John,"))
        self.assertNotIn("figures.xlsx", body)

    def test_calendar_rejected(self):
        self.assertIsNone(match(load_specs(), [CALENDAR]))

    def test_reflow(self):
        _, values, body = match(load_specs(), [REFLOW])
        self.assertEqual(values["from"], "Jane Doe <jane@example.com>")
        self.assertIn("Max Muster <max@example.org>", values["to"])
        self.assertEqual(values["date"], "not a date")
        self.assertEqual(body, "Body")

    def test_prose(self):
        # label words without a colon, and no sender
        text = "  An overview of the market\n  Subject to change without notice\n"
        self.assertIsNone(match(load_specs(), [text]))
        text = "An: John Roe <john@example.com>\nSubject: Offer\n\nBody"
        self.assertIsNone(match(load_specs(), [text]))

    def test_body_not_rejected(self):
        text = EMAIL + "End of quarter figures attached.\nEnd: of story\n"
        _, _, body = match(load_specs(), [text])
        self.assertIn("End: of story", body)

    def test_header_end(self):
        # a blank line after a wrapped subject closes the header
        text = EMAIL.replace("Attachments: figures.xlsx\n", "")
        text = text.replace("Hi John,", "An: quoted <quoted@example.com>\n  Hi John,")
        _, values, body = match(load_specs(), [text])
        self.assertEqual(values["subject"], "Quarterly figures and outlook")
        self.assertNotIn("quoted", values["to"])
        self.assertTrue(body.startswith("An: quoted"))

    def test_leading_lines(self):
        text = "An: Nguyen\nPage 1\n" + EMAIL
        _, values, _ = match(load_specs(), [text])
        self.assertEqual(values["from"], "Jane Doe <jane@example.com>")
        self.assertIsNone(match(load_specs(), ["line\n" * 20 + EMAIL]))

    def test_address_spaces(self):
        text = EMAIL.replace("John Roe <john@example.com>", "Jane Doe jane@example.com")
        text = text.replace("Jane Doe <jane@example.com>", "A @ B &\tlt;a@b .com&\tgt;")
        _, values, _ = match(load_specs(), [text])
        self.assertEqual(values["from"], "A @ B <a@b.com>")
        self.assertIn("Jane Doe jane@example.com;", values["to"])

    def test_body_pages(self):
        _, _, body = match(load_specs(), [EMAIL, "2", "3", "4", "page five"])
        self.assertTrue(body.endswith("page five"))

    def test_normalized_labels(self):
        spec = MEMO_SPEC.replace("labels: [memo]", "labels: [Empfänger]")
        directory = self.write_spec("memo.yml", spec)
        text = unicodedata.normalize("NFKD", "Empfänger: John\n\nBody")
        spec, values, _ = match(load_specs(directory), [text])
        self.assertEqual(values["title"], "John")

    def test_required(self):
        text = EMAIL.replace("Subject: Quarterly figures", "Subject:")
        text = text.replace("  and outlook\n", "")
        self.assertIsNone(match(load_specs(), [text]))
        self.assertIsNone(match(load_specs(), ["Hello world\n\nNo header"]))

    def test_extra_specs(self):
        directory = self.write_spec("memo.yml", MEMO_SPEC)
        text = "MEMO: Budget\nDated: Tue, 05 Mar 2024 14:30:00 +0000\n\nCut costs."
        spec, values, body = match(load_specs(directory), [text])
        self.assertEqual(spec.name, "memo")
        self.assertEqual(values["title"], "Budget")
        self.assertEqual(body, "Cut costs.")
        # the bundled spec is still there
        spec, _, _ = match(load_specs(directory), [EMAIL])
        self.assertEqual(spec.name, "outlook-email")

    def test_override(self):
        directory = self.write_spec(
            "outlook.yml", MEMO_SPEC.replace("name: memo", "name: outlook-email")
        )
        specs = load_specs(directory)
        self.assertEqual([s.name for s in specs], ["outlook-email"])
        self.assertEqual(specs[0].schema_, "Document")

    def test_invalid_spec(self):
        directory = self.write_spec(
            "bad.yml", MEMO_SPEC.replace("property: title", "property: nope")
        )
        with self.assertRaises(ValidationError):
            load_specs(directory)

    def test_strict_spec(self):
        for old, new in (
            ("threshold: 2", "treshold: 2"),
            ("required: true", "require: true"),
            ("labels: [memo]", "labels: []"),
            ("threshold: 2", "pages: 0"),
        ):
            load_specs.cache_clear()
            directory = self.write_spec("bad.yml", MEMO_SPEC.replace(old, new))
            with self.assertRaises(ValidationError):
                load_specs(directory)

    def test_specs_path(self):
        with self.assertRaises(NotADirectoryError):
            load_specs(Path(self.tmp_dir) / "missing")
        self.assertIsNone(Settings(pdf_specs_path="").pdf_specs_path)
        directory = self.write_spec("memo.yaml", MEMO_SPEC)
        self.write_spec("other.yaml.html", "nope")
        self.assertEqual(len(load_specs(directory)), 2)

    def test_enrich_names(self):
        text = EMAIL.replace("Jane Doe <jane@example.com>", "Jane Doe")
        text = text.replace(
            "John Roe <john@example.com>", "Roe, John <john@example.com>"
        )
        pdf = self.manager.make_entity("Pages")
        pdf.make_id("printed-email")
        pdf.context = {"role_id": 4}
        pdf.add("ancestors", "folder")
        PDFSpecEnricher(self.manager).enrich(pdf, [text])

        email = [e for e in self.manager.entities if e.schema.name == "Email"][0]
        self.assertEqual(email.get("from"), ["Jane Doe"])
        self.assertEqual(email.get("emitters"), [])
        self.assertIn("Roe, John <john@example.com>", email.get("to"))
        self.assertIn("Jane Doe", email.get("namesMentioned"))
        self.assertIn("Roe, John", email.get("namesMentioned"))
        self.assertEqual(email.context["role_id"], 4)
        self.assertEqual(email.get("parent"), [pdf.id])
        self.assertEqual(email.get("ancestors"), ["folder", pdf.id])

    def test_enrich(self):
        pdf = self.manager.make_entity("Pages")
        pdf.make_id("printed-email")
        PDFSpecEnricher(self.manager).enrich(pdf, [EMAIL])

        emails = [e for e in self.manager.entities if e.schema.name == "Email"]
        self.assertEqual(len(emails), 1)
        email = emails[0]
        self.assertEqual(email.get("proof"), [pdf.id])
        self.assertEqual(email.get("subject"), ["Quarterly figures and outlook"])
        self.assertIn("please find the figures attached.", email.first("bodyText"))
        self.assertEqual(len(email.get("emitters")), 1)
        self.assertEqual(len(email.get("recipients")), 3)
        self.assertIn("jane@example.com", email.get("emailMentioned"))
