"""Tenant-wide admission/concurrency and permission-scoped operational reads."""

from alembic import op

revision = "0007_usage_controls"
down_revision = "0006_audit_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE private.audit_events DROP CONSTRAINT audit_events_details_check")
    op.execute("""ALTER TABLE private.audit_events ADD CONSTRAINT audit_events_details_check
        CHECK (jsonb_typeof(details)='object' AND octet_length(details::text)<=8192
        AND details - ARRAY['retrieval_ms','generation_ms','total_ms','embedder','reranker',
            'llm_model','sources','usage','status','reason','llm_attempted']::text[]
            = '{}'::jsonb)""")
    op.execute("""CREATE TABLE private.tenant_limits (
        tenant_id uuid PRIMARY KEY REFERENCES private.tenants(id) ON DELETE CASCADE,
        requests_per_minute integer NOT NULL DEFAULT 30
            CHECK(requests_per_minute BETWEEN 1 AND 600),
        max_concurrent integer NOT NULL DEFAULT 2 CHECK(max_concurrent BETWEEN 1 AND 8),
        window_start timestamptz NOT NULL DEFAULT '-infinity',
        requests integer NOT NULL DEFAULT 0 CHECK(requests>=0))""")
    op.execute("""CREATE TABLE private.answer_leases (
        id uuid PRIMARY KEY,
        tenant_id uuid NOT NULL REFERENCES private.tenants(id) ON DELETE CASCADE,
        expires_at timestamptz NOT NULL)""")
    op.execute(
        "CREATE INDEX answer_leases_tenant_idx ON private.answer_leases(tenant_id,expires_at)"
    )
    op.execute("""CREATE FUNCTION rag.admit_answer(target uuid) RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
        DECLARE limits private.tenant_limits; bucket timestamptz;
        BEGIN
            IF NOT rag.has_role(target,'viewer') THEN
                RAISE EXCEPTION 'Tenant permission required' USING ERRCODE='42501'; END IF;
            INSERT INTO private.tenant_limits(tenant_id) VALUES(target) ON CONFLICT DO NOTHING;
            SELECT * INTO limits FROM private.tenant_limits WHERE tenant_id=target FOR UPDATE;
            bucket := clock_timestamp();
            IF bucket>=limits.window_start+interval '60s' THEN
                UPDATE private.tenant_limits SET window_start=bucket, requests=1
                    WHERE tenant_id=target;
                RETURN true;
            END IF;
            IF limits.requests>=limits.requests_per_minute THEN RETURN false; END IF;
            UPDATE private.tenant_limits SET requests=requests+1 WHERE tenant_id=target;
            RETURN true;
        END $fn$""")
    op.execute("""CREATE FUNCTION rag.acquire_answer_slot(target uuid, lease uuid) RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
        DECLARE capacity integer;
        BEGIN
            IF NOT rag.has_role(target,'viewer') THEN
                RAISE EXCEPTION 'Tenant permission required' USING ERRCODE='42501'; END IF;
            INSERT INTO private.tenant_limits(tenant_id) VALUES(target) ON CONFLICT DO NOTHING;
            SELECT max_concurrent INTO capacity FROM private.tenant_limits
                WHERE tenant_id=target FOR UPDATE;
            DELETE FROM private.answer_leases WHERE tenant_id=target
                AND expires_at<=clock_timestamp();
            IF (SELECT count(*) FROM private.answer_leases WHERE tenant_id=target)>=capacity THEN
                RETURN false; END IF;
            INSERT INTO private.answer_leases
                VALUES(lease,target,clock_timestamp()+interval '120s');
            RETURN true;
        END $fn$""")
    # An opaque capability distinct from the request ID permits release after revocation.
    op.execute("""CREATE FUNCTION rag.release_answer_slot(lease uuid) RETURNS void
        LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
        DELETE FROM private.answer_leases WHERE id=lease
        $fn$""")
    op.execute("ALTER TABLE private.audit_events DROP CONSTRAINT audit_events_action_check")
    op.execute("""ALTER TABLE private.audit_events ADD CONSTRAINT audit_events_action_check
        CHECK (action IN ('identity.read','documents.list','documents.read','members.list',
        'documents.upload','versions.list','versions.read','chunks.read','search.query',
        'answers.request','answers.complete','observability.read'))""")
    op.execute("""CREATE INDEX audit_events_tenant_sequence_idx
        ON private.audit_events(tenant_id,sequence DESC)""")
    op.execute("""CREATE FUNCTION rag.audit_page(target uuid, before_id uuid, page_size integer)
        RETURNS TABLE(id uuid, occurred_at timestamptz, actor_id uuid, request_id uuid,
            resource_id uuid, action text, outcome text, details jsonb)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $fn$
        SELECT e.id,e.occurred_at,e.actor_id,e.request_id,e.resource_id,e.action,e.outcome,e.details
        FROM private.audit_events e WHERE rag.has_role(target,'admin') AND e.tenant_id=target
        AND (before_id IS NULL OR e.sequence < (SELECT a.sequence FROM private.audit_events a
            WHERE a.id=before_id AND a.tenant_id=target))
        ORDER BY e.sequence DESC LIMIT greatest(1,least(page_size,100))
        $fn$""")
    op.execute("""CREATE FUNCTION rag.observability_summary(target uuid) RETURNS jsonb
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $fn$
        SELECT CASE WHEN rag.has_role(target,'admin') THEN (
            SELECT jsonb_build_object(
                'prepared',count(*) FILTER(WHERE action='answers.request' AND outcome='allowed'),
                'answered',count(*) FILTER(WHERE action='answers.complete' AND outcome='allowed'
                    AND details->>'status'='answered'),
                'abstained',count(*) FILTER(WHERE action='answers.complete' AND outcome='allowed'
                    AND details->>'status'='abstained'),
                'denied',count(*) FILTER(WHERE outcome='denied'),
                'completed',count(*) FILTER(WHERE action='answers.complete'),
                'reported_tokens',coalesce(sum((details->'usage'->>'total_tokens')::numeric)
                    FILTER(WHERE action='answers.complete'),0),
                'unknown_usage',count(*) FILTER(WHERE action='answers.complete'
                    AND (details->>'llm_attempted'='true' OR
                        (NOT details ? 'llm_attempted'
                        AND details->>'reason' IS DISTINCT FROM 'no_evidence'))
                    AND NOT details ? 'usage'),
                'p50_ms',percentile_cont(0.50) WITHIN GROUP(ORDER BY (details->>'total_ms')::float8)
                    FILTER(WHERE action='answers.complete'),
                'p95_ms',percentile_cont(0.95) WITHIN GROUP(ORDER BY (details->>'total_ms')::float8)
                    FILTER(WHERE action='answers.complete'),
                'requests_per_minute',coalesce((SELECT requests_per_minute
                    FROM private.tenant_limits
                    WHERE tenant_id=target),30),
                'max_concurrent',coalesce((SELECT max_concurrent FROM private.tenant_limits
                    WHERE tenant_id=target),2),
                'in_flight',(SELECT count(*) FROM private.answer_leases
                    WHERE tenant_id=target AND expires_at>statement_timestamp()))
            FROM private.audit_events WHERE tenant_id=target
            AND occurred_at>=statement_timestamp()-interval '24 hours'
        ) ELSE NULL END
        $fn$""")
    for name in (
        "admit_answer",
        "acquire_answer_slot",
        "release_answer_slot",
        "audit_page",
        "observability_summary",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION rag.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION rag.{name} TO rag_app")


def downgrade() -> None:
    # Retain counters and audit history when rolling application code back.
    pass
