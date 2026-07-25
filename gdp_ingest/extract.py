"""Paso 6 — EXTRAER.

Extracción de campos y entidades con JSON estricto: identificador fiscal
(CIF/NIF), emisor, fechas, importes (base, IVA, total), IBAN y número de
factura. En producción esto lo haría un LLM local validado contra schema; aquí
un extractor por reglas robusto cubre facturas y tickets españoles y adjunta a
cada campo su evidencia (fragmento de origen) y una confianza.

Los importes se normalizan desde el formato español (1.234,56 → 1234.56).
"""
from __future__ import annotations

import re

from .models import Document, ExtractedField
from .validators import valid_fiscal_id, valid_iban

# -- Normalización de importes en formato español ----------------------
_AMOUNT_RE = re.compile(r"\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?")


def parse_amount(raw: str) -> float | None:
    """Convierte '1.234,56 €' → 1234.56. Devuelve None si no parsea."""
    raw = raw.strip().replace("€", "").replace(" ", "")
    if not raw:
        return None
    # Español: '.' separa miles, ',' separa decimales.
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    else:
        # Sin coma: un punto podría ser decimal (12.50) o miles (1.234).
        if raw.count(".") == 1 and len(raw.split(".")[1]) != 3:
            pass  # decimal, se deja tal cual
        else:
            raw = raw.replace(".", "")
    try:
        return round(float(raw), 2)
    except ValueError:
        return None


# -- Patrones -----------------------------------------------------------
_FISCAL_RE = re.compile(r"\b([A-Z]\d{7}[0-9A-J]|\d{8}[A-Z]|[XYZ]\d{7}[A-Z])\b")
_IBAN_RE = re.compile(r"\bES\d{2}(?:[ -]?\d{4}){5}\b")
_DATE_RE = re.compile(
    r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\b"
)
# El marcador "nº" llega degradado por OCR como "n?", "n°" o "no."; el
# lookahead del grupo exige letra, guion, barra o 4+ dígitos seguidos para no
# capturar importes cortos ("TOTAL FACTURA: 102,00" no es un nº de factura).
_INVOICE_NO_RE = re.compile(
    r"(?:n[ºo°?.]{0,3}\s*factura|factura|invoice)\b"
    r"\s*(?:n[ºo°?.]{0,3})?\s*[:#]?\s*"
    r"((?=[A-Z0-9/-]*(?:[A-Z/-]|\d{4}))[A-Z0-9][A-Z0-9/-]{2,20})",
    re.I,
)

# \b en las etiquetas: "iva" no debe casar dentro de "oliva" ni "base" dentro
# de otra palabra — bug real observado con OCR de fotos de móvil.
_LABELLED_AMOUNT = {
    "base": re.compile(r"\bbase\s*(?:imponible)?\s*[:\s]\s*([\d.,]+)", re.I),
    "vat": re.compile(r"\b(?:i\.?v\.?a\.?|cuota)\s*(?:\d{1,2}\s*%?)?\s*[:\s]\s*([\d.,]+)", re.I),
    "total": re.compile(r"\btotal\s*(?:factura|a\s*pagar)?\s*[:\s]\s*([\d.,]+)", re.I),
}


def _first(pattern: re.Pattern, text: str) -> re.Match | None:
    return pattern.search(text)


def _extract_fiscal(text: str) -> ExtractedField | None:
    for match in _FISCAL_RE.finditer(text):
        candidate = match.group(1)
        if valid_fiscal_id(candidate):
            return ExtractedField(
                name="fiscal_id", value=candidate, confidence=0.98,
                source_text=text[max(0, match.start() - 20):match.end() + 5],
            )
    # Puede existir un candidato mal leído por OCR: menor confianza.
    m = _FISCAL_RE.search(text)
    if m:
        return ExtractedField(
            name="fiscal_id", value=m.group(1), confidence=0.4,
            source_text=m.group(0),
        )
    return None


def _extract_iban(text: str) -> ExtractedField | None:
    m = _IBAN_RE.search(text)
    if not m:
        return None
    raw = m.group(0)
    conf = 0.98 if valid_iban(raw) else 0.4
    return ExtractedField(name="iban", value=raw.replace(" ", ""),
                          confidence=conf, source_text=raw)


def _extract_date(text: str) -> ExtractedField | None:
    m = _DATE_RE.search(text)
    if not m:
        return None
    d, mo, y = m.groups()
    year = int(y) if len(y) == 4 else 2000 + int(y)
    try:
        iso = f"{year:04d}-{int(mo):02d}-{int(d):02d}"
    except ValueError:
        return None
    plausible = 1990 <= year <= 2100 and 1 <= int(mo) <= 12 and 1 <= int(d) <= 31
    return ExtractedField(
        name="date", value=iso, confidence=0.9 if plausible else 0.3,
        source_text=m.group(0),
    )


def _extract_labelled_amount(name: str, pattern: re.Pattern, text: str):
    m = pattern.search(text)
    if not m:
        return None
    value = parse_amount(m.group(1))
    if value is None:
        return None
    return ExtractedField(name=name, value=value, confidence=0.85,
                          source_text=m.group(0))


def extract(document: Document) -> Document:
    """Rellena ``document.fields`` con las entidades encontradas."""
    text = document.full_text
    fields: list[ExtractedField] = []

    for extractor in (_extract_fiscal, _extract_iban, _extract_date):
        found = extractor(text)
        if found:
            fields.append(found)

    for name, pattern in _LABELLED_AMOUNT.items():
        found = _extract_labelled_amount(name, pattern, text)
        if found:
            fields.append(found)

    inv = _INVOICE_NO_RE.search(text)
    if inv:
        fields.append(ExtractedField(
            name="invoice_number", value=inv.group(1).strip(),
            confidence=0.8, source_text=inv.group(0),
        ))

    if document.classification.issuer:
        fields.append(ExtractedField(
            name="issuer", value=document.classification.issuer,
            confidence=0.9, source_text="clasificador",
        ))

    document.fields = fields
    return document
