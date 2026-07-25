"""Tests del paso CALIDAD: dewarp de fotos y normalización de iluminación.

Requieren OpenCV/NumPy/Pillow; se omiten limpiamente si no están (el CI mínimo
solo instala PyMuPDF y debe seguir en verde — es el modo degradado).
"""
import math
import os
import random

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")
pytest.importorskip("PIL")

from PIL import Image, ImageDraw  # noqa: E402

from gdp_ingest import quality  # noqa: E402
from gdp_ingest.models import Document, Page, PageNature  # noqa: E402


def _make_photo(path: str, tilted: bool = True) -> None:
    """Foto sintética: papel claro con texto sobre mesa oscura."""
    paper = Image.new("L", (400, 600), 245)
    draw = ImageDraw.Draw(paper)
    for i in range(12):
        draw.text((30, 30 + i * 45), f"LINEA {i} TOTAL 18,90", fill=20)

    if not tilted:
        paper.convert("RGB").save(path)
        return

    canvas = Image.new("RGB", (700, 800), (70, 55, 45))
    rotated = paper.rotate(8, expand=True, fillcolor=0)
    mask = Image.new("L", paper.size, 255).rotate(8, expand=True)
    canvas.paste(rotated.convert("RGB"), (120, 80), mask)
    canvas.save(path)


def _photo_document(path: str) -> Document:
    doc = Document(doc_id="q1", source_path=path,
                   filename=os.path.basename(path), mime="image/png")
    doc.pages = [Page(number=1, nature=PageNature.SCANNED)]
    return doc


class TestQualityEnhance:
    def test_tilted_photo_gets_corrected_derivative(self, tmp_path):
        photo = str(tmp_path / "foto.png")
        _make_photo(photo, tilted=True)
        doc = _photo_document(photo)
        quality.enhance(doc)
        page = doc.pages[0]
        assert page.corrected_image_path is not None
        assert os.path.exists(page.corrected_image_path)
        assert any("perspectiva corregida" in n for n in page.quality_notes)
        # El derivado debe ser más pequeño que el encuadre (solo el papel).
        corrected = cv2.imread(page.corrected_image_path)
        assert corrected.shape[0] < 800 and corrected.shape[1] < 700

    def test_flat_scan_not_warped(self, tmp_path):
        # Un escaneo plano (papel a encuadre completo) no debe deformarse.
        photo = str(tmp_path / "plano.png")
        _make_photo(photo, tilted=False)
        doc = _photo_document(photo)
        quality.enhance(doc)
        page = doc.pages[0]
        assert page.corrected_image_path is not None
        assert not any("perspectiva" in n for n in page.quality_notes)
        assert any("iluminación" in n for n in page.quality_notes)

    def test_digital_pages_untouched(self):
        doc = Document(doc_id="q2", source_path="x", filename="x.pdf")
        doc.pages = [Page(number=1, nature=PageNature.DIGITAL, text="hola")]
        quality.enhance(doc)
        assert doc.pages[0].corrected_image_path is None
        assert doc.pages[0].quality_notes == []
