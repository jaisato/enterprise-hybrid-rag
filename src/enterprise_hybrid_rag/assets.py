"""Explicit, checksum-verified model provisioning; runtime never downloads models."""

import argparse
import hashlib
import os
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Artifact:
    name: str
    url: str
    sha256: str
    size: int


OCR_ARTIFACTS = (
    Artifact(
        "tessdata/eng.traineddata",
        "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/eng.traineddata",
        "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
        4113088,
    ),
    Artifact(
        "tessdata/spa.traineddata",
        "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/spa.traineddata",
        "6f2e04d02774a18f01bed44b1111f2cd7f3ba7ac9dc4373cd3f898a40ea6b464",
        2294433,
    ),
    Artifact(
        "tessdata/LICENSE",
        "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/LICENSE",
        "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
        11358,
    ),
)

E5_BASE = (
    "https://huggingface.co/Xenova/multilingual-e5-small/resolve/"
    "761b726dd34fb83930e26aab4e9ac3899aa1fa78/"
)
EMBEDDING_ARTIFACTS = (
    Artifact(
        "e5/model.onnx",
        E5_BASE + "onnx/model_quantized.onnx",
        "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
        118308185,
    ),
    Artifact(
        "e5/tokenizer.json",
        E5_BASE + "tokenizer.json",
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        17082730,
    ),
    Artifact(
        "e5/ORIGINAL_MODEL_CARD.md",
        "https://huggingface.co/intfloat/multilingual-e5-small/resolve/"
        "614241f622f53c4eeff9890bdc4f31cfecc418b3/README.md",
        "0038de97aee16258cecbad7ffda4b4febd6953e747a00e0ddbc8e6ed241e9c1c",
        497538,
    ),
    Artifact(
        "e5/ONNX_MODEL_CARD.md",
        E5_BASE + "README.md",
        "561a19594636657fe033f8b4427a7743b5f6f3a12f16cecc5f286feca0453245",
        1077,
    ),
    Artifact(
        "e5/LICENSE",
        "https://raw.githubusercontent.com/microsoft/unilm/"
        "31c5b904ca1bf2afb4c234a6675c683a4e5fc7cd/LICENSE",
        "904dc4d8749877f1dba1cda48200d2462dccbeb7c134d5e4ef6fa75e0198c8fe",
        1104,
    ),
)


RERANK_BASE = (
    "https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/resolve/"
    "1427fd652930e4ba29e8149678df786c240d8825/"
)
RERANK_ARTIFACTS = (
    Artifact(
        "reranker/model.onnx",
        RERANK_BASE + "onnx/model_quint8_avx2.onnx",
        "6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b",
        118620016,
    ),
    Artifact(
        "reranker/tokenizer.json",
        RERANK_BASE + "tokenizer.json",
        "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
        17082660,
    ),
    Artifact(
        "reranker/README.md",
        RERANK_BASE + "README.md",
        "474736a65d6393a060119a8dc304563af67af4d8d86ccfee4a05dd0df107fc11",
        2278,
    ),
    Artifact(
        "reranker/config.json",
        RERANK_BASE + "config.json",
        "cc2cfe51aa3fd759d21d21acf5dfd6994aa67a3c9210636d22e143699d336c77",
        891,
    ),
    # The Apache-2.0 text is shared with tessdata; the model card carries attribution.
    Artifact(
        "reranker/LICENSE", OCR_ARTIFACTS[2].url, OCR_ARTIFACTS[2].sha256, OCR_ARTIFACTS[2].size
    ),
)


def model_directory() -> Path:
    return Path(os.environ.get("RAG_MODEL_DIR", str(Path.home() / ".cache/enterprise-hybrid-rag")))


def verify(path: Path, artifact: Artifact) -> bool:
    if not path.is_file() or path.stat().st_size != artifact.size:
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == artifact.sha256


def provision(directory: Path, artifacts: tuple[Artifact, ...] = OCR_ARTIFACTS) -> None:
    for artifact in artifacts:
        target = directory / artifact.name
        if verify(target, artifact):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=".download-")
        try:
            with os.fdopen(descriptor, "wb") as output:
                with urllib.request.urlopen(artifact.url, timeout=60) as response:
                    received = 0
                    while block := response.read(1024 * 1024):
                        received += len(block)
                        if received > artifact.size:
                            raise ValueError("Model artifact exceeded its declared size")
                        output.write(block)
            if not verify(Path(temporary), artifact):
                raise ValueError("Model artifact checksum mismatch")
            os.chmod(temporary, 0o644)
            os.replace(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Provision pinned OCR, embedding and reranking models"
    )
    parser.add_argument("--directory", type=Path, default=model_directory())
    parser.add_argument("--ocr-only", action="store_true", help="Skip the semantic model for tests")
    args = parser.parse_args()
    try:
        provision(
            args.directory,
            OCR_ARTIFACTS + (() if args.ocr_only else EMBEDDING_ARTIFACTS + RERANK_ARTIFACTS),
        )
    except (OSError, ValueError):
        parser.exit(
            1, "Model provisioning failed; check network, disk space and artifact checksums\n"
        )
    print("Verified local model artifacts")
