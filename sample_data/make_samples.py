"""Genera PDFs de muestra para probar el pipeline sin datos reales.

Crea facturas digitales (texto nativo) de distintos emisores y calidades para
ejercitar las rutas del motor: una factura que cuadra y valida (candidata a
auto), y una con checksum de CIF roto y descuadre de IVA (candidata a Cockpit).

Uso:
    python sample_data/make_samples.py
"""
from __future__ import annotations

import os

import fitz  # PyMuPDF

HERE = os.path.dirname(os.path.abspath(__file__))


def _write_pdf(path: str, lines: list[str]) -> None:
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontsize=11, fontname="helv")
        y += 18
    doc.save(path)
    doc.close()
    print("escrito", path)


def make_valid_invoice() -> str:
    # Iberdrola, CIF A95758389 (válido), base 100 + 21% IVA = 121 (cuadra).
    path = os.path.join(HERE, "factura_iberdrola_ok.pdf")
    _write_pdf(path, [
        "IBERDROLA CLIENTES S.A.U.",
        "CIF: A95758389",
        "FACTURA Nº: FE-2026-000123",
        "Fecha: 03/07/2026",
        "",
        "Suministro electrico periodo junio 2026",
        "",
        "Base imponible: 100,00 EUR",
        "IVA 21%: 21,00 EUR",
        "TOTAL FACTURA: 121,00 EUR",
        "",
        "IBAN de pago: ES9121000418450200051332",
    ])
    return path


def make_broken_invoice() -> str:
    # CIF con checksum roto y descuadre: base 200 + 21 (mal) != total 250.
    path = os.path.join(HERE, "factura_descuadre.pdf")
    _write_pdf(path, [
        "SUMINISTROS DUDOSOS S.L.",
        "CIF: B12345678",
        "FACTURA Nº: 2026/A/77",
        "Fecha: 15/07/2026",
        "",
        "Base imponible: 200,00 EUR",
        "IVA 21%: 21,00 EUR",
        "TOTAL FACTURA: 250,00 EUR",
    ])
    return path


def make_contract() -> str:
    path = os.path.join(HERE, "contrato_servicios.pdf")
    _write_pdf(path, [
        "CONTRATO DE PRESTACION DE SERVICIOS",
        "",
        "En Palma de Mallorca, a 10/07/2026, las partes acuerdan las",
        "siguientes estipulaciones y clausulas:",
        "",
        "PRIMERA. Objeto del contrato ...",
        "SEGUNDA. Precio y forma de pago ...",
        "",
        "Firmado por ambas partes.",
    ])
    return path


if __name__ == "__main__":
    make_valid_invoice()
    make_broken_invoice()
    make_contract()
