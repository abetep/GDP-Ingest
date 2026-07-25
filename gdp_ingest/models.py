"""Modelos de dominio de GDP Ingest.

Estructuras de datos que atraviesan el pipeline de extremo a extremo. Cada
documento acumula el rastro de su procesamiento: páginas, campos extraídos,
validaciones y la decisión del gate de autonomía. Todo es serializable a JSON
para poder emitir eventos al ledger y persistir en la base estructurada.

La doctrina del anexo se refleja aquí: el módulo *lee y propone* (rellena estos
objetos con ``confidence`` y ``evidence``); *solo el kernel decide* (fija el
``AutonomyDecision`` final). Nada entra en la base de datos ni en el RAG sin
haber pasado por el gate.
"""
from __future__ import annotations

import dataclasses
import enum
import json
from dataclasses import dataclass, field
from typing import Any, Optional


class PageNature(str, enum.Enum):
    """Naturaleza de una página, determinada en el paso ANÁLISIS."""

    DIGITAL = "digital"          # texto nativo extraíble, sin OCR
    SCANNED = "scanned"          # imagen sin capa de texto
    HYBRID = "hybrid"            # texto nativo + zonas imagen
    LOW_QUALITY = "low_quality"  # foto/escaneo degradado
    EMPTY = "empty"              # sin contenido útil


class DocumentType(str, enum.Enum):
    """Tipos documentales del paso CLASIFICAR (anexo, paso 5)."""

    FACTURA = "factura"
    TICKET = "ticket"
    ALBARAN = "albaran"
    CONTRATO = "contrato"
    ANEXO = "anexo"
    CERTIFICADO = "certificado"
    IDENTIDAD = "identidad"
    REQUERIMIENTO = "requerimiento"
    NOMINA = "nomina"
    OTROS = "otros"


class AutonomyLevel(str, enum.Enum):
    """Niveles del gate de autonomía del kernel (A0–A3).

    A0 = todo a revisión humana; A3 = patrón plenamente autónomo. El módulo
    nunca sube de nivel por sí mismo: la promoción A1→A2→A3 la gobierna el
    kernel a partir del historial del emisor.
    """

    A0 = "A0"
    A1 = "A1"
    A2 = "A2"
    A3 = "A3"


class Decision(str, enum.Enum):
    """Resultado del gate (anexo, paso 8)."""

    AUTO = "auto"            # el patrón graduado sigue solo
    COCKPIT = "cockpit"      # decisión al responsable con evidencia
    REJECTED = "rejected"    # entrada inválida, no continúa


class OCREngine(str, enum.Enum):
    """Motor que produjo el texto de una página."""

    NATIVE = "pymupdf_native"    # texto nativo del PDF
    PADDLE = "paddleocr"         # motor principal (si está disponible)
    TESSERACT = "tesseract"      # fallback rule-based
    RULES = "rules_degraded"     # modo degradado: sin OCR, solo reglas


@dataclass
class TextBlock:
    """Bloque de texto con sus coordenadas conservadas (bbox en puntos)."""

    text: str
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1
    engine: OCREngine = OCREngine.NATIVE
    confidence: float = 1.0


@dataclass
class Page:
    """Una página analizada y (posiblemente) transcrita."""

    number: int
    nature: PageNature = PageNature.EMPTY
    engine: OCREngine = OCREngine.NATIVE
    text: str = ""
    blocks: list[TextBlock] = field(default_factory=list)
    quality_score: float = 1.0
    quality_notes: list[str] = field(default_factory=list)
    corrected_image_path: Optional[str] = None  # derivado del paso CALIDAD
    width: float = 0.0
    height: float = 0.0


@dataclass
class ExtractedField:
    """Campo o entidad extraída con su evidencia y confianza (paso EXTRAER)."""

    name: str
    value: Any
    confidence: float = 0.0
    source_text: str = ""            # fragmento del que se extrajo
    page: int = 0

    def as_evidence(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": self.value,
            "confidence": round(self.confidence, 3),
            "page": self.page,
            "source_text": self.source_text[:120],
        }


@dataclass
class ValidationIssue:
    """Hallazgo de una regla de negocio (paso VALIDAR)."""

    rule: str
    severity: str  # "error" | "warning" | "info"
    message: str
    ok: bool = False


@dataclass
class Classification:
    """Resultado del clasificador (paso CLASIFICAR)."""

    doc_type: DocumentType = DocumentType.OTROS
    confidence: float = 0.0
    issuer: Optional[str] = None       # emisor detectado
    matched_rules: list[str] = field(default_factory=list)


@dataclass
class EntityScope:
    """Triple imputación sociedad ↔ unidad operativa ↔ proyecto.

    El eje de imputación desde el primer byte (anexo, ORGANIZAR). El RAG y la
    base estructurada filtran por ``legal_entity_id`` mediante RLS.
    """

    legal_entity_id: str
    operating_unit: Optional[str] = None
    project: Optional[str] = None


@dataclass
class AutonomyDecision:
    """La decisión del gate: la única verdad que el kernel autoriza a avanzar."""

    decision: Decision = Decision.COCKPIT
    level: AutonomyLevel = AutonomyLevel.A0
    reason: str = ""
    overall_confidence: float = 0.0
    requires_human: bool = True


@dataclass
class Document:
    """El documento como unidad que recorre el pipeline completo."""

    doc_id: str
    source_path: str
    filename: str
    mime: str = "application/octet-stream"
    sha256: str = ""
    size_bytes: int = 0
    scope: Optional[EntityScope] = None
    pii_flag: bool = False
    ingest_channel: str = "app"          # email | scanner | whatsapp | app

    pages: list[Page] = field(default_factory=list)
    classification: Classification = field(default_factory=Classification)
    fields: list[ExtractedField] = field(default_factory=list)
    validations: list[ValidationIssue] = field(default_factory=list)
    autonomy: AutonomyDecision = field(default_factory=AutonomyDecision)

    is_duplicate: bool = False
    created_at: Optional[str] = None

    # -- utilidades -----------------------------------------------------
    @property
    def full_text(self) -> str:
        return "\n".join(p.text for p in self.pages if p.text)

    def field_value(self, name: str) -> Any:
        for f in self.fields:
            if f.name == name:
                return f.value
        return None

    def to_dict(self) -> dict[str, Any]:
        return _to_jsonable(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)


@dataclass
class LedgerEvent:
    """Evento inmutable del ledger encadenado (audit log del kernel)."""

    seq: int
    doc_id: str
    step: str
    payload: dict[str, Any]
    prev_hash: str
    hash: str
    ts: str


def _to_jsonable(obj: Any) -> Any:
    """Serialización recursiva de dataclasses/enums a estructuras JSON."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: _to_jsonable(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, enum.Enum):
        return obj.value
    if isinstance(obj, dict):
        return {k: _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(v) for v in obj]
    return obj
