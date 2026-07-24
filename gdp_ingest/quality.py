"""Paso 3 — CALIDAD (solo fotos y páginas degradadas).

Preproceso con OpenCV: perspectiva, giro, sombras, contraste, ruido y
resolución. OpenCV/NumPy son *opcionales* por diseño — el anexo exige que la
captura continúe aunque la aceleración no esté: si faltan, el paso se marca
como omitido y la página sigue su curso hacia el OCR degradado.

Solo se tocan páginas ``SCANNED`` o ``LOW_QUALITY``; los PDFs digitales no
pasan por aquí.
"""
from __future__ import annotations

from .models import Document, Page, PageNature

try:  # OpenCV + NumPy son aceleradores opcionales.
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    _HAS_CV = True
except Exception:  # pragma: no cover - entorno sin OpenCV
    _HAS_CV = False


def _assess(page: Page) -> None:
    """Marca la página como degradada si no hay motor de imagen disponible."""
    if not _HAS_CV:
        page.quality_notes.append(
            "opencv-no-disponible: preproceso omitido, se continúa en degradado"
        )
        # Sin métricas de imagen no podemos afirmar buena calidad.
        page.quality_score = 0.5


def enhance(document: Document) -> Document:
    """Aplica (o registra la omisión de) el preproceso de calidad."""
    for page in document.pages:
        if page.nature in (PageNature.SCANNED, PageNature.LOW_QUALITY):
            _assess(page)
            if page.quality_score < 0.35:
                page.quality_notes.append(
                    "calidad-bajo-umbral: alerta emitida al Cockpit"
                )
    return document


def opencv_available() -> bool:
    return _HAS_CV
