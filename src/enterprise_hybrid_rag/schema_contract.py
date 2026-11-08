"""Explicit application/schema compatibility; expand this only with migration tests."""

SCHEMA_HEAD = "0007_usage_controls"
READABLE_SCHEMAS = frozenset({SCHEMA_HEAD})
WRITABLE_SCHEMAS = frozenset({SCHEMA_HEAD})


def contract() -> dict[str, object]:
    return {
        "format": 1,
        "migration_target": SCHEMA_HEAD,
        "readable": sorted(READABLE_SCHEMAS),
        "writable": sorted(WRITABLE_SCHEMAS),
    }


if __name__ == "__main__":
    import json

    print(json.dumps(contract()))
