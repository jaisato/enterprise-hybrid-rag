"""Offline Tesseract OCR, called only inside the bounded extraction process."""

from io import BytesIO
from pathlib import Path

from PIL import Image
from tesserocr import OEM, PSM, PyTessBaseAPI  # type: ignore[import-untyped]

from enterprise_hybrid_rag.assets import model_directory

MAX_OCR_IMAGES = 20
MAX_IMAGE_PIXELS = 12_000_000


class OCRError(Exception):
    """No parser details or source content in public errors."""


class OCRLimitError(OCRError):
    """A permanent document resource limit, not a transient engine failure."""


def recognize(image: Image.Image, directory: Path | None = None) -> tuple[str, float]:
    root = directory if directory is not None else model_directory()
    try:
        with PyTessBaseAPI(
            path=str(root / "tessdata"), lang="spa+eng", oem=OEM.LSTM_ONLY, psm=PSM.AUTO
        ) as api:
            api.SetImage(image)
            api.SetSourceResolution(200)
            return str(api.GetUTF8Text()), float(api.MeanTextConf())
    except (RuntimeError, OSError):
        raise OCRError("OCR engine unavailable or failed") from None


def image_from_bytes(data: bytes) -> Image.Image:
    image = Image.open(BytesIO(data))
    if image.width * image.height > MAX_IMAGE_PIXELS:
        image.close()
        raise OCRLimitError("OCR image exceeds pixel limit")
    # Detach from the source stream and normalize the modes accepted by Tesseract.
    with image:
        return image.convert("RGB")
