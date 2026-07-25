"""Paso 7 — VALIDAR.

Reglas de negocio sobre los campos extraídos: cuadre de impuestos
(base + IVA = total), plausibilidad del tipo de IVA, validez de CIF/NIF e IBAN,
y presencia de campos críticos según el tipo documental. Cada hallazgo se
registra como ``ValidationIssue`` con severidad; los errores penalizan la
confianza global y empujan el documento hacia el Cockpit.

La detección de duplicados vive en el almacenamiento (necesita el ledger); aquí
se valida lo que se puede afirmar con el documento en la mano.
"""
from __future__ import annotations

from .models import Document, DocumentType, ValidationIssue
from .validators import (
    taxes_reconcile,
    valid_fiscal_id,
    valid_iban,
    vat_rate_plausible,
)

# Campos críticos exigidos por tipo documental.
_REQUIRED: dict[DocumentType, list[str]] = {
    DocumentType.FACTURA: ["fiscal_id", "total", "date"],
    DocumentType.TICKET: ["total"],
    DocumentType.ALBARAN: ["date"],
    DocumentType.NOMINA: ["fiscal_id", "date"],
}


def validate(document: Document) -> Document:
    """Aplica las reglas de negocio y anota los ``ValidationIssue``."""
    issues: list[ValidationIssue] = []
    get = document.field_value

    # 1. Cuadre de impuestos.
    base, vat, total = get("base"), get("vat"), get("total")
    if base is not None and vat is not None and total is not None:
        ok = taxes_reconcile(base, vat, total)
        issues.append(ValidationIssue(
            rule="cuadre_impuestos", severity="error" if not ok else "info",
            ok=ok,
            message=(f"base({base}) + iva({vat}) "
                     f"{'=' if ok else '≠'} total({total})"),
        ))
        rate_ok = vat_rate_plausible(base, vat)
        issues.append(ValidationIssue(
            rule="tipo_iva", severity="warning" if not rate_ok else "info",
            ok=rate_ok,
            message="tipo de IVA plausible" if rate_ok
                    else "tipo de IVA fuera de 0/4/10/21%",
        ))
    elif base is not None and total is not None:
        # Sin IVA extraído no hay cuadre completo, pero la base nunca puede
        # superar el total (el IVA no es negativo). Caza lecturas de OCR
        # infladas — p. ej. una foto de móvil que convierte 17,18 en 117.
        ok = base <= total + 0.02
        issues.append(ValidationIssue(
            rule="base_no_superior_total",
            severity="error" if not ok else "info", ok=ok,
            message=(f"base({base}) {'≤' if ok else '>'} total({total})"),
        ))

    # 2. Identificador fiscal.
    fiscal = get("fiscal_id")
    if fiscal is not None:
        ok = valid_fiscal_id(str(fiscal))
        issues.append(ValidationIssue(
            rule="cif_nif", severity="error" if not ok else "info", ok=ok,
            message=f"{fiscal} {'válido' if ok else 'checksum inválido'}",
        ))

    # 3. IBAN.
    iban = get("iban")
    if iban is not None:
        ok = valid_iban(str(iban))
        issues.append(ValidationIssue(
            rule="iban", severity="error" if not ok else "info", ok=ok,
            message=f"IBAN {'válido' if ok else 'checksum inválido'}",
        ))

    # 4. Campos críticos por tipo.
    required = _REQUIRED.get(document.classification.doc_type, [])
    present = {f.name for f in document.fields}
    for name in required:
        ok = name in present
        issues.append(ValidationIssue(
            rule=f"campo_requerido:{name}",
            severity="error" if not ok else "info", ok=ok,
            message=f"campo '{name}' {'presente' if ok else 'ausente'}",
        ))

    document.validations = issues
    return document


def validation_score(document: Document) -> float:
    """Puntúa 0–1 la salud de validación (errores pesan más que avisos)."""
    if not document.validations:
        return 0.5  # nada que validar: incertidumbre media
    weight = {"error": 1.0, "warning": 0.4, "info": 0.0}
    penalty = sum(
        weight[i.severity] for i in document.validations if not i.ok
    )
    checks = sum(1 for i in document.validations if i.severity != "info")
    if checks == 0:
        return 1.0
    return max(0.0, 1.0 - penalty / (checks + 1))
