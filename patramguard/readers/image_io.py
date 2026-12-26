"""Safe image loading, EXIF orientation, RGB conversion, and metadata stripping."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

from PIL import Image, ImageOps

MAX_FILE_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_DECODED_PIXELS = 64_000_000    # 64 MP safety ceiling (allows 600 DPI A4 scans like 4961x7016)
ALLOWED_FORMATS = {"PNG", "JPEG", "JPG", "WEBP", "TIFF", "BMP"}


class ImageValidationError(ValueError):
    """Raised on unsupported, oversized, or corrupted image inputs."""


def sanitize_pil_image(img: Image.Image, max_side: int | None = None) -> Image.Image:
    """Apply EXIF orientation, convert to plain RGB, and strip ALL metadata."""
    w, h = img.size
    if w <= 0 or h <= 0 or (w * h) > MAX_DECODED_PIXELS:
        raise ImageValidationError(f"Decoded image dimensions out of bounds: {w}x{h}")
    if getattr(img, "n_frames", 1) != 1:
        raise ImageValidationError("Only a single still image is supported")
    if max_side is not None and max_side < 1:
        raise ImageValidationError("max_side must be positive")
    oriented = ImageOps.exif_transpose(img)
    rgb = oriented.convert("RGB")
    if max_side is not None and max(rgb.size) > max_side:
        scale = max_side / float(max(rgb.size))
        new_size = (max(1, int(round(rgb.width * scale))), max(1, int(round(rgb.height * scale))))
        rgb = rgb.resize(new_size, Image.Resampling.BICUBIC)
    # Create fresh pixel-only copy with empty .info dict (strips EXIF, PNG chunks, ICC, etc.)
    clean = Image.frombytes("RGB", rgb.size, rgb.tobytes())
    return clean


def load_sanitized_image(
    source: Path | str | bytes | Image.Image,
    *,
    max_side: int | None = None,
) -> Image.Image:
    """Validate and decode an image into an oriented, metadata-free RGB PIL Image."""
    if isinstance(source, Image.Image):
        return sanitize_pil_image(source, max_side=max_side)
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists() or not path.is_file():
            raise ImageValidationError(f"Image file not found: {path}")
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ImageValidationError(f"Image exceeds max size ({MAX_FILE_BYTES} bytes)")
        raw = path.read_bytes()
    elif isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
        if len(raw) > MAX_FILE_BYTES:
            raise ImageValidationError(f"Image exceeds max size ({MAX_FILE_BYTES} bytes)")
    else:
        raise ImageValidationError(f"Unsupported image input type: {type(source).__name__}")

    try:
        with Image.open(io.BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            if fmt and fmt not in ALLOWED_FORMATS:
                raise ImageValidationError(f"Unsupported image format: {fmt}")
            return sanitize_pil_image(img, max_side=max_side)
    except ImageValidationError:
        raise
    except Exception as exc:
        raise ImageValidationError(f"Invalid or corrupted image content: {exc}") from exc


def image_sha256(img: Image.Image) -> str:
    """Deterministic SHA-256 of canonical RGB pixel bytes + dimensions."""
    rgb = img.convert("RGB")
    h = hashlib.sha256()
    h.update(f"{rgb.width}x{rgb.height}:RGB:".encode("ascii"))
    h.update(rgb.tobytes())
    return h.hexdigest()
