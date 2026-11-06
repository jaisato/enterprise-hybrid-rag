"""Versioned dense vectors and lexical features, protected by source chunk RLS."""

from alembic import op

revision = "0003_hybrid_retrieval"
down_revision = "0002_document_ingestion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE rag.chunk_features (
        chunk_id uuid NOT NULL REFERENCES rag.document_chunks(id) ON DELETE CASCADE,
        model_id text NOT NULL CHECK (length(model_id) BETWEEN 1 AND 100),
        content_sha256 bytea NOT NULL CHECK (octet_length(content_sha256) = 32),
        embedding public.vector(384) NOT NULL CHECK (public.vector_norm(embedding) > 0),
        term_counts jsonb NOT NULL CHECK (jsonb_typeof(term_counts) = 'object'),
        token_count integer NOT NULL CHECK (token_count BETWEEN 0 AND 1200),
        PRIMARY KEY (chunk_id, model_id)
    )""")
    op.execute("ALTER TABLE rag.chunk_features ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE rag.chunk_features FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY features_read ON rag.chunk_features FOR SELECT TO rag_app
        USING (EXISTS (SELECT 1 FROM rag.document_chunks AS c WHERE c.id=chunk_id))""")
    op.execute("""CREATE POLICY worker_access ON rag.chunk_features TO rag_worker
        USING (true) WITH CHECK (true)""")
    op.execute("GRANT SELECT ON rag.chunk_features TO rag_app")
    op.execute("GRANT SELECT, INSERT ON rag.chunk_features TO rag_worker")
    op.execute("ALTER TABLE private.audit_events DROP CONSTRAINT audit_events_action_check")
    op.execute("""ALTER TABLE private.audit_events ADD CONSTRAINT audit_events_action_check
        CHECK (action IN ('identity.read', 'documents.list', 'documents.read', 'members.list',
        'documents.upload', 'versions.list', 'versions.read', 'chunks.read', 'search.query'))""")


def downgrade() -> None:
    op.execute("DROP TABLE rag.chunk_features")
    # Preserve historical search audit events, as phase 3 does for ingestion events.
