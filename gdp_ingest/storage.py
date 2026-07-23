"""Paso 9 — GUARDAR + ledger de eventos.

Sustituto local y auto-contenido de la capa de almacenamiento del anexo
(MinIO + PostgreSQL 16 con RLS): SQLite para la base estructurada y un
directorio de objetos para los originales inmutables (write-once) y derivados.
La analogía es fiel:

  * ``objects/entity_id/module/doc_id`` replica el prefijo de MinIO.
  * El ``ledger`` es una tabla append-only con hash encadenado (audit log).
  * El aislamiento por sociedad se aplica en cada consulta filtrando por
    ``legal_entity_id`` — el equivalente de RLS a este nivel.

El dedup por SHA-256 se resuelve aquí porque necesita ver el ledger histórico.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

from .models import Document

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id           TEXT PRIMARY KEY,
    legal_entity_id  TEXT NOT NULL,
    operating_unit   TEXT,
    project          TEXT,
    filename         TEXT,
    mime             TEXT,
    sha256           TEXT,
    doc_type         TEXT,
    issuer           TEXT,
    pii_flag         INTEGER,
    decision         TEXT,
    autonomy_level   TEXT,
    confidence       REAL,
    payload          TEXT,
    created_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_documents_entity ON documents(legal_entity_id);
CREATE INDEX IF NOT EXISTS idx_documents_sha    ON documents(sha256);

CREATE TABLE IF NOT EXISTS ledger (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id     TEXT,
    step       TEXT,
    payload    TEXT,
    prev_hash  TEXT,
    hash       TEXT,
    ts         TEXT
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id         TEXT PRIMARY KEY,
    doc_id           TEXT,
    legal_entity_id  TEXT NOT NULL,
    page             INTEGER,
    text             TEXT,
    created_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunks_entity ON chunks(legal_entity_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    """Fachada de almacenamiento: base estructurada, objetos y ledger."""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.objects_dir = os.path.join(self.root, "objects")
        os.makedirs(self.objects_dir, exist_ok=True)
        self.db_path = os.path.join(self.root, "gdp_ingest.db")
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # -- dedup ----------------------------------------------------------
    def is_duplicate(self, sha256: str, legal_entity_id: str) -> bool:
        """Un hash ya visto en la misma sociedad es duplicado."""
        row = self.conn.execute(
            "SELECT 1 FROM documents WHERE sha256=? AND legal_entity_id=? LIMIT 1",
            (sha256, legal_entity_id),
        ).fetchone()
        return row is not None

    # -- ledger encadenado ---------------------------------------------
    def _last_hash(self) -> str:
        row = self.conn.execute(
            "SELECT hash FROM ledger ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        return row["hash"] if row else "0" * 64

    def emit(self, doc_id: str, step: str, payload: dict[str, Any]) -> None:
        """Añade un evento inmutable al ledger encadenado por hash."""
        prev = self._last_hash()
        ts = _now()
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(
            f"{prev}|{doc_id}|{step}|{body}|{ts}".encode("utf-8")
        ).hexdigest()
        self.conn.execute(
            "INSERT INTO ledger(doc_id, step, payload, prev_hash, hash, ts) "
            "VALUES (?,?,?,?,?,?)",
            (doc_id, step, body, prev, digest, ts),
        )
        self.conn.commit()

    def verify_ledger(self) -> bool:
        """Recalcula la cadena de hashes para probar que no se ha manipulado."""
        prev = "0" * 64
        for row in self.conn.execute(
            "SELECT doc_id, step, payload, prev_hash, hash, ts FROM ledger "
            "ORDER BY seq ASC"
        ):
            if row["prev_hash"] != prev:
                return False
            recomputed = hashlib.sha256(
                f"{prev}|{row['doc_id']}|{row['step']}|{row['payload']}|{row['ts']}"
                .encode("utf-8")
            ).hexdigest()
            if recomputed != row["hash"]:
                return False
            prev = row["hash"]
        return True

    # -- objetos inmutables --------------------------------------------
    def store_original(self, document: Document) -> str:
        """Copia el original write-once bajo prefijo entity/module/doc_id."""
        entity = document.scope.legal_entity_id if document.scope else "unknown"
        prefix = os.path.join(self.objects_dir, entity, "ingest", document.doc_id)
        os.makedirs(prefix, exist_ok=True)
        dest = os.path.join(prefix, document.filename)
        if not os.path.exists(dest):  # write-once: no se sobrescribe
            shutil.copy2(document.source_path, dest)
            os.chmod(dest, 0o444)
        return dest

    # -- base estructurada ---------------------------------------------
    def save_document(self, document: Document) -> None:
        """Persiste el documento validado en la base estructurada."""
        scope = document.scope
        self.conn.execute(
            "INSERT OR REPLACE INTO documents VALUES "
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                document.doc_id,
                scope.legal_entity_id if scope else "unknown",
                scope.operating_unit if scope else None,
                scope.project if scope else None,
                document.filename,
                document.mime,
                document.sha256,
                document.classification.doc_type.value,
                document.classification.issuer,
                int(document.pii_flag),
                document.autonomy.decision.value,
                document.autonomy.level.value,
                document.autonomy.overall_confidence,
                document.to_json(indent=0),
                document.created_at or _now(),
            ),
        )
        self.conn.commit()

    # -- consultas con aislamiento por sociedad ------------------------
    def get_document(
        self, doc_id: str, legal_entity_id: str
    ) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM documents WHERE doc_id=? AND legal_entity_id=?",
            (doc_id, legal_entity_id),
        ).fetchone()
        return dict(row) if row else None

    def list_documents(self, legal_entity_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT doc_id, filename, doc_type, decision, confidence "
            "FROM documents WHERE legal_entity_id=? ORDER BY created_at DESC",
            (legal_entity_id,),
        ).fetchall()
        return [dict(r) for r in rows]
