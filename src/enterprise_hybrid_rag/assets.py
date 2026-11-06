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
    parser = argparse.ArgumentParser(description="Provision pinned local OCR model artifacts")
    parser.add_argument("--directory", type=Path, default=model_directory())
    args = parser.parse_args()
    try:
        provision(args.directory)
    except (OSError, ValueError):
        parser.exit(
            1, "Model provisioning failed; check network, disk space and artifact checksums\n"
        )
    print("Verified local model artifacts")
