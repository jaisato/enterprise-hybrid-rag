"""Offline PDF/DOCX parsing. The worker runs this module in a resource-limited child."""

import json
import math
import re
import resource
import sys
import unicodedata
from contextlib import closing
from io import BytesIO
from typing import Any, Literal
from zipfile import BadZipFile, ZipFile

import pdfplumber
import pypdfium2 as pdfium  # type: ignore[import-untyped]
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.utils.exceptions import PdfminerException

from enterprise_hybrid_rag.ingestion_models import (
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    DOCX,
    MAX_CHUNKS,
    MAX_TEXT_CHARS,
    MAX_UPLOAD_BYTES,
    PDF,
    ErrorCode,
    ExtractedChunk,
    Extraction,
    Locator,
)
from enterprise_hybrid_rag.ocr import (
    MAX_IMAGE_PIXELS,
    MAX_OCR_IMAGES,
    RASTER_MEDIA_TYPES,
    OCRError,
    OCRLimitError,
    UnsupportedImageError,
    image_from_bytes,
    recognize,
)


class ExtractionError(Exception):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(code)


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFC", value)
    # PostgreSQL text rejects NUL; remove other invisible controls except layout whitespace.
    value = "".join(c for c in value if c in "\n\t" or not unicodedata.category(c).startswith("C"))
    return re.sub(r"[ \t]+", " ", value).strip()


