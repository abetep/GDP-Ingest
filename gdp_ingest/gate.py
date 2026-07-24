"""Paso 8 — GATE de autonomía (la decisión del kernel).

El antiguo "semáforo de confianza" es ahora el gate de autonomía. Combina la
confianza de clasificación, de extracción y de validación en una confianza
global y la contrasta con el nivel de autonomía del *patrón del emisor*:

  * A0 — sin historial: todo a revisión (Cockpit).
  * A1 — patrón conocido, aún supervisado: umbral alto para auto.
  * A2 — patrón graduado: umbral moderado, sigue solo si valida.
  * A3 — patrón plenamente autónomo: sigue salvo error duro de validación.

Regla inviolable del anexo: cualquier error de validación *duro* (checksum,
cuadre) o la marca ``pii_flag`` fuerzan el Cockpit sea cual sea el nivel. El
módulo lee y propone; solo el kernel decide.
"""
from __future__ import annotations

from .models import (
    AutonomyDecision,
    AutonomyLevel,
    Decision,
    Document,
)
from .validate import validation_score

# Umbral de confianza global para actuar sin humano, por nivel de patrón.
_AUTO_THRESHOLD = {
    AutonomyLevel.A0: 2.0,   # inalcanzable: A0 siempre va al Cockpit
    AutonomyLevel.A1: 0.90,
    AutonomyLevel.A2: 0.75,
    AutonomyLevel.A3: 0.60,
}


def _extraction_confidence(document: Document) -> float:
    if not document.fields:
        return 0.0
    return sum(f.confidence for f in document.fields) / len(document.fields)


def _has_hard_error(document: Document) -> bool:
    return any(
        i.severity == "error" and not i.ok for i in document.validations
    )


def decide(
    document: Document,
    pattern_level: AutonomyLevel = AutonomyLevel.A0,
) -> Document:
    """Fija ``document.autonomy`` combinando señales y nivel de patrón."""
    class_conf = document.classification.confidence
    extract_conf = _extraction_confidence(document)
    valid_conf = validation_score(document)

    # Media ponderada: la validación manda, la clasificación orienta.
    overall = round(
        0.30 * class_conf + 0.30 * extract_conf + 0.40 * valid_conf, 3
    )

    reasons: list[str] = []
    decision = Decision.AUTO
    hard = _has_hard_error(document)

    if hard:
        decision = Decision.COCKPIT
        reasons.append("error duro de validación")
    if document.pii_flag:
        decision = Decision.COCKPIT
        reasons.append("pii_flag: circuito exclusivamente local + revisión")
    if document.is_duplicate:
        decision = Decision.REJECTED
        reasons.append("duplicado detectado (dedup por hash)")

    threshold = _AUTO_THRESHOLD[pattern_level]
    if decision == Decision.AUTO:
        if overall >= threshold:
            reasons.append(
                f"confianza {overall} ≥ umbral {threshold} para {pattern_level.value}"
            )
        else:
            decision = Decision.COCKPIT
            reasons.append(
                f"confianza {overall} < umbral {threshold} para {pattern_level.value}"
            )

    document.autonomy = AutonomyDecision(
        decision=decision,
        level=pattern_level,
        reason="; ".join(reasons),
        overall_confidence=overall,
        requires_human=decision != Decision.AUTO,
    )
    return document
