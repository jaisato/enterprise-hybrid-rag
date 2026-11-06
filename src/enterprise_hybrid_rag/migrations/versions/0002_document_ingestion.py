"""Durable document versions, an ingestion queue, and permission-aware source chunks."""

from alembic import op

revision = "0002_document_ingestion"
down_revision = "0001_access_control"
branch_labels = None
depends_on = None

STATEMENTS = (
    "ALTER TABLE rag.documents ADD CONSTRAINT documents_id_tenant UNIQUE (id, tenant_id)",
    "ALTER TABLE rag.documents ADD COLUMN active_version integer",
    """CREATE TABLE rag.document_versions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        document_id uuid NOT NULL,
        tenant_id uuid NOT NULL,
        version integer NOT NULL CHECK (version > 0),
        created_by uuid NOT NULL DEFAULT rag.current_actor() REFERENCES private.users(id),
        created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        request_key uuid NOT NULL,
        request_fingerprint bytea NOT NULL CHECK (octet_length(request_fingerprint) = 32),
        filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 255),
        media_type text NOT NULL CHECK (media_type IN ('application/pdf',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document')),
        source bytea NOT NULL CHECK (octet_length(source) BETWEEN 1 AND 10485760),
        source_sha256 bytea NOT NULL CHECK (source_sha256 = sha256(source)),
        status text NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
        attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
        error_code text CHECK (error_code IN ('invalid_document', 'encrypted_document',
            'no_extractable_text', 'document_limit', 'parser_timeout', 'parser_failed',
            'lease_expired')),
        parser_version text,
        chunk_count integer NOT NULL DEFAULT 0 CHECK (chunk_count BETWEEN 0 AND 2000),
        completed_at timestamptz,
        UNIQUE (document_id, version),
        UNIQUE (tenant_id, created_by, request_key),
        FOREIGN KEY (document_id, tenant_id) REFERENCES rag.documents(id, tenant_id)
            ON DELETE CASCADE
    )""",
    """ALTER TABLE rag.documents ADD CONSTRAINT documents_active_version_fk
        FOREIGN KEY (id, active_version) REFERENCES rag.document_versions(document_id, version)
        DEFERRABLE INITIALLY DEFERRED""",
    """CREATE TABLE rag.ingestion_jobs (
        version_id uuid PRIMARY KEY REFERENCES rag.document_versions(id) ON DELETE CASCADE,
        available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        lease_token uuid,
        lease_expires_at timestamptz,
        CHECK ((lease_token IS NULL) = (lease_expires_at IS NULL))
    )""",
    "CREATE INDEX ingestion_jobs_available_idx ON rag.ingestion_jobs (available_at, version_id)",
    """CREATE TABLE rag.document_chunks (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        version_id uuid NOT NULL REFERENCES rag.document_versions(id) ON DELETE CASCADE,
        ordinal integer NOT NULL CHECK (ordinal BETWEEN 0 AND 1999),
        kind text NOT NULL CHECK (kind IN ('text', 'table')),
        content text NOT NULL CHECK (length(content) BETWEEN 1 AND 1200),
        locator jsonb NOT NULL CHECK (jsonb_typeof(locator) = 'object'),
        content_sha256 bytea NOT NULL CHECK (content_sha256 = sha256(convert_to(content, 'UTF8'))),
        UNIQUE (version_id, ordinal)
    )""",
    """ALTER TABLE private.audit_events DROP CONSTRAINT audit_events_action_check""",
    """ALTER TABLE private.audit_events ADD CONSTRAINT audit_events_action_check
        CHECK (action IN ('identity.read', 'documents.list', 'documents.read', 'members.list',
            'documents.upload', 'versions.list', 'versions.read', 'chunks.read'))""",
    "GRANT USAGE ON SCHEMA rag TO rag_worker",
    "GRANT USAGE ON TYPE rag.member_role TO rag_worker",
    "GRANT SELECT ON public.alembic_version TO rag_worker",
    "GRANT SELECT ON rag.documents TO rag_worker",
    "GRANT UPDATE (active_version) ON rag.documents TO rag_worker",
    "GRANT SELECT ON rag.document_versions TO rag_app, rag_worker",
    """GRANT INSERT (document_id, tenant_id, version, request_key, request_fingerprint,
        filename, media_type, source, source_sha256) ON rag.document_versions TO rag_app""",
    """GRANT UPDATE (status, attempts, error_code, parser_version, chunk_count, completed_at)
        ON rag.document_versions TO rag_worker""",
    "GRANT INSERT (version_id) ON rag.ingestion_jobs TO rag_app",
    "GRANT SELECT, UPDATE ON rag.ingestion_jobs TO rag_worker",
    "GRANT SELECT ON rag.document_chunks TO rag_app",
    "GRANT SELECT, INSERT, DELETE ON rag.document_chunks TO rag_worker",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)
    # The worker has a distinct, explicitly trusted ingestion role. It cannot administer users,
    # issue credentials, create documents, or change a document's tenant/required role.
    for policy in ("read", "create", "update", "delete"):
        op.execute(f"ALTER POLICY documents_{policy} ON rag.documents TO rag_app, rag_migrator")
    for table in ("documents", "document_versions", "ingestion_jobs", "document_chunks"):
        if table != "documents":
            op.execute(f"ALTER TABLE rag.{table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE rag.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY worker_access ON rag.{table} TO rag_worker USING (true) "
            "WITH CHECK (true)"
        )
    op.execute("""CREATE POLICY versions_read ON rag.document_versions FOR SELECT
        TO rag_app, rag_migrator USING (EXISTS (
            SELECT 1 FROM rag.documents AS d WHERE d.id = document_id))""")
    op.execute("""CREATE POLICY versions_create ON rag.document_versions FOR INSERT
        TO rag_app WITH CHECK (created_by = (SELECT rag.current_actor())
            AND rag.has_role(tenant_id, 'editor') AND EXISTS (
                SELECT 1 FROM rag.documents AS d WHERE d.id = document_id))""")
    op.execute("""CREATE POLICY jobs_create ON rag.ingestion_jobs FOR INSERT TO rag_app
        WITH CHECK (EXISTS (SELECT 1 FROM rag.document_versions AS v
            WHERE v.id = version_id AND v.created_by = (SELECT rag.current_actor())
            AND rag.has_role(v.tenant_id, 'editor')))""")
    op.execute("""CREATE POLICY chunks_read ON rag.document_chunks FOR SELECT
        TO rag_app, rag_migrator USING (EXISTS (SELECT 1 FROM rag.document_versions AS v
            WHERE v.id = version_id AND v.status = 'ready'))""")


def downgrade() -> None:
    op.execute("ALTER TABLE rag.documents DROP CONSTRAINT documents_active_version_fk")
    op.execute("DROP TABLE rag.document_chunks, rag.ingestion_jobs, rag.document_versions")
    op.execute("ALTER TABLE rag.documents DROP COLUMN active_version")
    op.execute("ALTER TABLE rag.documents DROP CONSTRAINT documents_id_tenant")
    op.execute("DROP POLICY worker_access ON rag.documents")
    op.execute("REVOKE ALL ON rag.documents FROM rag_worker")
    op.execute("REVOKE ALL ON public.alembic_version FROM rag_worker")
    op.execute("REVOKE ALL ON TYPE rag.member_role FROM rag_worker")
    op.execute("REVOKE ALL ON SCHEMA rag FROM rag_worker")
    for policy in ("read", "create", "update", "delete"):
        op.execute(f"ALTER POLICY documents_{policy} ON rag.documents TO PUBLIC")
    # Keep audit history across a downgrade; the original constraint cannot accept new actions.
