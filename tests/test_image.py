from unittest import mock

from ftmq.store.memory import MemoryStore
from PIL import Image

from ingestors.support.ocr import get_ocr_service
from tests.support import TestCase


class ImageIngestorTest(TestCase):
    def test_match(self):
        fixture_path, entity = self.fixture("image.svg")
        self.manager.ingest(fixture_path, entity)
        self.assertEqual(entity.first("mimeType"), "image/svg+xml")

    def test_ingest_on_svg(self):
        fixture_path, entity = self.fixture("image.svg")
        self.manager.ingest(fixture_path, entity)

        self.assertIn("TEST", entity.first("bodyText"))
        self.assertEqual(entity.first("processingStatus"), self.manager.STATUS_SUCCESS)

    def test_ocr_timeout(self):
        service = get_ocr_service()
        with open(self.fixture("regression_jpg.jpg")[0], "rb") as fh:
            data = fh.read()
        with mock.patch.object(service.settings, "ocr_timeout", 0.001):
            self.assertIsNone(service.extract_text(data, languages=[]))
        self.assertIn("Debian -- Packages", service.extract_text(data, languages=[]))

    def test_ocr_max_pixels(self):
        service = get_ocr_service()
        with mock.patch.object(service.settings, "ocr_max_pixels", 10_000):
            image = service.limit_size(Image.new("L", (400, 100)))
            self.assertEqual(image.size, (200, 50))
            image = service.limit_size(Image.new("L", (100, 100)))
            self.assertEqual(image.size, (100, 100))

    def test_tesseract_ocr_regression(self):
        """This test is meant to catch a regression in the OCR behaviour
        described in this PR: https://github.com/alephdata/ingest-file/pull/585"""
        test_data = {
            "jpeg": {
                "file": "regression_jpg.jpg",
                "content": "Debian -- Packages",
                "mime_type": "image/jpeg",
            },
            "gif": {
                "file": "regression_gif.gif",
                "content": "This is text inside a GIF image",
                "mime_type": "image/gif",
            },
            "tiff": {
                "file": "regression_tiff.tiff",
                "content": "Debian -- Packages",
                "mime_type": "image/tiff",
            },
            "webp": {
                "file": "regression_webp.webp",
                "content": "Debian -- Packages",
                "mime_type": "image/webp",
            },
            "openjpeg": {
                "file": "regression_openjpeg.jp2",
                "content": "Debian -- Packages",
                "mime_type": "image/jp2",
            },
        }

        for test_image_type in test_data:
            # flush store for emitted test assertion to not fail (see self.get_emitted)
            self.manager.emitted = MemoryStore()
            fixture_path, entity = self.fixture(test_data[test_image_type]["file"])
            self.manager.ingest(fixture_path, entity)

            emitted_image_entities = [
                x
                for x in self.get_emitted()
                if "mimeType" in x.properties and "image" in x.first("mimeType")
            ]

            # Have entities been emitted with a mime type that contains "image"?
            self.assertTrue(
                len(emitted_image_entities) != 0,
                f"Test failed for {test_data[test_image_type]['file']}",
            )
            image_entity = emitted_image_entities.pop()

            # Is the mimeType correct?
            self.assertEqual(
                image_entity.first("mimeType"),
                test_data[test_image_type]["mime_type"],
                f"Test failed for {test_data[test_image_type]['file']}",
            )

            # Is the processing status of the entity == SUCCESS?
            self.assertEqual(
                image_entity.first("processingStatus"),
                self.manager.STATUS_SUCCESS,
                f"Test failed for {test_data[test_image_type]['file']}",
            )

            # Does either the bodyText prop or the indexText prop contain
            # the text resulted from OCR?
            text = image_entity.first("bodyText") or image_entity.first("indexText")
            self.assertIsNotNone(
                text,
                f"No OCR text at all for {test_data[test_image_type]['file']}",
            )
            self.assertIn(
                test_data[test_image_type]["content"],
                text,
                f"Test failed for {test_data[test_image_type]['file']}",
            )
