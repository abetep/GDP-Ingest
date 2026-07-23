"""Tests de los validadores fiscales: checksums y cuadre de impuestos."""
from gdp_ingest import validators as v


class TestFiscalIds:
    def test_valid_dni(self):
        assert v.valid_dni("12345678Z")
        assert v.valid_dni("12345678-Z")

    def test_invalid_dni_wrong_letter(self):
        assert not v.valid_dni("12345678A")

    def test_valid_nie(self):
        assert v.valid_nie("X1234567L")

    def test_valid_cif_letter_control(self):
        # A95758389 es un CIF con dígito de control correcto.
        assert v.valid_cif("A95758389")

    def test_invalid_cif(self):
        assert not v.valid_cif("B12345678")

    def test_valid_fiscal_id_dispatch(self):
        assert v.valid_fiscal_id("12345678Z")
        assert v.valid_fiscal_id("A95758389")
        assert not v.valid_fiscal_id("NOPE")


class TestIban:
    def test_valid_iban(self):
        assert v.valid_iban("ES9121000418450200051332")
        assert v.valid_iban("ES91 2100 0418 4502 0005 1332")

    def test_invalid_iban_checksum(self):
        assert not v.valid_iban("ES0021000418450200051332")

    def test_invalid_iban_format(self):
        assert not v.valid_iban("banana")


class TestTaxes:
    def test_reconcile_ok(self):
        assert v.taxes_reconcile(100.0, 21.0, 121.0)

    def test_reconcile_within_tolerance(self):
        assert v.taxes_reconcile(100.0, 21.0, 121.01)

    def test_reconcile_fails(self):
        assert not v.taxes_reconcile(200.0, 21.0, 250.0)

    def test_reconcile_none(self):
        assert not v.taxes_reconcile(None, 21.0, 121.0)

    def test_vat_rate_plausible(self):
        assert v.vat_rate_plausible(100.0, 21.0)   # 21%
        assert v.vat_rate_plausible(100.0, 10.0)   # 10%
        assert not v.vat_rate_plausible(100.0, 13.0)
