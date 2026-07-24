"""Validadores de negocio: checksums fiscales y cuadre de impuestos.

Reglas puras y auto-contenidas (sin dependencias) que sostienen el paso
VALIDAR del pipeline: identificadores fiscales españoles (NIF/DNI, NIE, CIF),
IBAN por mód-97 y el cuadre base + IVA = total. Se prueban de forma aislada
porque son la primera barrera contra datos corruptos que contaminarían la base
estructurada, el RAG y cualquier dataset.
"""
from __future__ import annotations

import re

# -- NIF / DNI / NIE ----------------------------------------------------
_DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"


def valid_dni(value: str) -> bool:
    """Valida un DNI español (8 dígitos + letra de control)."""
    value = value.strip().upper().replace("-", "").replace(" ", "")
    if not re.fullmatch(r"\d{8}[A-Z]", value):
        return False
    number, letter = int(value[:8]), value[8]
    return _DNI_LETTERS[number % 23] == letter


def valid_nie(value: str) -> bool:
    """Valida un NIE (X/Y/Z + 7 dígitos + letra)."""
    value = value.strip().upper().replace("-", "").replace(" ", "")
    if not re.fullmatch(r"[XYZ]\d{7}[A-Z]", value):
        return False
    prefix = {"X": "0", "Y": "1", "Z": "2"}[value[0]]
    number = int(prefix + value[1:8])
    return _DNI_LETTERS[number % 23] == value[8]


# -- CIF (personas jurídicas) ------------------------------------------
_CIF_CONTROL_LETTERS = "JABCDEFGHI"


def valid_cif(value: str) -> bool:
    """Valida un CIF español (letra de organización + 7 dígitos + control)."""
    value = value.strip().upper().replace("-", "").replace(" ", "")
    if not re.fullmatch(r"[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]", value):
        return False
    org, digits, control = value[0], value[1:8], value[8]

    total = 0
    for i, ch in enumerate(digits):
        n = int(ch)
        if i % 2 == 0:  # posiciones impares (1-indexed): se duplican
            n *= 2
            n = n // 10 + n % 10
        total += n
    check_digit = (10 - (total % 10)) % 10
    check_letter = _CIF_CONTROL_LETTERS[check_digit]

    # Según la letra de organización, el control es dígito, letra o cualquiera.
    if org in "ABEH":                 # solo dígito
        return control == str(check_digit)
    if org in "KPQS":                 # solo letra
        return control == check_letter
    return control in (str(check_digit), check_letter)


def valid_fiscal_id(value: str) -> bool:
    """Cualquier identificador fiscal español válido (DNI, NIE o CIF)."""
    return valid_dni(value) or valid_nie(value) or valid_cif(value)


# -- IBAN ---------------------------------------------------------------
def valid_iban(value: str) -> bool:
    """Valida un IBAN por el algoritmo mód-97 (ISO 13616)."""
    value = value.strip().upper().replace(" ", "").replace("-", "")
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", value):
        return False
    # Mueve los 4 primeros caracteres al final y convierte letras a números.
    rearranged = value[4:] + value[:4]
    digits = "".join(
        str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged
    )
    return int(digits) % 97 == 1


# -- Cuadre de impuestos ------------------------------------------------
def taxes_reconcile(
    base: float | None,
    vat: float | None,
    total: float | None,
    tolerance: float = 0.02,
) -> bool:
    """Comprueba que base + IVA ≈ total dentro de una tolerancia de redondeo."""
    if base is None or vat is None or total is None:
        return False
    return abs((base + vat) - total) <= tolerance


def vat_rate_plausible(base: float | None, vat: float | None) -> bool:
    """El IVA implícito debe corresponder a un tipo español razonable."""
    if not base or vat is None:
        return False
    rate = vat / base
    return any(abs(rate - r) <= 0.01 for r in (0.0, 0.04, 0.10, 0.21))
