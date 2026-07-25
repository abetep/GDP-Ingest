"""Paso 3 — CALIDAD (solo fotos y páginas degradadas).

Preproceso real con OpenCV cuando está disponible:

  1. *Detección del documento*: el papel es el mayor cuadrilátero claro de la
     escena; si ocupa casi todo el encuadre (escaneo plano) no se toca.
  2. *Corrección de perspectiva*: transformada proyectiva a vista cenital.
  3. *Normalización de iluminación*: divide por el fondo estimado para
     eliminar sombras laterales y viñeteado.

La imagen corregida se guarda como derivado temporal y queda enlazada en
``page.corrected_image_path`` para que el paso OCR la use en lugar del
original. En producción ese derivado iría a MinIO junto al original.

OpenCV/NumPy son *opcionales* por diseño — el anexo exige que la captura
continúe aunque la aceleración no esté: si faltan, el paso se marca como
omitido y la página sigue su curso hacia el OCR degradado.
"""
from __future__ import annotations

import os
import tempfile

from .imaging import render_page_image
from .models import Document, Page, PageNature

try:  # OpenCV + NumPy son aceleradores opcionales.
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    _HAS_CV = True
except Exception:  # pragma: no cover - entorno sin OpenCV
    _HAS_CV = False

# Si el documento detectado cubre más que esto, es un escaneo plano: no se
# corrige perspectiva (solo iluminación).
_FULL_FRAME_RATIO = 0.90


def _order_corners(pts: "np.ndarray") -> "np.ndarray":
    """Ordena 4 esquinas como sup-izq, sup-der, inf-der, inf-izq."""
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array(
        [pts[np.argmin(s)], pts[np.argmin(d)],
         pts[np.argmax(s)], pts[np.argmax(d)]],
        dtype=np.float32,
    )


def _dewarp(bgr: "np.ndarray", page: Page) -> "np.ndarray":
    """Corrige perspectiva si el papel no ocupa todo el encuadre."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, thresh = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(
        thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    if not contours:
        return bgr
    paper = max(contours, key=cv2.contourArea)
    frame_area = bgr.shape[0] * bgr.shape[1]
    if cv2.contourArea(paper) >= _FULL_FRAME_RATIO * frame_area:
        return bgr  # escaneo plano: nada que corregir

    peri = cv2.arcLength(paper, True)
    quad = cv2.approxPolyDP(paper, 0.02 * peri, True)
    if len(quad) != 4:
        quad = cv2.boxPoints(cv2.minAreaRect(paper)).reshape(-1, 1, 2)

    corners = _order_corners(quad.reshape(4, 2).astype(np.float32))
    tl, tr, br, bl = corners
    width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    if width < 50 or height < 50:
        return bgr  # detección espuria: no arriesgar
    matrix = cv2.getPerspectiveTransform(
        corners,
        np.array([[0, 0], [width, 0], [width, height], [0, height]],
                 dtype=np.float32),
    )
    page.quality_notes.append("opencv: perspectiva corregida")
    return cv2.warpPerspective(bgr, matrix, (width, height))


def _normalize_illumination(bgr: "np.ndarray") -> "np.ndarray":
    """Elimina sombras y viñeteado dividiendo por el fondo estimado."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    background = cv2.medianBlur(cv2.dilate(gray, np.ones((7, 7), np.uint8)), 21)
    return cv2.divide(gray, background, scale=255)


def _enhance_page(document: Document, page: Page) -> None:
    image = render_page_image(document, page)
    if image is None:
        page.quality_notes.append("sin-imagen: no se pudo renderizar la página")
        page.quality_score = 0.3
        return

    bgr = cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    corrected = _dewarp(bgr, page)
    normalized = _normalize_illumination(corrected)
    page.quality_notes.append("opencv: iluminación normalizada")

    # Derivado temporal para el OCR (en producción: MinIO, junto al original).
    handle, path = tempfile.mkstemp(
        prefix=f"gdp_q_{document.doc_id[:8]}_p{page.number}_", suffix=".png"
    )
    os.close(handle)
    cv2.imwrite(path, normalized)
    page.corrected_image_path = path


def enhance(document: Document) -> Document:
    """Aplica (o registra la omisión de) el preproceso de calidad."""
    for page in document.pages:
        if page.nature not in (PageNature.SCANNED, PageNature.LOW_QUALITY):
            continue
        if not _HAS_CV:
            page.quality_notes.append(
                "opencv-no-disponible: preproceso omitido, se continúa en degradado"
            )
            # Sin métricas de imagen no podemos afirmar buena calidad.
            page.quality_score = 0.5
            continue
        _enhance_page(document, page)
        if page.quality_score < 0.35:
            page.quality_notes.append(
                "calidad-bajo-umbral: alerta emitida al Cockpit"
            )
    return document


def opencv_available() -> bool:
    return _HAS_CV
