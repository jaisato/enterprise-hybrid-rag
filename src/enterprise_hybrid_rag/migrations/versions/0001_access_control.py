"""Tenant identities, revocable credentials, document RLS and protected audit envelopes."""

from alembic import op

revision = "0001_access_control"
down_revision = None
branch_labels = None
depends_on = None

STATEMENTS = (
    "CREATE SCHEMA private",
    "CREATE SCHEMA rag",
    "REVOKE ALL ON SCHEMA private FROM PUBLIC",
    "REVOKE ALL ON SCHEMA rag FROM PUBLIC",
    "CREATE TYPE rag.member_role AS ENUM ('viewer', 'editor', 'admin')",
    """CREATE TABLE private.tenants (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
        is_active boolean NOT NULL DEFAULT true
    )""",
    """CREATE TABLE private.users (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
        is_active boolean NOT NULL DEFAULT true
    )""",
    """CREATE TABLE private.memberships (
        user_id uuid NOT NULL REFERENCES private.users(id),
        tenant_id uuid NOT NULL REFERENCES private.tenants(id),
        role rag.member_role NOT NULL,
        PRIMARY KEY (user_id, tenant_id)
    )""",
    "CREATE INDEX memberships_tenant_idx ON private.memberships (tenant_id)",
    """CREATE TABLE private.api_tokens (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES private.users(id),
        digest bytea NOT NULL UNIQUE CHECK (octet_length(digest) = 32),
        created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
        revoked_at timestamptz
    )""",
    "CREATE INDEX api_tokens_user_idx ON private.api_tokens (user_id)",
    """CREATE FUNCTION rag.current_actor() RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
        AS $fn$
            SELECT t.user_id FROM private.api_tokens AS t
            JOIN private.users AS u ON u.id = t.user_id
            WHERE t.digest = CASE
                WHEN current_setting('app.token_digest', true) ~ '^[0-9a-f]{64}$'
                THEN decode(current_setting('app.token_digest', true), 'hex')
                ELSE NULL END
            AND t.revoked_at IS NULL AND t.expires_at > statement_timestamp()
            AND u.is_active
        $fn$""",
    """CREATE FUNCTION rag.current_identity()
        RETURNS TABLE (user_id uuid, display_name text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
        AS $fn$
            SELECT u.id, u.display_name FROM private.users AS u
            WHERE u.id = (SELECT rag.current_actor())
        $fn$""",
    """CREATE FUNCTION rag.has_role(target_tenant uuid, minimum_role rag.member_role)
        RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
        AS $fn$
            SELECT EXISTS (
                SELECT 1 FROM private.memberships AS m
                JOIN private.tenants AS t ON t.id = m.tenant_id
                WHERE m.user_id = (SELECT rag.current_actor())
                AND m.tenant_id = target_tenant AND m.role >= minimum_role AND t.is_active
            )
        $fn$""",
    """CREATE FUNCTION rag.current_memberships()
        RETURNS TABLE (tenant_id uuid, tenant_name text, role rag.member_role)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
        AS $fn$
            SELECT m.tenant_id, t.name, m.role FROM private.memberships AS m
            JOIN private.tenants AS t ON t.id = m.tenant_id
            WHERE m.user_id = (SELECT rag.current_actor()) AND t.is_active
            ORDER BY m.tenant_id
        $fn$""",
    """CREATE FUNCTION rag.list_members(target_tenant uuid)
        RETURNS TABLE (user_id uuid, display_name text, role rag.member_role)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
        AS $fn$
            SELECT u.id, u.display_name, m.role FROM private.memberships AS m
            JOIN private.users AS u ON u.id = m.user_id
            WHERE m.tenant_id = target_tenant
            AND rag.has_role(target_tenant, 'admin')
            ORDER BY u.id
        $fn$""",
    """CREATE TABLE rag.documents (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES private.tenants(id),
        title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
        required_role rag.member_role NOT NULL DEFAULT 'viewer',
        created_by uuid NOT NULL DEFAULT rag.current_actor() REFERENCES private.users(id),
        created_at timestamptz NOT NULL DEFAULT statement_timestamp()
    )""",
    "CREATE INDEX documents_tenant_idx ON rag.documents (tenant_id, created_at, id)",
    "ALTER TABLE rag.documents ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE rag.documents FORCE ROW LEVEL SECURITY",
    """CREATE POLICY documents_read ON rag.documents FOR SELECT
        USING (rag.has_role(tenant_id, required_role))""",
    """CREATE POLICY documents_create ON rag.documents FOR INSERT
        WITH CHECK (rag.has_role(tenant_id, 'editor')
            AND rag.has_role(tenant_id, required_role)
            AND created_by = (SELECT rag.current_actor()))""",
    """CREATE POLICY documents_update ON rag.documents FOR UPDATE
        USING (rag.has_role(tenant_id, 'editor') AND rag.has_role(tenant_id, required_role))
        WITH CHECK (rag.has_role(tenant_id, 'editor')
            AND rag.has_role(tenant_id, required_role))""",
    """CREATE POLICY documents_delete ON rag.documents FOR DELETE
        USING (rag.has_role(tenant_id, 'admin'))""",
    """CREATE TABLE private.audit_events (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        actor_id uuid NOT NULL REFERENCES private.users(id),
        request_id uuid NOT NULL,
        tenant_id uuid,
        resource_id uuid,
        action text NOT NULL CHECK (action IN ('identity.read', 'documents.list',
            'documents.read', 'members.list')),
        outcome text NOT NULL CHECK (outcome IN ('allowed', 'denied'))
    )""",
    "CREATE INDEX audit_events_actor_idx ON private.audit_events (actor_id, occurred_at)",
    """CREATE FUNCTION rag.record_audit_event(
        request_id uuid, tenant_id uuid, resource_id uuid, action text, outcome text)
        RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog
        AS $fn$
        DECLARE actor uuid := rag.current_actor();
        BEGIN
            IF actor IS NULL THEN
                RAISE EXCEPTION 'Authentication required' USING ERRCODE = '42501';
            END IF;
            INSERT INTO private.audit_events
                (actor_id, request_id, tenant_id, resource_id, action, outcome)
            VALUES (actor, request_id, tenant_id, resource_id, action, outcome);
        END
        $fn$""",
    "REVOKE ALL ON ALL FUNCTIONS IN SCHEMA rag FROM PUBLIC",
    "GRANT USAGE ON SCHEMA rag TO rag_app",
    "GRANT USAGE ON TYPE rag.member_role TO rag_app",
    "GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA rag TO rag_app",
    "GRANT SELECT, INSERT, DELETE ON rag.documents TO rag_app",
    "GRANT UPDATE (title) ON rag.documents TO rag_app",
    "GRANT SELECT ON public.alembic_version TO rag_app",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP SCHEMA rag CASCADE")
    op.execute("DROP SCHEMA private CASCADE")