class ChunkBuilder:
    def __init__(self) -> None:
        self.chunks: list[ExtractedChunk] = []
        self.characters = 0
        self.ocr_images = 0

    def reserve_ocr(self) -> None:
        self.ocr_images += 1
        if self.ocr_images > MAX_OCR_IMAGES:
            raise ExtractionError("document_limit")

    def add(self, content: str, locator: Locator, kind: Literal["text", "table"] = "text") -> None:
        content = normalize(content)
        self.characters += len(content)
        if self.characters > MAX_TEXT_CHARS:
            raise ExtractionError("document_limit")
        start = 0
        while start < len(content):
            if len(self.chunks) >= MAX_CHUNKS:
                raise ExtractionError("document_limit")
            end = min(start + CHUNK_SIZE, len(content))
            if end < len(content):
                # Prefer complete sentences near the size limit; never truncate a
                # word merely because a fixed character window ended there.
                window = content[start + CHUNK_SIZE // 2 : end]
                boundaries = list(re.finditer(r"[.!?](?:\s+|$)", window))
                if boundaries:
                    end = start + CHUNK_SIZE // 2 + boundaries[-1].end()
                else:
                    spaces = list(re.finditer(r"\s+", window))
                    if spaces:
                        end = start + CHUNK_SIZE // 2 + spaces[-1].end()
            self.chunks.append(
                ExtractedChunk(
                    ordinal=len(self.chunks),
                    kind=kind,
                    content=content[start:end],
                    locator=locator.model_copy(update={"start": start, "end": end}),
                )
            )
            if end == len(content):
                break
            start = end - CHUNK_OVERLAP
            # Align the overlapping start without expanding the supported chunk size.
            boundary = re.search(r"\s+", content[start : min(start + 50, end)])
            if boundary:
                start += boundary.end()

    def table(self, rows: list[list[str]], locator: Locator) -> None:
        if not rows:
            return
        # JSON arrays preserve empty cells, column order, embedded delimiters and row boundaries.
        # Every table row retains its header so chunks remain meaningful when retrieved separately.
        header = [normalize(cell) for cell in rows[0]]
        for index, row in enumerate(rows, 1):
            cells = [normalize(cell) for cell in row]
            if any(cells):
                content = json.dumps({"header": header, "cells": cells}, ensure_ascii=False)
                self.add(content, locator.model_copy(update={"row": index}), "table")


def check_docx_archive(data: bytes) -> None:
    try:
        with ZipFile(BytesIO(data)) as archive:
            files = archive.infolist()
            names = [item.filename for item in files]
            if (
                len(files) > 2000
                or len(set(names)) != len(names)
                or sum(item.file_size for item in files) > 50 * 1024 * 1024
            ):
                raise ExtractionError("document_limit")
            if not {"[Content_Types].xml", "word/document.xml"}.issubset(names):
                raise ExtractionError("invalid_document")
            for item in files:
                if (
                    item.flag_bits & 1
                    or item.filename.startswith("/")
                    or ".." in item.filename.split("/")
                    or item.filename.endswith("vbaProject.bin")
                ):
                    raise ExtractionError("invalid_document")
                if item.file_size > max(item.compress_size, 1) * 200:
                    raise ExtractionError("document_limit")
                if item.filename.endswith((".xml", ".rels")):
                    xml = archive.read(item).upper()
                    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                        raise ExtractionError("invalid_document")
    except BadZipFile:
        raise ExtractionError("invalid_document") from None


def extract_docx(data: bytes, builder: ChunkBuilder) -> None:
    check_docx_archive(data)
    document = Document(BytesIO(data))
    paragraph_number = table_number = 0
    section: str | None = None
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            paragraph_number += 1
            if block.style is not None and block.style.name.startswith(("Heading", "Title")):
                section = normalize(block.text)[:500] or None
            builder.add(
                block.text, Locator(format="docx", paragraph=paragraph_number, section=section)
            )
            for index, relationship in enumerate(block._p.xpath(".//a:blip/@r:embed"), 1):
                part = document.part.related_parts[relationship]
                if part.content_type in RASTER_MEDIA_TYPES:
                    builder.reserve_ocr()
                    try:
                        decoded = image_from_bytes(part.blob)
                    except UnsupportedImageError:
                        # Decorative/vector/corrupt illustrations must not discard native text.
                        # Resource limits and failures of the OCR engine still propagate.
                        continue
                    with decoded as image:
                        content, confidence = recognize(image)
                    builder.add(
                        content,
                        Locator(
                            format="docx",
                            paragraph=paragraph_number,
                            section=section,
                            image=index,
                            method="ocr",
                            confidence=confidence,
                        ),
                    )
        elif isinstance(block, Table):
            table_number += 1
            # Nested tables are refused explicitly instead of silently losing their content.
            if any(cell.tables for row in block.rows for cell in row.cells):
                raise ExtractionError("invalid_document")
            builder.table(
                [[cell.text for cell in row.cells] for row in block.rows],
                Locator(format="docx", table=table_number, section=section),
            )


def extract_pdf(data: bytes, builder: ChunkBuilder) -> None:
    with pdfplumber.open(BytesIO(data)) as document:
        if document.doc.encryption:
            raise ExtractionError("encrypted_document")
        if len(document.pages) > 200:
            raise ExtractionError("document_limit")
        for page_number, page in enumerate(document.pages, 1):
            # Retain native text when present. Image pages with only a tiny text header use OCR
            # once for the whole page, avoiding duplicate native/OCR content.
            # Preserve PDF content-stream reading order. Sorting every glyph by its
            # page coordinates interleaves independent columns in corporate reports.
            native = page.extract_text(use_text_flow=True) or ""
            if page.images and len(normalize(native)) < 40:
                builder.reserve_ocr()
                with pdfium.PdfDocument(data) as rendered:
                    with closing(rendered[page_number - 1]) as pdf_page:
                        width, height = pdf_page.get_size()
                        scale = min(200 / 72, math.sqrt(MAX_IMAGE_PIXELS / (width * height)))
                        if scale < 1:
                            raise ExtractionError("document_limit")
                        with closing(pdf_page.render(scale=scale)) as bitmap:
                            with bitmap.to_pil() as image:
                                content, confidence = recognize(image)
                builder.add(
                    content,
                    Locator(
                        format="pdf",
                        page=page_number,
                        method="ocr",
                        confidence=confidence,
                        bbox=(0, 0, float(page.width), float(page.height)),
                    ),
                )
                page.close()
                continue
            # A bordered paragraph is often detected as a one-column table with
            # one row per wrapped line. Keep it as prose so conditions and their
            # subjects are not split into unrelated JSON cells.
            tables = [
                table
                for table in page.find_tables()
                if any(
                    sum(bool(cell and cell.strip()) for cell in row) >= 2 for row in table.extract()
                )
            ]
            boxes = [table.bbox for table in tables]

            def outside_tables(
                obj: dict[str, Any], boxes: list[tuple[float, float, float, float]] = boxes
            ) -> bool:
                x = (obj["x0"] + obj["x1"]) / 2
                y = (obj["top"] + obj["bottom"]) / 2
                return not any(
                    x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in boxes
                )

            body = page.filter(outside_tables) if boxes else page
            builder.add(
                body.extract_text(use_text_flow=True) or "",
                Locator(format="pdf", page=page_number),
            )
            for number, table in enumerate(tables, 1):
                rows = [[cell or "" for cell in row] for row in table.extract()]
                builder.table(
                    rows, Locator(format="pdf", page=page_number, table=number, bbox=table.bbox)
                )
            page.close()


def extract(data: bytes, media_type: str) -> Extraction:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ExtractionError("document_limit")
    builder = ChunkBuilder()
    try:
        if media_type == PDF and data.startswith(b"%PDF-"):
            extract_pdf(data, builder)
        elif media_type == DOCX and data.startswith(b"PK\x03\x04"):
            extract_docx(data, builder)
        else:
            raise ExtractionError("invalid_document")
    except ExtractionError:
        raise
    except OCRLimitError:
        raise ExtractionError("document_limit") from None
    except OCRError:
        raise ExtractionError("parser_failed") from None
    except PDFPasswordIncorrect:
        raise ExtractionError("encrypted_document") from None
    except PdfminerException as error:
        code: ErrorCode = (
            "encrypted_document"
            if isinstance(error.__context__, PDFPasswordIncorrect)
            else "invalid_document"
        )
        raise ExtractionError(code) from None
    except Exception:
        # Parser errors can contain document text, URLs, passwords or filesystem paths.
        raise ExtractionError("invalid_document") from None
    if not builder.chunks:
        raise ExtractionError("no_extractable_text")
    return Extraction(chunks=builder.chunks)


def main() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
    try:
        result = extract(sys.stdin.buffer.read(MAX_UPLOAD_BYTES + 1), sys.argv[1])
        print(result.model_dump_json())
    except ExtractionError as error:
        print(json.dumps({"error": error.code}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
