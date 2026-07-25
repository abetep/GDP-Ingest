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


# Si PaddleOCR falla una vez (p. ej. sin modelos por red restringida), no se
# reintenta en cada página: el documento entero degrada al siguiente motor.
_PADDLE_UNAVAILABLE = False


def _try_paddle(page: Page, pil_image) -> bool:  # pragma: no cover - opcional
    global _PADDLE_UNAVAILABLE
    if _PADDLE_UNAVAILABLE:
        return False
    try:
        from paddleocr import PaddleOCR  # type: ignore
    except Exception:
        _PADDLE_UNAVAILABLE = True
        return False
    try:  # API 3.x: predict() sobre array/ruta, resultado con rec_texts.
        import numpy as np  # type: ignore

        engine = PaddleOCR(lang="es", use_doc_orientation_classify=False,
                           use_doc_unwarping=False,
                           use_textline_orientation=False)
        results = engine.predict(np.array(pil_image.convert("RGB")))
        lines = [t for r in results for t in r["rec_texts"]]
        page.text = "\n".join(lines)
        page.engine = OCREngine.PADDLE
        return True
    except Exception:
        pass
    try:  # API 2.x: ocr() clásico.
        engine = PaddleOCR(use_angle_cls=True, lang="es", show_log=False)
        result = engine.ocr(pil_image, cls=True)
        lines = [ln[1][0] for block in result for ln in block]
        page.text = "\n".join(lines)
        page.engine = OCREngine.PADDLE
        return True
    except Exception:
        _PADDLE_UNAVAILABLE = True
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


def _page_image(document: Document, page: Page):  # pragma: no cover
    """Imagen para el OCR: el derivado corregido por CALIDAD si existe."""
    if page.corrected_image_path:
        try:
            from PIL import Image  # type: ignore

            return Image.open(page.corrected_image_path)
        except Exception:
            pass
    from .imaging import render_page_image

    return render_page_image(document, page)


def run_ocr(document: Document) -> Document:
    """Transcribe las páginas que aún no tienen texto (escaneos, fotos)."""
    for page in document.pages:
        if page.text:  # ya resuelto por texto nativo
            continue
        if page.nature in (PageNature.EMPTY,):
            continue

        image = _page_image(document, page)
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
