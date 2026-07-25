"""Renderizado de páginas a imagen, compartido por CALIDAD y OCR.

Un único punto donde una página (de PDF o de imagen suelta) se convierte en
imagen PIL a resolución de OCR (300–400 DPI). PyMuPDF y Pillow son opcionales:
si faltan, se devuelve ``None`` y los pasos consumidores degradan.
"""
from __future__ import annotations

from .models import Document, Page


def render_page_image(document: Document, page: Page, dpi: int = 350):
    """Devuelve la página como imagen PIL, o ``None`` si no es posible."""
    try:
        from PIL import Image  # type: ignore
    except Exception:  # pragma: no cover - entorno sin Pillow
        return None

    if document.mime != "application/pdf":
        try:
            return Image.open(document.source_path)
        except Exception:
            return None

    try:
        import fitz  # type: ignore
    except Exception:  # pragma: no cover - entorno sin PyMuPDF
        return None
    try:
        doc = fitz.open(document.source_path)
        fpage = doc.load_page(page.number - 1)
        pix = fpage.get_pixmap(dpi=dpi)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        doc.close()
        return img
    except Exception:
        return None
