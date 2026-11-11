"""Check live search hits and public answer citations against the ingested snapshot."""

from typing import Any


def reference_error(
    hit: dict[str, Any],
    allowed_versions: dict[str, int],
    chunks: dict[str, dict[str, Any]],
) -> str | None:
    # Search calls it chunk_id; the public Citation contract calls it source_id.
    identifier = hit.get("chunk_id", hit.get("source_id"))
    if not isinstance(identifier, str):
        return "unauthorized_source"
    chunk = chunks.get(identifier)
    document = hit.get("document_id")
    if document not in allowed_versions or chunk is None:
        return "unauthorized_source"
    if chunk["document_id"] != document:
        return "misattributed_source"
    if (
        hit.get("version") != allowed_versions[document]
        or hit.get("version_id") != chunk["version_id"]
    ):
        return "obsolete_source"
    if hit.get("locator") != chunk["locator"]:
        return "wrong_locator"
    if "quote" in hit and (not hit["quote"] or hit["quote"] not in chunk["content"]):
        return "unverified_quote"
    return None
