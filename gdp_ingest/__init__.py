"""GDP Ingest — Motor documental de la matriz (prototipo local).

Implementación de referencia, auto-contenida y ejecutable, del pipeline
documental descrito en el anexo *GDP Ingest · The Document Engine v1.1*.
Convierte fotografías, facturas, contratos y albaranes en información fiable,
trazable y reutilizable, sin que la documentación salga de la infraestructura y
sin depender de un único OCR.

Doctrina que el código respeta:
  * El módulo lee y propone; solo el kernel (el gate) decide.
  * La IA acelera, nunca es requisito: sin GPU/OCR, degrada a reglas.
  * Nada entra en la base, el RAG o un dataset sin pasar el gate de autonomía.
  * Aislamiento por sociedad (``legal_entity_id``) en cada consulta.

Punto de entrada de alto nivel: :class:`gdp_ingest.pipeline.Pipeline`.
"""
from .models import (
    AutonomyLevel,
    Decision,
    Document,
    DocumentType,
    EntityScope,
    PageNature,
)
from .pipeline import Pipeline, PipelineResult
from .storage import Store

__version__ = "1.1.0"

__all__ = [
    "Pipeline",
    "PipelineResult",
    "Store",
    "Document",
    "EntityScope",
    "DocumentType",
    "PageNature",
    "AutonomyLevel",
    "Decision",
    "__version__",
]
