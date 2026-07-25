"""Tests del paso VALIDAR y del GATE de autonomía."""
from gdp_ingest import classify, extract, gate, validate
from gdp_ingest.models import (
    AutonomyLevel,
    Decision,
    Document,
    ExtractedField,
    Page,
)


def _invoice(text: str) -> Document:
    doc = Document(doc_id="t", source_path="x", filename="x.pdf")
    doc.pages = [Page(number=1, text=text)]
    classify.classify(doc)
    extract.extract(doc)
    validate.validate(doc)
    return doc


VALID_INVOICE = (
    "IBERDROLA\nCIF: A95758389\nFACTURA Nº: F1\nFecha: 03/07/2026\n"
    "Base imponible: 100,00\nIVA 21%: 21,00\nTotal factura: 121,00"
)

BROKEN_INVOICE = (
    "SUMINISTROS\nCIF: B12345678\nFACTURA Nº: F2\nFecha: 15/07/2026\n"
    "Base imponible: 200,00\nIVA 21%: 21,00\nTotal factura: 250,00"
)


class TestValidate:
    def test_valid_invoice_no_hard_errors(self):
        doc = _invoice(VALID_INVOICE)
        errors = [i for i in doc.validations if i.severity == "error" and not i.ok]
        assert errors == []

    def test_broken_invoice_flags_errors(self):
        doc = _invoice(BROKEN_INVOICE)
        failed = {i.rule for i in doc.validations if not i.ok}
        assert "cuadre_impuestos" in failed
        assert "cif_nif" in failed

    def test_base_greater_than_total_without_vat_is_hard_error(self):
        # Foto de móvil: OCR leyó "Base imponible: 117" (real: 17,18) y no
        # extrajo IVA. Sin cuadre completo, base > total debe ser error duro.
        doc = _invoice(
            "TICKET del super\nCIF: A28164754\nFecha: 22/07/2026\n"
            "Base imponible: 117,00\nTOTAL: 18,90"
        )
        failed = {i.rule for i in doc.validations if not i.ok}
        assert "base_no_superior_total" in failed


class TestGate:
    def test_valid_invoice_auto_at_a2(self):
        doc = _invoice(VALID_INVOICE)
        gate.decide(doc, AutonomyLevel.A2)
        assert doc.autonomy.decision == Decision.AUTO
        assert not doc.autonomy.requires_human

    def test_a0_always_cockpit(self):
        doc = _invoice(VALID_INVOICE)
        gate.decide(doc, AutonomyLevel.A0)
        assert doc.autonomy.decision == Decision.COCKPIT

    def test_hard_error_forces_cockpit_even_at_a3(self):
        doc = _invoice(BROKEN_INVOICE)
        gate.decide(doc, AutonomyLevel.A3)
        assert doc.autonomy.decision == Decision.COCKPIT
        assert "error duro" in doc.autonomy.reason

    def test_pii_forces_cockpit(self):
        doc = _invoice(VALID_INVOICE)
        doc.pii_flag = True
        gate.decide(doc, AutonomyLevel.A3)
        assert doc.autonomy.decision == Decision.COCKPIT

    def test_duplicate_rejected(self):
        doc = _invoice(VALID_INVOICE)
        doc.is_duplicate = True
        gate.decide(doc, AutonomyLevel.A3)
        assert doc.autonomy.decision == Decision.REJECTED
