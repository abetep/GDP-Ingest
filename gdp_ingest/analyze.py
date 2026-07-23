"""Paso 2 — ANÁLISIS (y paso 4 OCR para texto nativo).

PyMuPDF decide la ruta de cada página: digital, escaneada, híbrida o de baja
calidad. Es la bifurcación que evita "OCR innecesario" en PDFs digitales (regla
de oro del anexo) y que dirige lo demás al circuito de OCR.

Para páginas digitales el texto nativo se extrae aquí mismo, con coordenadas
conservadas por bloque. Las páginas sin capa de texto se marcan para el paso
OCR. Si PyMuPDF no está disponible se degrada a un análisis por extensión.
"""
from __future__ import annotations

from .models import Document, OCREngine, Page, PageNature, TextBlock

try:  # PyMuPDF es el motor de análisis; si falta, degradamos.
    import fitz  # type: ignore

    _HAS_FITZ = True
except Exception:  # pragma: no cover - entorno sin PyMuPDF
    _HAS_FITZ = False


# Umbrales de decisión de naturaleza de página.
_MIN_DIGITAL_CHARS = 40      # menos texto que esto: no es una página digital
_HYBRID_IMG_COVERAGE = 0.35  # cobertura de imagen que delata página híbrida


def _page_image_coverage(page: "fitz.Page") -> float:
    """Fracción del área de la página cubierta por imágenes rasterizadas."""
    page_area = abs(page.rect.width * page.rect.height) or 1.0
    covered = 0.0
    for img in page.get_images(full=True):
        for rect in page.get_image_rects(img[0]):
            covered += abs(rect.width * rect.height)
    return min(covered / page_area, 1.0)


def _classify_nature(char_count: int, img_coverage: float) -> PageNature:
    has_text = char_count >= _MIN_DIGITAL_CHARS
    has_image = img_coverage >= _HYBRID_IMG_COVERAGE
    if has_text and has_image:
        return PageNature.HYBRID
    if has_text:
        return PageNature.DIGITAL
    if has_image:
        return PageNature.SCANNED
    return PageNature.EMPTY


def analyze(document: Document) -> Document:
    """Puebla ``document.pages`` con naturaleza, texto nativo y coordenadas."""
    if not _HAS_FITZ or document.mime != "application/pdf":
        # Imágenes sueltas o entorno sin PyMuPDF: una única página escaneada.
        document.pages = [Page(number=1, nature=PageNature.SCANNED)]
        return document

    doc = fitz.open(document.source_path)
    pages: list[Page] = []
    for index in range(doc.page_count):
        fpage = doc.load_page(index)
        text_dict = fpage.get_text("dict")
        native_text = fpage.get_text("text").strip()
        coverage = _page_image_coverage(fpage)
        nature = _classify_nature(len(native_text), coverage)

        page = Page(
            number=index + 1,
            nature=nature,
            width=fpage.rect.width,
            height=fpage.rect.height,
        )

        if nature in (PageNature.DIGITAL, PageNature.HYBRID):
            page.engine = OCREngine.NATIVE
            page.text = native_text
            for block in text_dict.get("blocks", []):
                if "lines" not in block:
                    continue
                btext = " ".join(
                    span["text"]
                    for line in block["lines"]
                    for span in line.get("spans", [])
                ).strip()
                if btext:
                    page.blocks.append(
                        TextBlock(text=btext, bbox=tuple(block["bbox"]))
                    )
        pages.append(page)

    doc.close()
    document.pages = pages
    return document
