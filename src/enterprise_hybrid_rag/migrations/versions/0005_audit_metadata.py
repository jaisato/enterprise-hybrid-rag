"""Bounded metadata and correlation for protected audit events."""

from alembic import op

revision = "0005_audit_metadata"
down_revision = "0004_answer_audit"
branch_labels = None
depends_on = None

WRITER = """CREATE OR REPLACE FUNCTION rag.record_audit_event(
    request_id uuid, tenant_id uuid, resource_id uuid, action text, outcome text,
    details jsonb DEFAULT '{}'::jsonb)
    RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog
    AS $fn$
    DECLARE actor uuid := rag.current_actor();
    BEGIN
        IF actor IS NULL THEN
            RAISE EXCEPTION 'Authentication required' USING ERRCODE = '42501';
        END IF;
        INSERT INTO private.audit_events
            (actor_id, request_id, tenant_id, resource_id, action, outcome, details)
        VALUES (actor, request_id, tenant_id, resource_id, action, outcome, details);
    END
    $fn$"""


def upgrade() -> None:
    op.execute("""ALTER TABLE private.audit_events ADD COLUMN details jsonb NOT NULL
        DEFAULT '{}'::jsonb CHECK (jsonb_typeof(details)='object'
        AND octet_length(details::text)<=8192
        AND details - ARRAY['retrieval_ms','generation_ms','total_ms','embedder','reranker',
            'llm_model','sources','usage','status','reason']::text[] = '{}'::jsonb)""")
    op.execute("CREATE INDEX audit_events_request_idx ON private.audit_events (request_id)")
    op.execute("""CREATE INDEX audit_events_tenant_time_idx
        ON private.audit_events (tenant_id, occurred_at DESC, id)""")
    op.execute("DROP FUNCTION rag.record_audit_event(uuid,uuid,uuid,text,text)")
    op.execute(WRITER)
    op.execute("REVOKE ALL ON FUNCTION rag.record_audit_event FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION rag.record_audit_event TO rag_app")


def downgrade() -> None:
    # Preserve historical operational metadata on rollback, as with prior audit extensions.
    pass
