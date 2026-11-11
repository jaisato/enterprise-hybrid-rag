import pytest

from enterprise_hybrid_rag.evaluation.provenance import reference_error


@pytest.mark.parametrize("identifier", ["chunk_id", "source_id"])
def test_both_public_reference_contracts_and_access_boundaries(identifier: str) -> None:
    chunks = {
        "chunk": {
            "document_id": "document",
            "version_id": "v2",
            "locator": {"page": 2},
            "content": "Only authorized source text.",
        }
    }
    hit = {
        identifier: "chunk",
        "document_id": "document",
        "version_id": "v2",
        "version": 2,
        "locator": {"page": 2},
        "quote": "authorized source",
    }
    assert reference_error(hit, {"document": 2}, chunks) is None
    assert reference_error({}, {"document": 2}, chunks) == "unauthorized_source"
    assert reference_error(hit, {}, chunks) == "unauthorized_source"
    assert (
        reference_error(hit | {identifier: "missing"}, {"document": 2}, chunks)
        == "unauthorized_source"
    )
    assert reference_error(hit | {"version": 1}, {"document": 2}, chunks) == "obsolete_source"
    assert reference_error(hit | {"version_id": "v1"}, {"document": 2}, chunks) == "obsolete_source"
    assert (
        reference_error(hit | {"locator": {"page": 9}}, {"document": 2}, chunks) == "wrong_locator"
    )
    assert (
        reference_error(hit | {"quote": "invented"}, {"document": 2}, chunks) == "unverified_quote"
    )
    assert reference_error(hit | {"quote": ""}, {"document": 2}, chunks) == "unverified_quote"
    assert (
        reference_error(hit | {"document_id": "other"}, {"other": 2}, chunks)
        == "misattributed_source"
    )
