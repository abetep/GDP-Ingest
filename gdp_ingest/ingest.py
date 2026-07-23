"""Paso 1 — INGESTA.

Recibe un fichero de cualquiera de las vías (email, carpeta de escáner,
WhatsApp Business, app de empleado) y lo sella en el borde: hash SHA-256, MIME
real por firma de bytes, tamaño y marca ``pii_flag`` si el nombre delata
documentación de identidad/laboral. El dedup contra el ledger es
responsabilidad del almacenamiento; aquí solo se calcula la huella.
"""
from __future__ import annotations

import hashlib
import os
import uuid

from .models import Document, EntityScope

# Firmas de bytes (magic numbers) para MIME real, sin fiarnos de la extensión.
_MAGIC = [
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
]

_PII_HINTS = ("dni", "nie", "pasaporte", "nomina", "nómina", "contrato_laboral",
              "seg_social", "ss_", "identidad")


def sniff_mime(path: str) -> str:
    """Determina el MIME por firma de bytes, con la extensión como respaldo."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(16)
    except OSError:
        head = b""
    for magic, mime in _MAGIC:
        if head.startswith(magic):
            return mime
    ext = os.path.splitext(path)[1].lower()
    return {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".txt": "text/plain",
    }.get(ext, "application/octet-stream")


def sha256_of(path: str) -> str:
    """SHA-256 en streaming para no cargar ficheros grandes en memoria."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ingest(
    path: str,
    scope: EntityScope,
    channel: str = "app",
) -> Document:
    """Construye el ``Document`` sellado listo para entrar en el pipeline."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)

    filename = os.path.basename(path)
    digest = sha256_of(path)
    lower = filename.lower()

    return Document(
        doc_id=uuid.uuid4().hex,
        source_path=os.path.abspath(path),
        filename=filename,
        mime=sniff_mime(path),
        sha256=digest,
        size_bytes=os.path.getsize(path),
        scope=scope,
        ingest_channel=channel,
        pii_flag=any(hint in lower for hint in _PII_HINTS),
    )
