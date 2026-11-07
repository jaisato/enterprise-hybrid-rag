"""Offline Tesseract OCR, called only inside the bounded extraction process."""

from io import BytesIO
from pathlib import Path

from PIL import Image
from tesserocr import OEM, PSM, PyTessBaseAPI  # type: ignore[import-untyped]

from enterprise_hybrid_rag.assets import model_directory

MAX_OCR_IMAGES = 20
MAX_IMAGE_PIXELS = 12_000_000
RASTER_FORMATS = ("PNG", "JPEG", "TIFF", "BMP", "GIF", "WEBP")
RASTER_MEDIA_TYPES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/tiff",
        "image/bmp",
        "image/gif",
        "image/webp",
    }
)


class OCRError(Exception):
    """No parser details or source content in public errors."""


class OCRLimitError(OCRError):
    """A permanent document resource limit, not a transient engine failure."""


class UnsupportedImageError(OCRError):
    """An illustration cannot be decoded locally; native DOCX content remains useful."""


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
    try:
        # Explicit decoders avoid vector plugins that require external rendering programs.
        with Image.open(BytesIO(data), formats=RASTER_FORMATS) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise OCRLimitError("OCR image exceeds pixel limit")
            # Detach from the source stream and normalize the modes accepted by Tesseract.
            return image.convert("RGB")
    except Image.DecompressionBombError:
        raise OCRLimitError("OCR image exceeds pixel limit") from None
    except (OSError, ValueError):
        raise UnsupportedImageError("Image cannot be decoded for OCR") from None
