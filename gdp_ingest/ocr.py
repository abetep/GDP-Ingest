"""Paso 4 — OCR (para páginas sin texto nativo).

Jerarquía de motores fiel al anexo:

  1. Texto nativo (PyMuPDF)  — resuelto ya en ANÁLISIS, no se toca aquí.
  2. PaddleOCR / PP-Structure — motor principal, si está instalado.
  3. Tesseract               — fallback rule-based.
  4. Reglas degradadas       — sin motor: la página queda marcada y el pipeline
                                continúa con lo que haya. "La IA acelera, nunca
                                es requisito."

Todos los motores por encima del degradado son opcionales; el import es
perezoso y tolerante a fallos para que el paquete funcione en cualquier
entorno.
"""
from __future__ import annotations

from .models import Document, OCREngine, Page, PageNature


def _try_paddle(page: Page, pil_image) -> bool:  # pragma: no cover - opcional
    try:
        from paddleocr import PaddleOCR  # type: ignore
    except Exception:
        return False
    try:
        engine = PaddleOCR(use_angle_cls=True, lang="es", show_log=False)
        result = engine.ocr(pil_image, cls=True)
        lines = [ln[1][0] for block in result for ln in block]
        page.text = "\n".join(lines)
        page.engine = OCREngine.PADDLE
        return True
    except Exception:
        return False


def _try_tesseract(page: Page, pil_image) -> bool:  # pragma: no cover - opcional
    try:
        import pytesseract  # type: ignore
    except Exception:
        return False
    try:
        page.text = pytesseract.image_to_string(pil_image, lang="spa").strip()
        page.engine = OCREngine.TESSERACT
        page.confidence = 0.75
        return True
    except Exception:
        return False


def _render_page_image(document: Document, page: Page):  # pragma: no cover
    """Rasteriza la página a imagen PIL a 300–400 DPI para el OCR."""
    try:
        import fitz  # type: ignore
        from PIL import Image  # type: ignore
    except Exception:
        return None
    if document.mime != "application/pdf":
        try:
            return Image.open(document.source_path)
        except Exception:
            return None
    try:
        doc = fitz.open(document.source_path)
        fpage = doc.load_page(page.number - 1)
        pix = fpage.get_pixmap(dpi=350)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        doc.close()
        return img
    except Exception:
        return None


def run_ocr(document: Document) -> Document:
    """Transcribe las páginas que aún no tienen texto (escaneos, fotos)."""
    for page in document.pages:
        if page.text:  # ya resuelto por texto nativo
            continue
        if page.nature in (PageNature.EMPTY,):
            continue

        image = _render_page_image(document, page)
        if image is not None:
            if _try_paddle(page, image):
                continue
            if _try_tesseract(page, image):
                continue

        # Modo degradado: sin motor de OCR disponible.
        page.engine = OCREngine.RULES
        page.confidence = 0.0
        if "sin-ocr" not in " ".join(page.quality_notes):
            page.quality_notes.append(
                "sin-ocr: ningún motor disponible, continúa en modo reglas"
            )
    return document


def ocr_mode(document: Document) -> str:
    """Resumen del modo OCR efectivo del documento (para el ledger)."""
    engines = {p.engine for p in document.pages if p.nature != PageNature.EMPTY}
    if OCREngine.PADDLE in engines:
        return "paddle"
    if OCREngine.TESSERACT in engines:
        return "tesseract"
    if engines == {OCREngine.NATIVE}:
        return "native"
    if OCREngine.RULES in engines:
        return "degraded"
    return "native"
