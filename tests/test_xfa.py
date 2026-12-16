import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pymupdf
from pypdfium2 import PDFIUM_INFO

from ingestors.support.pdf import PDFSupport
from ingestors.support.xfa import is_xfa, render_xfa_to_pdf
from tests.support import TestCase

FIXTURES = Path(__file__).parent / "fixtures"
HAS_XFA = "XFA" in PDFIUM_INFO.flags


class IsXfaTest(unittest.TestCase):
    def test_xfa_pdf_detected(self):
        with pymupdf.open(str(FIXTURES / "minimal-xfa.pdf")) as doc:
            self.assertTrue(is_xfa(doc))

    def test_inline_acroform_detected(self):
        with pymupdf.open() as doc:
            doc.new_page()
            doc.xref_set_key(doc.pdf_catalog(), "AcroForm", "<</XFA[(a)(b)]>>")
            self.assertTrue(is_xfa(doc))

    def test_non_xfa_pdf_not_detected(self):
        with pymupdf.open(str(FIXTURES / "readme.pdf")) as doc:
            self.assertFalse(is_xfa(doc))


class RenderXfaTest(unittest.TestCase):
    def render(self, name: str) -> tuple[bool, int]:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.pdf"
            if not render_xfa_to_pdf(FIXTURES / name, out):
                return False, 0
            with pymupdf.open(str(out)) as doc:
                return True, len(doc)

    def test_returns_false_when_pdfium_lacks_xfa(self):
        info = SimpleNamespace(flags=())
        with patch("ingestors.support.xfa.PDFIUM_INFO", info):
            self.assertEqual(self.render("minimal-xfa.pdf"), (False, 0))

    @unittest.skipUnless(HAS_XFA, "pypdfium2 built without XFA")
    def test_render(self):
        # more than once: pdfium can't be initialized again after a shutdown
        for _ in range(2):
            self.assertEqual(self.render("minimal-xfa.pdf"), (True, 1))

    @unittest.skipUnless(HAS_XFA, "pypdfium2 built without XFA")
    def test_returns_false_for_broken_file(self):
        self.assertEqual(self.render("empty.pdf"), (False, 0))


class XfaIngestTest(TestCase):
    def assertPages(self, name: str):
        fixture_path, entity = self.fixture(name)
        self.manager.ingest(fixture_path, entity)
        self.assertSuccess(entity)
        self.assertEqual(entity.schema.name, "Pages")
        pages = [e for e in self.get_emitted() if e.schema.name == "Page"]
        self.assertGreaterEqual(len(pages), 1)
        return entity

    def test_xfa_pdf_ingested_as_pages(self):
        # with or without XFA support, in the latter case from the placeholder
        entity = self.assertPages("minimal-xfa.pdf")
        self.assertEqual(bool(entity.get("pdfHash")), HAS_XFA)

    @unittest.skipUnless(HAS_XFA, "pypdfium2 built without XFA")
    def test_xfa_placeholder_pages_not_extracted(self):
        extract = PDFSupport.pdf_extract_page
        with patch.object(
            PDFSupport, "pdf_extract_page", autospec=True, side_effect=extract
        ) as mock:
            self.assertPages("minimal-xfa.pdf")
        self.assertEqual(mock.call_count, 1)

    def test_non_xfa_pdf_unaffected(self):
        entity = self.assertPages("readme.pdf")
        self.assertFalse(entity.get("pdfHash"))
