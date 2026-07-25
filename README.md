# GDP Ingest — Motor documental (prototipo v1.1)

Implementación de referencia, **local y ejecutable**, del pipeline descrito en
el anexo *GDP Ingest · The Document Engine v1.1*. Convierte facturas, tickets,
albaranes, contratos y anexos en **información fiable, trazable y reutilizable**
— sin depender de un único OCR y sin que la documentación salga de la
infraestructura.

> **Qué es esto y qué no es.** El anexo describe una plataforma de producción
> (kernel NestJS + BullMQ/Redis, workers Python, PaddleOCR/PP-Structure, vLLM,
> PostgreSQL+pgvector, MinIO, OpenTelemetry). Este repositorio es un **prototipo
> auto-contenido** que implementa la *lógica de negocio y la doctrina* de ese
> pipeline con dependencias mínimas (PyMuPDF + stdlib), para poder ejecutarlo,
> probarlo y razonar sobre él hoy. Cada componente pesado del anexo tiene aquí
> un sustituto local documentado (ver [Correspondencia](#correspondencia-con-el-anexo)).

## Doctrina que el código respeta

- **El módulo lee y propone; solo el kernel decide.** El pipeline rellena
  confianzas y evidencias; la única verdad que avanza la fija el *gate de
  autonomía* (`gate.py`).
- **La IA acelera, nunca es requisito.** Sin OCR/GPU, el motor degrada a texto
  nativo + reglas y la captura continúa (`ocr.py`, `quality.py`).
- **Nada entra en la base, el RAG o un dataset sin pasar el gate.** Un documento
  rechazado no se indexa; uno enviado al Cockpit espera corrección humana.
- **Aislamiento por sociedad.** Toda consulta filtra por `legal_entity_id`
  (equivalente local de RLS), incluidos los chunks del RAG.
- **Trazabilidad total.** Cada paso emite un evento a un *ledger encadenado por
  hash*, verificable (`storage.py`).

## Instalación

```bash
pip install -r requirements.txt        # solo PyMuPDF es obligatorio
# opcional, para OCR real de escaneos/fotos:
#   pip install pytesseract pillow opencv-python-headless
```

## Uso rápido

```bash
# 1. Genera PDFs de muestra
python sample_data/make_samples.py

# 2. Procesa documentos (patrón de emisor con autonomía A2)
python -m gdp_ingest.cli --store ./_store ingest \
    sample_data/*.pdf --entity ACME_SL --channel email --level A2

# 3. Lista lo capturado en una sociedad
python -m gdp_ingest.cli --store ./_store list --entity ACME_SL

# 4. Consulta el RAG local (solo ve documentos de su sociedad)
python -m gdp_ingest.cli --store ./_store search "iva iberdrola" --entity ACME_SL

# 5. Verifica la integridad del ledger de auditoría
python -m gdp_ingest.cli --store ./_store verify
```

### Ejemplo de salida

```
✓ factura_iberdrola_ok.pdf  [c25d4d8f]
  tipo        : factura (conf 1.0)
  emisor      : Iberdrola
  campos      : fiscal_id=A95758389, total=121.0, iban=ES91…1332, …
  GATE        : AUTO (conf global 0.967, nivel A2)

⚑ factura_descuadre.pdf  [251448b4]
  validación  : ✗ cuadre_impuestos: base(200)+iva(21) ≠ total(250)
                ✗ cif_nif: B12345678 checksum inválido
  GATE        : COCKPIT (conf global 0.666)   ← error duro → revisión humana
```

## El pipeline de 10 pasos

Orquestado por `gdp_ingest/pipeline.py`, un paso por módulo:

| # | Paso | Módulo | Qué hace |
|---|------|--------|----------|
| 1 | **Ingesta** | `ingest.py` | SHA-256, MIME real por firma de bytes, `pii_flag`, canal |
| 2 | **Análisis** | `analyze.py` | PyMuPDF decide naturaleza de página: digital / escaneada / híbrida / baja calidad |
| 3 | **Calidad** | `quality.py` | Detección de documento, corrección de perspectiva y normalización de iluminación (OpenCV, opcional) |
| 4 | **OCR** | `ocr.py` | Texto nativo → PaddleOCR → Tesseract → **reglas** (degradado) |
| 5 | **Clasificar** | `classify.py` | Tipo documental + emisor por reglas ponderadas, con confianza 0–1 |
| 6 | **Extraer** | `extract.py` | CIF/NIF, fechas, importes (base/IVA/total), IBAN, nº factura |
| 7 | **Validar** | `validate.py` | Cuadre de impuestos, checksums CIF/IBAN, campos requeridos |
| 8 | **Gate** | `gate.py` | Autonomía A0–A3: auto vs. Cockpit vs. rechazo |
| 9 | **Guardar** | `storage.py` | Original write-once + base estructurada + ledger |
| 10 | **IA local** | `knowledge.py` | Chunking y RAG léxico con permisos por sociedad |

### El gate de autonomía (paso 8)

Combina la confianza de clasificación (30%), extracción (30%) y validación (40%)
en una confianza global, y la contrasta con el umbral del *nivel de patrón* del
emisor:

| Nivel | Significado | Umbral auto |
|-------|-------------|-------------|
| **A0** | Sin historial | ∞ (siempre Cockpit) |
| **A1** | Conocido, supervisado | 0.90 |
| **A2** | Graduado | 0.75 |
| **A3** | Plenamente autónomo | 0.60 |

**Reglas inviolables** (fuerzan Cockpit sea cual sea el nivel): cualquier error
duro de validación (checksum, descuadre) o la marca `pii_flag`. Un duplicado se
rechaza. El módulo nunca sube de nivel por sí mismo — eso lo gobierna el kernel.

## Modo degradado (sin OCR ni GPU)

Este prototipo se ejecuta con **solo PyMuPDF**: los PDFs digitales se leen por
texto nativo y todo lo demás cae al modo reglas, exactamente como exige el
anexo cuando "la GPU cae". Instalar `pytesseract`/`paddleocr`/`opencv` activa
los motores reales de OCR e imagen sin cambiar una línea del pipeline: el import
es perezoso y tolerante a fallos.

Con OpenCV instalado, el paso CALIDAD hace preproceso real sobre fotos: detecta
el papel en la escena, corrige la perspectiva y normaliza la iluminación antes
del OCR. En pruebas con fotos de móvil (vía WhatsApp), este paso es la
diferencia entre perder la columna de importes y extraerla íntegra. Si PaddleOCR
está instalado pero no puede descargar modelos (red restringida), el motor cae a
Tesseract sin reintentos por página.

## Correspondencia con el anexo

| Anexo (producción) | Aquí (prototipo local) |
|--------------------|------------------------|
| Kernel NestJS + BullMQ/Redis | `Pipeline` orquesta la secuencia; el "encolado" es una llamada |
| Workers Python (PyMuPDF, OpenCV) | `analyze.py`, `quality.py`, `ocr.py` |
| PaddleOCR/PP-Structure + Tesseract | motores opcionales con fallback y degradado (`ocr.py`) |
| LLM local (vLLM) para extracción JSON | extractor por reglas robusto (`extract.py`) |
| PostgreSQL 16 + pgvector + RLS | SQLite con filtrado por `legal_entity_id` (`storage.py`, `knowledge.py`) |
| MinIO (S3) originales inmutables | directorio `objects/entity/module/doc_id`, write-once |
| Ledger de eventos inmutable | tabla `ledger` encadenada por hash, verificable |
| Cockpit de revisión | decisión `COCKPIT` con evidencia editable en el JSON del documento |

## Tests

```bash
pip install pytest
python -m pytest -q
```

Cubren los validadores fiscales (checksums CIF/NIF/IBAN, cuadre de impuestos),
clasificación y extracción, el gate de autonomía, y la integración completa del
pipeline incluyendo **integridad del ledger**, **dedup** y **aislamiento del RAG
por sociedad**.

## Estructura

```
gdp_ingest/
  models.py       # dominio: Document, Page, campos, decisión, eventos
  validators.py   # checksums fiscales y cuadre de impuestos (puros)
  ingest.py       # 1 · hash, MIME, pii_flag
  analyze.py      # 2 · naturaleza de página + texto nativo (PyMuPDF)
  quality.py      # 3 · preproceso OpenCV (opcional)
  ocr.py          # 4 · jerarquía de motores con degradado a reglas
  classify.py     # 5 · tipo documental + emisor
  extract.py      # 6 · campos y entidades
  validate.py     # 7 · reglas de negocio
  gate.py         # 8 · gate de autonomía A0–A3
  storage.py      # 9 · base estructurada + objetos + ledger
  knowledge.py    # 10 · chunking + RAG con permisos
  pipeline.py     # orquestador de extremo a extremo
  cli.py          # interfaz de línea de comandos
tests/            # suite pytest
sample_data/      # generador de PDFs de muestra
```

---
*Confidencial · Anexo interno GDP System · prototipo de referencia del FILE 18.*
