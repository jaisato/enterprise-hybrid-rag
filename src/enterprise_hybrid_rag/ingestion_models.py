"""Bounded, versioned extraction results and public ingestion responses."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_CHUNKS = 2000
MAX_TEXT_CHARS = 1_000_000
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
PARSER_VERSION: Literal["pdfplumber-docx-ocr-v2"] = "pdfplumber-docx-ocr-v2"
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ErrorCode = Literal[
    "invalid_document",
    "encrypted_document",
    "no_extractable_text",
    "document_limit",
    "parser_timeout",
    "parser_failed",
    "lease_expired",
]


class Locator(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["pdf", "docx"]
    page: int | None = Field(default=None, ge=1)
    paragraph: int | None = Field(default=None, ge=1)
    section: str | None = Field(default=None, max_length=500)
    table: int | None = Field(default=None, ge=1)
    row: int | None = Field(default=None, ge=1)
    bbox: tuple[float, float, float, float] | None = None
    method: Literal["native", "ocr"] = "native"
    image: int | None = Field(default=None, ge=1)
    confidence: float | None = Field(default=None, ge=0, le=100)
    # Offsets refer to the normalized text of this source block, not the binary file.
    start: int = Field(default=0, ge=0)
    end: int = Field(default=0, ge=0)


class ExtractedChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ordinal: int = Field(ge=0, lt=MAX_CHUNKS)
    kind: Literal["text", "table"]
    content: str = Field(min_length=1, max_length=CHUNK_SIZE)
    locator: Locator


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parser_version: Literal["pdfplumber-docx-ocr-v2"] = PARSER_VERSION
    chunks: Annotated[list[ExtractedChunk], Field(min_length=1, max_length=MAX_CHUNKS)]


class ExtractionFailure(BaseModel):
    error: ErrorCode


class Version(BaseModel):
    id: UUID
    document_id: UUID
    version: int
    filename: str
    media_type: str
    sha256: str
    size_bytes: int
    status: Literal["pending", "processing", "ready", "failed"]
    attempts: int
    error_code: ErrorCode | None
    parser_version: str | None
    chunk_count: int
    created_at: datetime
    completed_at: datetime | None


class Chunk(ExtractedChunk):
    id: UUID
    version_id: UUID
    sha256: str
