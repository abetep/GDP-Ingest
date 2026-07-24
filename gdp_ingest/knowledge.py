"""Paso 10 — IA LOCAL (plataforma de conocimiento).

Chunking y "recuperación" con permisos por ``entity_scope``, sobre la misma
base SQLite. En producción los chunks irían a pgvector con embeddings locales;
aquí se implementa una recuperación léxica (TF por solapamiento de términos)
que respeta la regla más importante del anexo:

  * *Solo se indexan documentos validados* — los que el gate dejó pasar.
  * *La recuperación no ve lo que el permiso no ve* — todo filtrado por
    ``legal_entity_id``.
  * Cada resultado devuelve la referencia (doc, página) que es la misma
    evidencia del Cockpit.

Las correcciones humanas alimentan el patrón del emisor, nunca el modelo a
ciegas: eso lo gobierna el kernel, fuera de este módulo.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from .models import Decision, Document
from .storage import Store

_TOKEN_RE = re.compile(r"[a-záéíóúñü0-9]{3,}", re.I)
_CHUNK_CHARS = 500


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text)]


def _split(text: str, size: int = _CHUNK_CHARS) -> list[str]:
    """Trocea por párrafos agregando hasta ~size caracteres por chunk."""
    parts, buff = [], ""
    for para in text.split("\n"):
        if len(buff) + len(para) + 1 > size and buff:
            parts.append(buff.strip())
            buff = ""
        buff += para + "\n"
    if buff.strip():
        parts.append(buff.strip())
    return parts


def index_document(store: Store, document: Document) -> int:
    """Indexa los chunks de un documento *validado* (gate ≠ rejected).

    Devuelve el número de chunks creados; 0 si el documento no debe indexarse.
    """
    if document.autonomy.decision == Decision.REJECTED:
        return 0
    now = datetime.now(timezone.utc).isoformat()
    entity = document.scope.legal_entity_id if document.scope else "unknown"
    created = 0
    for page in document.pages:
        if not page.text:
            continue
        for chunk in _split(page.text):
            store.conn.execute(
                "INSERT INTO chunks VALUES (?,?,?,?,?,?)",
                (uuid.uuid4().hex, document.doc_id, entity,
                 page.number, chunk, now),
            )
            created += 1
    store.conn.commit()
    return created


def search(
    store: Store,
    query: str,
    legal_entity_id: str,
    limit: int = 5,
) -> list[dict]:
    """Recuperación léxica con permisos: solo chunks de la sociedad dada."""
    q_tokens = set(_tokens(query))
    if not q_tokens:
        return []
    rows = store.conn.execute(
        "SELECT chunk_id, doc_id, page, text FROM chunks WHERE legal_entity_id=?",
        (legal_entity_id,),
    ).fetchall()

    scored = []
    for row in rows:
        c_tokens = _tokens(row["text"])
        if not c_tokens:
            continue
        overlap = sum(1 for t in c_tokens if t in q_tokens)
        if overlap:
            score = overlap / (len(c_tokens) ** 0.5)  # normaliza por longitud
            scored.append((score, row))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "score": round(score, 3),
            "doc_id": row["doc_id"],
            "page": row["page"],
            "reference": f"{row['doc_id']}#p{row['page']}",
            "text": row["text"][:200],
        }
        for score, row in scored[:limit]
    ]
