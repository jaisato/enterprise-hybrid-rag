"""Allow answer preparation and completion events without logging prompts or output."""

from alembic import op

revision = "0004_answer_audit"
down_revision = "0003_hybrid_retrieval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE private.audit_events DROP CONSTRAINT audit_events_action_check")
    op.execute("""ALTER TABLE private.audit_events ADD CONSTRAINT audit_events_action_check
        CHECK (action IN ('identity.read', 'documents.list', 'documents.read', 'members.list',
        'documents.upload', 'versions.list', 'versions.read', 'chunks.read', 'search.query',
        'answers.request', 'answers.complete'))""")


def downgrade() -> None:
    # Retain historical answer events, following the ingestion/retrieval migrations.
    pass
