"""Tests de integración del pipeline completo, el ledger y el RAG.

Requiere PyMuPDF para generar los PDFs de muestra; se omite si no está.
"""
import os

import pytest

pytest.importorskip("fitz")

from gdp_ingest import knowledge  # noqa: E402
from gdp_ingest.models import AutonomyLevel, Decision, EntityScope  # noqa: E402
from gdp_ingest.pipeline import Pipeline  # noqa: E402
from gdp_ingest.storage import Store  # noqa: E402
from sample_data.make_samples import (  # noqa: E402
    make_broken_invoice,
    make_contract,
    make_valid_invoice,
)


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / "store"))
    yield s
    s.close()


class TestPipeline:
    def test_valid_invoice_auto_and_indexed(self, store):
        path = make_valid_invoice()
        scope = EntityScope("ACME_SL")
        result = Pipeline(store).process(
            path, scope, "email", AutonomyLevel.A2
        )
        doc = result.document
        assert doc.classification.doc_type.value == "factura"
        assert doc.field_value("total") == 121.0
        assert doc.autonomy.decision == Decision.AUTO
        assert result.stored
        assert result.chunks_indexed > 0

    def test_broken_invoice_goes_to_cockpit(self, store):
        path = make_broken_invoice()
        result = Pipeline(store).process(
            path, EntityScope("ACME_SL"), "app", AutonomyLevel.A3
        )
        assert result.document.autonomy.decision == Decision.COCKPIT
        # No se indexa en el RAG hasta que haya corrección humana.
        assert result.chunks_indexed == 0

    def test_dedup_second_ingest(self, store):
        path = make_valid_invoice()
        scope = EntityScope("ACME_SL")
        Pipeline(store).process(path, scope, "email", AutonomyLevel.A2)
        second = Pipeline(store).process(path, scope, "email", AutonomyLevel.A2)
        assert second.document.is_duplicate
        assert second.document.autonomy.decision == Decision.REJECTED

    def test_contract_classified(self, store):
        path = make_contract()
        result = Pipeline(store).process(
            path, EntityScope("ACME_SL"), "scanner", AutonomyLevel.A1
        )
        assert result.document.classification.doc_type.value == "contrato"


class TestLedgerAndRag:
    def test_ledger_integrity(self, store):
        make_valid_invoice()
        Pipeline(store).process(
            make_valid_invoice(), EntityScope("ACME_SL"), "app", AutonomyLevel.A2
        )
        assert store.verify_ledger()

    def test_ledger_tamper_detected(self, store):
        Pipeline(store).process(
            make_valid_invoice(), EntityScope("ACME_SL"), "app", AutonomyLevel.A2
        )
        store.conn.execute("UPDATE ledger SET payload='HACKED' WHERE seq=1")
        store.conn.commit()
        assert not store.verify_ledger()

    def test_rag_isolation_by_entity(self, store):
        # Documento de ACME indexado; búsqueda desde OTRA_SL no lo ve.
        Pipeline(store).process(
            make_valid_invoice(), EntityScope("ACME_SL"), "app", AutonomyLevel.A2
        )
        acme_hits = knowledge.search(store, "suministro electrico", "ACME_SL")
        other_hits = knowledge.search(store, "suministro electrico", "OTRA_SL")
        assert len(acme_hits) > 0
        assert other_hits == []
