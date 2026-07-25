"""Tests de clasificación y extracción por reglas."""
from gdp_ingest import classify, extract
from gdp_ingest.extract import parse_amount
from gdp_ingest.models import Document, DocumentType, Page


def _doc_with_text(text: str) -> Document:
    doc = Document(doc_id="t", source_path="x", filename="x.pdf")
    doc.pages = [Page(number=1, text=text)]
    return doc


class TestParseAmount:
    def test_spanish_thousands_and_decimals(self):
        assert parse_amount("1.234,56 €") == 1234.56

    def test_simple_decimal(self):
        assert parse_amount("12,50") == 12.5

    def test_dot_decimal(self):
        assert parse_amount("12.50") == 12.5

    def test_thousands_no_decimals(self):
        assert parse_amount("1.234") == 1234.0

    def test_garbage(self):
        assert parse_amount("abc") is None


class TestClassify:
    def test_factura(self):
        doc = _doc_with_text(
            "FACTURA Nº 5\nBase imponible: 100\nIVA 21%: 21\nTotal factura: 121"
        )
        classify.classify(doc)
        assert doc.classification.doc_type == DocumentType.FACTURA
        assert doc.classification.confidence > 0

    def test_contrato(self):
        doc = _doc_with_text(
            "CONTRATO entre las partes con clausula primera y estipulaciones"
        )
        classify.classify(doc)
        assert doc.classification.doc_type == DocumentType.CONTRATO

    def test_issuer_detection(self):
        doc = _doc_with_text("Factura de IBERDROLA clientes base imponible 10")
        classify.classify(doc)
        assert doc.classification.issuer == "Iberdrola"

    def test_empty(self):
        doc = _doc_with_text("")
        classify.classify(doc)
        assert doc.classification.doc_type == DocumentType.OTROS
        assert doc.classification.confidence == 0.0


class TestExtract:
    def test_extract_invoice_fields(self):
        doc = _doc_with_text(
            "CIF: A95758389\n"
            "FACTURA Nº: FE-2026-000123\n"
            "Fecha: 03/07/2026\n"
            "Base imponible: 100,00\n"
            "IVA 21%: 21,00\n"
            "Total factura: 121,00\n"
            "IBAN: ES9121000418450200051332"
        )
        extract.extract(doc)
        names = {f.name: f.value for f in doc.fields}
        assert names["fiscal_id"] == "A95758389"
        assert names["total"] == 121.0
        assert names["base"] == 100.0
        assert names["vat"] == 21.0
        assert names["date"] == "2026-07-03"
        assert names["iban"] == "ES9121000418450200051332"

    def test_fiscal_confidence_high_when_valid(self):
        doc = _doc_with_text("CIF A95758389")
        extract.extract(doc)
        fiscal = next(f for f in doc.fields if f.name == "fiscal_id")
        assert fiscal.confidence > 0.9

    # -- regresiones descubiertas con OCR real (Tesseract) ----------------
    def test_invoice_number_not_from_facturacion(self):
        # "factura" dentro de "facturacion" no debe capturar el residuo "cion".
        doc = _doc_with_text(
            "Periodo de facturacion: 15/06/2026 a 15/07/2026\n"
            "FACTURA Nº: PMR-2026-04471"
        )
        extract.extract(doc)
        inv = next(f for f in doc.fields if f.name == "invoice_number")
        assert inv.value == "PMR-2026-04471"

    def test_invoice_number_with_ocr_degraded_marker(self):
        # Tesseract lee "Nº" como "N?": el marcador degradado debe tolerarse.
        doc = _doc_with_text("FACTURA N?: PMR-2026-04471")
        extract.extract(doc)
        inv = next(f for f in doc.fields if f.name == "invoice_number")
        assert inv.value == "PMR-2026-04471"

    def test_invoice_number_never_captures_amount(self):
        # "TOTAL FACTURA: 102,00" no es un número de factura.
        doc = _doc_with_text("TOTAL FACTURA: 102,00 EUR")
        extract.extract(doc)
        assert not any(f.name == "invoice_number" for f in doc.fields)

    def test_vat_not_matched_inside_oliva(self):
        # Foto de móvil: "Aceite oliva 11" no debe producir vat=11 — el
        # patrón de IVA no puede casar dentro de otra palabra.
        doc = _doc_with_text("Aceite oliva 1L    8,95\nIVA: 1,72\nTOTAL: 18,90")
        extract.extract(doc)
        vat = next(f for f in doc.fields if f.name == "vat")
        assert vat.value == 1.72
