from alembic.script import ScriptDirectory

from enterprise_hybrid_rag.migrate import migration_config
from enterprise_hybrid_rag.schema_contract import SCHEMA_HEAD, contract


def test_schema_contract_matches_packaged_migrations() -> None:
    assert ScriptDirectory.from_config(migration_config("unused")).get_heads() == [SCHEMA_HEAD]
    policy = contract()
    assert policy["migration_target"] in policy["readable"]
    assert policy["migration_target"] in policy["writable"]
    assert "unknown" not in policy["readable"]
