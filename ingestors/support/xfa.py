import io
import logging
import threading

import pymupdf
from pypdfium2 import PDFIUM_INFO, PdfDocument, PdfiumError

log = logging.getLogger(__name__)

# pdfium is not thread safe
lock = threading.Lock()


def is_xfa(pdf_doc) -> bool:
    """Test if a fitz document contains an XFA form."""
    try:
        kind, _ = pdf_doc.xref_get_key(pdf_doc.pdf_catalog(), "AcroForm/XFA")
        return kind != "null"
    except Exception as ex:
        log.warning("Could not test for XFA form: %r", ex)
        return False


def render_xfa_to_pdf(file_path, out_path, dpi: int = 200) -> bool:
    """Render an XFA form into a pdf of page images (no text layer) at
    `out_path`. Returns False if pdfium has no XFA support or can't render."""
    if "XFA" not in PDFIUM_INFO.flags:
        log.warning("pypdfium2 built without XFA support, cannot render XFA form")
        return False

    with pymupdf.open() as out:
        with lock:
            try:
                pdf = PdfDocument(file_path)
            except PdfiumError as ex:
                log.warning("pdfium could not load %s: %r", file_path, ex)
                return False
            try:
                # has to happen before any page is loaded
                pdf.init_forms()
                # page by page: a raw page is ~12 MB at 200 dpi
                for page in pdf:
                    bitmap = page.render(scale=dpi / 72, may_draw_forms=True)
                    image = bitmap.to_pil().convert("RGB")
                    bitmap.close()
                    page.close()
                    buffer = io.BytesIO()
                    image.save(buffer, "JPEG")
                    out_page = out.new_page(
                        width=image.width * 72 / dpi, height=image.height * 72 / dpi
                    )
                    out_page.insert_image(out_page.rect, stream=buffer.getvalue())
            finally:
                pdf.close()

        if not len(out):
            log.warning("XFA render produced no pages for %s", file_path)
            return False
        out.save(str(out_path))
    return True
