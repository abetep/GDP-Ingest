"""Paso 5 — CLASIFICAR.

Clasificación por reglas de emisor y por señales léxicas del tipo documental:
factura, ticket, albarán, contrato, anexo, certificado, identidad,
requerimiento, nómina u otros. Cada tipo declara palabras clave con peso; la
confianza (0–1) sale de la señal acumulada normalizada.

En producción, los casos nuevos escalarían a un LLM local con JSON estricto;
aquí el clasificador por reglas cubre el caso base y expone la confianza que el
gate necesita para decidir. El emisor detectado alimenta el ``supplier_profile``
y el historial que gobierna la promoción de autonomía.
"""
from __future__ import annotations

import re

from .models import Classification, Document, DocumentType

# Palabras clave ponderadas por tipo. El peso refleja cuán discriminante es el
# término (una "factura" es señal fuerte; "fecha" es ruido compartido).
_KEYWORDS: dict[DocumentType, list[tuple[str, float]]] = {
    DocumentType.FACTURA: [
        ("factura", 3.0), ("nº factura", 2.0), ("base imponible", 2.0),
        ("iva", 1.0), ("total factura", 2.0), ("invoice", 1.5),
    ],
    DocumentType.TICKET: [
        ("ticket", 3.0), ("tique", 3.0), ("caja", 1.0), ("t.p.v", 1.5),
        ("gracias por su compra", 2.0),
    ],
    DocumentType.ALBARAN: [
        ("albarán", 3.0), ("albaran", 3.0), ("nota de entrega", 2.5),
        ("cantidad servida", 1.5), ("pedido", 1.0),
    ],
    DocumentType.CONTRATO: [
        ("contrato", 3.0), ("cláusula", 2.0), ("clausula", 2.0),
        ("las partes", 1.5), ("estipulaciones", 2.0), ("firmado", 1.0),
    ],
    DocumentType.ANEXO: [
        ("anexo", 3.0), ("addendum", 2.5), ("adenda", 2.5),
    ],
    DocumentType.CERTIFICADO: [
        ("certificado", 3.0), ("certifica que", 2.5), ("acredita", 1.5),
    ],
    DocumentType.IDENTIDAD: [
        ("documento nacional", 2.5), ("dni", 2.0), ("pasaporte", 2.5),
        ("nie", 2.0), ("apellidos", 1.0),
    ],
    DocumentType.REQUERIMIENTO: [
        ("requerimiento", 3.0), ("agencia tributaria", 2.0),
        ("plazo de", 1.0), ("notificación", 1.5),
    ],
    DocumentType.NOMINA: [
        ("nómina", 3.0), ("nomina", 3.0), ("salario base", 2.5),
        ("cotización", 1.5), ("líquido a percibir", 2.5),
    ],
}

# Emisores conocidos → nombre canónico del supplier_profile.
_ISSUER_PATTERNS = [
    (re.compile(r"iberdrola", re.I), "Iberdrola"),
    (re.compile(r"endesa", re.I), "Endesa"),
    (re.compile(r"movistar|telef[oó]nica", re.I), "Telefónica"),
    (re.compile(r"amazon", re.I), "Amazon"),
    (re.compile(r"agencia\s+tributaria|a\.?e\.?a\.?t", re.I), "AEAT"),
]


def _detect_issuer(text: str) -> str | None:
    for pattern, name in _ISSUER_PATTERNS:
        if pattern.search(text):
            return name
    return None


def classify(document: Document) -> Document:
    """Determina el tipo documental, el emisor y la confianza."""
    text = document.full_text.lower()
    if not text.strip():
        document.classification = Classification(
            doc_type=DocumentType.OTROS, confidence=0.0,
            matched_rules=["sin-texto"],
        )
        return document

    scores: dict[DocumentType, float] = {}
    matched: dict[DocumentType, list[str]] = {}
    for doc_type, keywords in _KEYWORDS.items():
        score = 0.0
        hits: list[str] = []
        for term, weight in keywords:
            if term in text:
                score += weight
                hits.append(term)
        if score > 0:
            scores[doc_type] = score
            matched[doc_type] = hits

    if not scores:
        document.classification = Classification(doc_type=DocumentType.OTROS)
        return document

    best_type = max(scores, key=scores.__getitem__)
    best_score = scores[best_type]
    # Normalización: la confianza satura hacia 1 cuando la señal es fuerte y
    # domina claramente sobre la segunda opción.
    total = sum(scores.values())
    dominance = best_score / total
    confidence = min(1.0, dominance * (best_score / 4.0))

    document.classification = Classification(
        doc_type=best_type,
        confidence=round(confidence, 3),
        issuer=_detect_issuer(document.full_text),
        matched_rules=matched[best_type],
    )
    return document
