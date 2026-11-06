import hashlib
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from docx import Document

from enterprise_hybrid_rag import assets, extraction, ocr
from enterprise_hybrid_rag.assets import Artifact, provision
from enterprise_hybrid_rag.extraction import ExtractionError, extract
from enterprise_hybrid_rag.ingestion_models import DOCX, PDF, Locator
from enterprise_hybrid_rag.worker import parse_isolated
from tests.document_factory import pdf_bytes, scanned_image, scanned_pdf


def test_scanned_pdf_uses_local_spanish_english_ocr_and_preserves_page() -> None:
    result = extract(scanned_pdf(), PDF)
    content = " ".join(chunk.content for chunk in result.chunks).lower()
    assert "vacaciones" in content and "remote work" in content
    assert all(chunk.locator.method == "ocr" and chunk.locator.page == 1 for chunk in result.chunks)
    assert all(
        chunk.locator.confidence is not None and chunk.locator.confidence > 60
        for chunk in result.chunks
    )
    assert result.parser_version == "pdfplumber-docx-ocr-v2"


async def test_ocr_works_inside_the_resource_limited_child() -> None:
    result = await parse_isolated(scanned_pdf(), PDF, 40)
    assert "vacaciones" in " ".join(chunk.content for chunk in result.chunks).lower()


def test_native_pdf_does_not_invoke_ocr() -> None:
    with patch.object(extraction, "recognize", side_effect=AssertionError("unnecessary OCR")):
        result = extract(pdf_bytes(), PDF)
    assert all(chunk.locator.method == "native" for chunk in result.chunks)
    # Previously stored phase-3 locators still deserialize without new fields.
    assert Locator.model_validate({"format": "pdf", "page": 1}).method == "native"


def test_docx_embedded_scan_retains_paragraph_and_image_reference() -> None:
    document = Document()
    image_bytes = BytesIO()
    with scanned_image() as image:
        image.save(image_bytes, format="PNG")
    image_bytes.seek(0)
    document.add_heading("Escaneado", 1)
    document.add_picture(image_bytes)
    output = BytesIO()
    document.save(output)
    result = extract(output.getvalue(), DOCX)
    chunks = [chunk for chunk in result.chunks if chunk.locator.method == "ocr"]
    assert chunks and "vacaciones" in chunks[0].content.lower()
    assert chunks[0].locator.paragraph == 2 and chunks[0].locator.image == 1


def test_missing_ocr_assets_fail_without_native_error_details(tmp_path: Path) -> None:
    with scanned_image() as image:
        with pytest.raises(ocr.OCRError, match="OCR engine"):
            ocr.recognize(image, tmp_path)


def test_ocr_failure_is_sanitized_and_limits_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        extraction,
        "recognize",
        lambda image: (_ for _ in ()).throw(ocr.OCRError("private content")),
    )
    with pytest.raises(ExtractionError, match="parser_failed"):
        extract(scanned_pdf(), PDF)
    monkeypatch.setattr(extraction, "MAX_OCR_IMAGES", 0)
    with pytest.raises(ExtractionError, match="document_limit"):
        extract(scanned_pdf(), PDF)


def test_oversized_docx_image_is_rejected_before_decoding(monkeypatch: pytest.MonkeyPatch) -> None:
    data = BytesIO()
    with scanned_image() as image:
        image.save(data, format="PNG")
    monkeypatch.setattr(ocr, "MAX_IMAGE_PIXELS", 10)
    with pytest.raises(ocr.OCRError, match="pixel limit"):
        ocr.image_from_bytes(data.getvalue())


def test_asset_provisioning_is_verified_atomic_and_offline_on_cache_hit(tmp_path: Path) -> None:
    data = b"synthetic model"
    artifact = Artifact(
        "model.bin", "https://example.invalid/model", hashlib.sha256(data).hexdigest(), len(data)
    )
    with patch.object(assets.urllib.request, "urlopen", return_value=BytesIO(data)):
        provision(tmp_path, (artifact,))
    with patch.object(assets.urllib.request, "urlopen", side_effect=AssertionError("offline")):
        provision(tmp_path, (artifact,))
    assert (tmp_path / "model.bin").read_bytes() == data
    assert not list(tmp_path.glob(".download-*"))


@pytest.mark.parametrize("data", [b"wrong", b"exceeds allowed size"])
def test_invalid_asset_never_replaces_existing_file(tmp_path: Path, data: bytes) -> None:
    (tmp_path / "model.bin").write_bytes(b"original")
    artifact = Artifact("model.bin", "https://example.invalid/model", "0" * 64, 5)
    with patch.object(assets.urllib.request, "urlopen", return_value=BytesIO(data)):
        with pytest.raises(ValueError):
            provision(tmp_path, (artifact,))
    assert (tmp_path / "model.bin").read_bytes() == b"original"
    assert not list(tmp_path.glob(".download-*"))
