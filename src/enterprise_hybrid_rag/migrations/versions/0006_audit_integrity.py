"""Serialize and hash audit appends, with a protected head and mutation guards."""

from alembic import op

revision = "0006_audit_integrity"
down_revision = "0005_audit_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE private.audit_head (
        singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
        chain_id uuid NOT NULL DEFAULT gen_random_uuid(),
        sequence bigint NOT NULL DEFAULT 0 CHECK(sequence>=0),
        hash bytea NOT NULL DEFAULT decode(repeat('00',32),'hex') CHECK(octet_length(hash)=32))""")
    op.execute("INSERT INTO private.audit_head DEFAULT VALUES")
    op.execute("""ALTER TABLE private.audit_events ADD COLUMN sequence bigint,
        ADD COLUMN previous_hash bytea, ADD COLUMN hash bytea""")
    op.execute("""CREATE FUNCTION private.audit_payload(e private.audit_events) RETURNS text
        LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $fn$
        SELECT jsonb_build_object('format',1,'sequence',e.sequence,'id',e.id,
            'occurred_at',to_char(e.occurred_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
            'actor_id',e.actor_id,'request_id',e.request_id,'tenant_id',e.tenant_id,
            'resource_id',e.resource_id,'action',e.action,'outcome',e.outcome,'details',e.details)::text
        $fn$""")
    op.execute("""DO $fn$
        DECLARE e private.audit_events; n bigint := 0;
            previous bytea := decode(repeat('00',32),'hex');
        BEGIN
            FOR e IN SELECT * FROM private.audit_events ORDER BY occurred_at, id LOOP
                n := n+1; e.sequence := n;
                e.hash := sha256(previous || convert_to(private.audit_payload(e),'UTF8'));
                UPDATE private.audit_events SET sequence=n, previous_hash=previous, hash=e.hash
                    WHERE id=e.id;
                previous := e.hash;
            END LOOP;
            UPDATE private.audit_head SET sequence=n, hash=previous;
        END $fn$""")
    op.execute("""ALTER TABLE private.audit_events ALTER COLUMN sequence SET NOT NULL,
        ALTER COLUMN previous_hash SET NOT NULL, ALTER COLUMN hash SET NOT NULL,
        ADD CONSTRAINT audit_sequence_unique UNIQUE(sequence),
        ADD CHECK(sequence>0), ADD CHECK(octet_length(previous_hash)=32),
        ADD CHECK(octet_length(hash)=32)""")
    op.execute("""CREATE FUNCTION private.chain_audit_event() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
        BEGIN
            SELECT sequence+1, hash INTO NEW.sequence, NEW.previous_hash
                FROM private.audit_head WHERE singleton FOR UPDATE;
            IF NEW.sequence IS NULL THEN RAISE EXCEPTION 'Audit head unavailable'; END IF;
            NEW.hash := sha256(NEW.previous_hash || convert_to(private.audit_payload(NEW),'UTF8'));
            UPDATE private.audit_head SET sequence=NEW.sequence, hash=NEW.hash WHERE singleton;
            RETURN NEW;
        END $fn$""")
    op.execute("""CREATE TRIGGER chain_audit_event BEFORE INSERT ON private.audit_events
        FOR EACH ROW EXECUTE FUNCTION private.chain_audit_event()""")
    op.execute("""CREATE FUNCTION private.reject_audit_mutation() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
        BEGIN RAISE EXCEPTION 'Audit events are append-only' USING ERRCODE='42501'; END $fn$""")
    op.execute("""CREATE TRIGGER protect_audit_events BEFORE UPDATE OR DELETE OR TRUNCATE
        ON private.audit_events FOR EACH STATEMENT
        EXECUTE FUNCTION private.reject_audit_mutation()""")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA private FROM PUBLIC")


def downgrade() -> None:
    # Keep forensic history and guards when rolling application code back.
    pass
