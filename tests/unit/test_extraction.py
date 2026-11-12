import asyncio
import json
from io import BytesIO
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest

from enterprise_hybrid_rag import extraction
from enterprise_hybrid_rag.extraction import (
    ChunkBuilder,
    ExtractionError,
    check_docx_archive,
    extract,
)
from enterprise_hybrid_rag.ingestion_models import DOCX, PDF, Locator
from enterprise_hybrid_rag.worker import parse_isolated
from tests.document_factory import docx_bytes, pdf_bytes


def test_docx_preserves_order_sections_table_columns_and_references() -> None:
    result = extract(docx_bytes(), DOCX)
    assert [chunk.ordinal for chunk in result.chunks] == list(range(len(result.chunks)))
    assert result.chunks[0].content == "Recursos humanos"
    assert result.chunks[1].locator.paragraph == 2
    assert result.chunks[1].locator.section == "Recursos humanos"
    tables = [chunk for chunk in result.chunks if chunk.kind == "table"]
    assert json.loads(tables[1].content) == {
        "header": ["Concepto", "Valor"],
        "cells": ["Vacaciones", "20 días"],
    }
    assert tables[1].locator.table == 1 and tables[1].locator.row == 2
    assert "Referencia:" in result.chunks[-1].content


def test_pdf_preserves_pages_tables_coordinates_without_duplicate_body_cells() -> None:
    result = extract(pdf_bytes(), PDF)
    assert {chunk.locator.page for chunk in result.chunks} == {1, 2}
    tables = [chunk for chunk in result.chunks if chunk.kind == "table"]
    assert len(tables) == 4
    assert all(chunk.locator.bbox is not None for chunk in tables)
    assert json.loads(tables[1].content)["cells"] == ["Vacaciones", "20 días"]
    body = " ".join(chunk.content for chunk in result.chunks if chunk.kind == "text")
    assert "Referencia:" in body and "Vacaciones" not in body


def test_chunk_boundaries_are_deterministic_and_reconstructable_with_overlap() -> None:
    content = "Á" * 4000
    builder = ChunkBuilder()
    builder.add(content, Locator(format="docx", paragraph=1))
    assert len(builder.chunks) == 4
    assert all(
        chunk.content == content[chunk.locator.start : chunk.locator.end]
        for chunk in builder.chunks
    )
    assert builder.chunks[1].locator.start == builder.chunks[0].locator.end - 150
    assert builder.chunks[-1].locator.end == len(content)
    assert extract(docx_bytes(content), DOCX) == extract(docx_bytes(content), DOCX)


@pytest.mark.parametrize(
    "data,media,code",
    [
        (b"", PDF, "document_limit"),
        (b"x" * (10485760 + 1), PDF, "document_limit"),
        (b"%PDF-invalid", PDF, "invalid_document"),
        (b"PK\x03\x04invalid", DOCX, "invalid_document"),
        (b"not a pdf", PDF, "invalid_document"),
        (b"%PDF-", "text/plain", "invalid_document"),
    ],
)
def test_invalid_inputs_return_only_safe_error_codes(data: bytes, media: str, code: str) -> None:
    with pytest.raises(ExtractionError, match=code):
        extract(data, media)


def test_image_only_or_blank_pdf_is_explicitly_unsupported_without_ocr() -> None:
    with pytest.raises(ExtractionError, match="no_extractable_text"):
        extract(pdf_bytes(blank=True), PDF)


@pytest.mark.parametrize("password", ["", None])
def test_password_protected_pdfs_are_rejected(password: str | None) -> None:
    # Both password-required and empty-user-password encryption are disallowed.
    from reportlab.lib.pdfencrypt import StandardEncryption
    from reportlab.pdfgen import canvas

    output = BytesIO()
    pdf = canvas.Canvas(
        output, encrypt=StandardEncryption(password or "", ownerPassword=uuid4().hex)
    )
    pdf.drawString(50, 750, "Private document")
    pdf.save()
    with pytest.raises(ExtractionError, match="encrypted_document"):
        extract(output.getvalue(), PDF)
    with pytest.raises(ExtractionError, match="encrypted_document"):
        extract(pdf_bytes(password=uuid4().hex), PDF)


def test_nested_docx_tables_fail_instead_of_silently_losing_content() -> None:
    with pytest.raises(ExtractionError, match="invalid_document"):
        extract(docx_bytes(nested=True), DOCX)


def test_pdf_page_limit() -> None:
    with pytest.raises(ExtractionError, match="document_limit"):
        extract(pdf_bytes(blank=True, pages=201), PDF)


