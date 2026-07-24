"""Orquestador del pipeline GDP Ingest — los 10 pasos de extremo a extremo.

Encadena INGESTA → ANÁLISIS → CALIDAD → OCR → CLASIFICAR → EXTRAER → VALIDAR →
GATE → GUARDAR → IA LOCAL, emitiendo un evento al ledger en cada paso. Es el
equivalente local del worker Python que consume las colas ``doc.*``: aquí el
"encolado" es una llamada de función, pero la secuencia y la doctrina son las
del anexo.

El módulo lee y propone; la decisión del gate se registra pero *nunca* se salta:
un documento ``REJECTED`` no se indexa en el RAG, y uno enviado al Cockpit se
persiste con ``requires_human=True`` a la espera de la corrección humana.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from . import analyze, classify, extract, gate, ingest, knowledge, ocr, quality, validate
from .models import AutonomyLevel, Decision, Document, EntityScope
from .storage import Store


@dataclass
class PipelineResult:
    document: Document
    stored: bool
    chunks_indexed: int
    original_path: str | None


class Pipeline:
    """Ejecuta el pipeline completo contra un ``Store`` dado."""

    def __init__(self, store: Store):
        self.store = store

    def process(
        self,
        path: str,
        scope: EntityScope,
        channel: str = "app",
        pattern_level: AutonomyLevel = AutonomyLevel.A0,
    ) -> PipelineResult:
        # 1. INGESTA -----------------------------------------------------
        document = ingest.ingest(path, scope, channel)
        document.created_at = datetime.now(timezone.utc).isoformat()
        self.store.emit(document.doc_id, "ingest", {
            "sha256": document.sha256, "mime": document.mime,
            "channel": channel, "pii_flag": document.pii_flag,
        })

        # Dedup en el borde: un hash ya visto en la sociedad no reentra.
        if self.store.is_duplicate(document.sha256, scope.legal_entity_id):
            document.is_duplicate = True

        # 2. ANÁLISIS ----------------------------------------------------
        analyze.analyze(document)
        self.store.emit(document.doc_id, "analyze", {
            "pages": [{"n": p.number, "nature": p.nature.value}
                      for p in document.pages],
        })

        # 3. CALIDAD -----------------------------------------------------
        quality.enhance(document)

        # 4. OCR ---------------------------------------------------------
        ocr.run_ocr(document)
        self.store.emit(document.doc_id, "ocr", {"mode": ocr.ocr_mode(document)})

        # 5. CLASIFICAR --------------------------------------------------
        classify.classify(document)
        self.store.emit(document.doc_id, "classify", {
            "type": document.classification.doc_type.value,
            "confidence": document.classification.confidence,
            "issuer": document.classification.issuer,
        })

        # 6. EXTRAER -----------------------------------------------------
        extract.extract(document)
        self.store.emit(document.doc_id, "extract", {
            "fields": [f.name for f in document.fields],
        })

        # 7. VALIDAR -----------------------------------------------------
        validate.validate(document)
        self.store.emit(document.doc_id, "validate", {
            "issues": [{"rule": i.rule, "ok": i.ok} for i in document.validations],
        })

        # 8. GATE de autonomía ------------------------------------------
        gate.decide(document, pattern_level)
        self.store.emit(document.doc_id, "gate", {
            "decision": document.autonomy.decision.value,
            "level": document.autonomy.level.value,
            "confidence": document.autonomy.overall_confidence,
            "reason": document.autonomy.reason,
        })

        # 9. GUARDAR -----------------------------------------------------
        original_path = None
        stored = False
        if document.autonomy.decision != Decision.REJECTED:
            original_path = self.store.store_original(document)
            self.store.save_document(document)
            stored = True
            self.store.emit(document.doc_id, "store", {"path": original_path})

        # 10. IA LOCAL ---------------------------------------------------
        chunks = 0
        if stored and not document.autonomy.requires_human:
            # Solo documentos validados *y* autónomos entran directos al RAG;
            # los del Cockpit esperan la corrección humana antes de indexarse.
            chunks = knowledge.index_document(self.store, document)
            self.store.emit(document.doc_id, "index", {"chunks": chunks})

        return PipelineResult(
            document=document,
            stored=stored,
            chunks_indexed=chunks,
            original_path=original_path,
        )
