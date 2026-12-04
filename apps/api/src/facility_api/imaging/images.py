"""Image handling: sanitising user photos and rendering PDF pages.

User photos are decoded and re-encoded before use. That proves the bytes really are an image
(not a script with a .jpg name), strips EXIF metadata such as GPS location, applies the camera
orientation and caps the size, which also caps vision token cost."""

import io
import logging

from PIL import Image, ImageOps, UnidentifiedImageError

log = logging.getLogger(__name__)
MAX_SIDE = 1568  # larger images are downscaled by the vision model anyway
Image.MAX_IMAGE_PIXELS = 50_000_000  # decompression-bomb guard


class InvalidImage(Exception):
    pass


def sanitize_photo(data: bytes) -> bytes:
    """Returns a clean JPEG with no metadata, at most MAX_SIDE pixels on its longest side."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in {"JPEG", "PNG", "WEBP"}:
                raise InvalidImage(f"unsupported format {img.format}")
            clean = ImageOps.exif_transpose(img).convert("RGB")
            clean.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            clean.save(out, format="JPEG", quality=88)  # no exif= argument: metadata is dropped
            return out.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise InvalidImage(str(e)) from e


def render_pdf_pages(data: bytes, dpi: int, max_pages: int) -> list[tuple[int, bytes]]:
    """Renders PDF pages to PNG (1-based page numbers). pypdfium2 is Apache/BSD licensed,
    unlike PyMuPDF (AGPL), which matters for a commercial multi-tenant service."""
    import pypdfium2 as pdfium

    out: list[tuple[int, bytes]] = []
    pdf = pdfium.PdfDocument(data)
    try:
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            try:
                bitmap = page.render(scale=dpi / 72)
                buf = io.BytesIO()
                bitmap.to_pil().save(buf, format="PNG", optimize=True)
                out.append((i + 1, buf.getvalue()))
            finally:
                page.close()
    finally:
        pdf.close()
    return out


def pdf_page_texts(data: bytes, max_pages: int) -> list[tuple[int, str]]:
    """Plain text per page, used by the local-mode parser (Azure uses Document Intelligence)."""
    import pypdfium2 as pdfium

    out: list[tuple[int, str]] = []
    pdf = pdfium.PdfDocument(data)
    try:
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            try:
                textpage = page.get_textpage()
                out.append((i + 1, textpage.get_text_range()))
                textpage.close()
            finally:
                page.close()
    finally:
        pdf.close()
    return out
