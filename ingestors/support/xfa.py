import logging
import threading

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

    with lock:
        try:
            pdf = PdfDocument(file_path)
        except PdfiumError as ex:
            log.warning("pdfium could not load %s: %r", file_path, ex)
            return False
        try:
            # has to happen before any page is loaded
            pdf.init_forms()
            pages = [
                page.render(scale=dpi / 72, may_draw_forms=True).to_pil().convert("RGB")
                for page in pdf
            ]
        finally:
            pdf.close()

    if not pages:
        log.warning("XFA render produced no pages for %s", file_path)
        return False
    pages[0].save(str(out_path), save_all=True, append_images=pages[1:], resolution=dpi)
    return True