@pytest.mark.parametrize(
    "name,data,compression,code",
    [
        ("../escape.xml", b"x", ZIP_STORED, "invalid_document"),
        ("/escape.xml", b"x", ZIP_STORED, "invalid_document"),
        ("word/vbaProject.bin", b"x", ZIP_STORED, "invalid_document"),
        ("word/document.xml", b"<!DOCTYPE doc []>", ZIP_STORED, "invalid_document"),
        (
            "word/document.xml",
            b"<!ENTITY secret SYSTEM 'file:///etc/passwd'>",
            ZIP_STORED,
            "invalid_document",
        ),
        ("large.xml", b"x" * 100000, ZIP_DEFLATED, "document_limit"),
    ],
)
def test_unsafe_docx_packages_are_rejected(
    name: str, data: bytes, compression: int, code: str
) -> None:
    output = BytesIO()
    with ZipFile(output, "w", compression=compression) as archive:
        archive.writestr("[Content_Types].xml", "<Types />")
        if name != "word/document.xml":
            archive.writestr("word/document.xml", "<Document />")
        archive.writestr(name, data)
    with pytest.raises(ExtractionError, match=code):
        check_docx_archive(output.getvalue())


def test_zip_is_not_enough_to_be_a_docx() -> None:
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("unrelated.txt", "hello")
    with pytest.raises(ExtractionError, match="invalid_document"):
        check_docx_archive(output.getvalue())


def test_text_and_chunk_limits_are_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    builder = ChunkBuilder()
    with pytest.raises(ExtractionError, match="document_limit"):
        builder.add("x" * 1000001, Locator(format="pdf", page=1))
    monkeypatch.setattr(extraction, "MAX_CHUNKS", 1)
    builder = ChunkBuilder()
    with pytest.raises(ExtractionError, match="document_limit"):
        builder.add("x" * 2400, Locator(format="pdf", page=1))


def test_normalization_empty_cells_and_empty_tables() -> None:
    assert extraction.normalize("  A\x00\tB  e\u0301 ") == "A B é"
    builder = ChunkBuilder()
    locator = Locator(format="docx", table=1)
    builder.table([], locator)
    builder.table([["", ""], ["", "text|with delimiter"]], locator)
    assert len(builder.chunks) == 1
    assert json.loads(builder.chunks[0].content)["cells"] == ["", "text|with delimiter"]


async def test_real_child_parser_success_safe_failure_and_timeout() -> None:
    assert (await parse_isolated(docx_bytes(), DOCX, 10)).chunks
    with pytest.raises(ExtractionError, match="invalid_document"):
        await parse_isolated(b"%PDF-invalid", PDF, 10)
    with pytest.raises(ExtractionError, match="parser_timeout"):
        await parse_isolated(docx_bytes(), DOCX, 0.00001)


async def test_cancelled_parser_is_reaped() -> None:
    task = asyncio.create_task(parse_isolated(pdf_bytes(pages=100), PDF, 60))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_native_pdf_column_reading_order_does_not_interleave_policies():
    from reportlab.pdfgen import canvas

    output = BytesIO()
    pdf = canvas.Canvas(output)
    for x, lines in (
        (40, ["Expenses require approval.", "Keep original receipts."]),
        (320, ["Donations are prohibited.", "No political exceptions apply."]),
    ):
        for index, line in enumerate(lines):
            pdf.drawString(x, 740 - index * 20, line)
    pdf.save()
    body = "\n".join(c.content for c in extract(output.getvalue(), PDF).chunks)
    assert body.index("Keep original") < body.index("Donations are")
    assert "Donations are prohibited.\nNo political exceptions apply." in body


def test_sentence_chunks_preserve_exact_offsets_and_word_boundaries():
    content = ("A request needs written authorization before payment. " * 40).strip()
    builder = ChunkBuilder()
    builder.add(content, Locator(format="docx", paragraph=1))
    assert len(builder.chunks) > 1
    covered = set()
    for c in builder.chunks:
        assert c.content == content[c.locator.start : c.locator.end]
        assert len(c.content) <= 1200
        assert c.content.rstrip().endswith(".")
        assert c.locator.start == 0 or content[c.locator.start - 1].isspace()
        covered.update(range(c.locator.start, c.locator.end))
    assert covered == set(range(len(content)))


def test_bordered_single_column_paragraph_is_not_split_into_unrelated_table_rows():
    from reportlab.pdfgen import canvas

    output = BytesIO()
    pdf = canvas.Canvas(output)
    pdf.rect(40, 680, 500, 80)
    for y in (700, 720, 740):
        pdf.line(40, y, 540, y)
    for y, line in (
        (745, "All staff have the right to"),
        (725, "disconnect from work outside office hours."),
        (705, "This applies globally."),
        (685, "Keep conditions together."),
    ):
        pdf.drawString(50, y, line)
    pdf.save()
    chunks = extract(output.getvalue(), PDF).chunks
    assert all(c.kind == "text" for c in chunks)
    assert "right to\ndisconnect" in chunks[0].content
