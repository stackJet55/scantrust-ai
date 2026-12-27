"""Decode QR images in memory and label each payload."""

import io
import math
import re
from dataclasses import dataclass

import zxingcpp
from PIL import Image, ImageChops, ImageOps

from app.contracts.inputs import CandidateType
from app.policy.loader import Limits

_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}

# Searching takes longer the more shapes look like the corner of a code, and thousands of them fit
# into a large image. Up to this size the worst case takes seconds, and photos lose no codes.
SCANNED_PIXELS = 4_000_000
# A picture full of tiny drawn corners has strong contrast almost everywhere. It is searched at half
# the size, which takes a quarter of the time. Photos and pages of small print stay below the share.
BUSY_PIXELS = 2_000_000
BUSY_SHARE = 0.4
BUSY_CONTRAST = 16  # corners fainter than this are not found

# A JPEG may paint the whole picture again and again, and each time takes only 80 bytes. Real ones
# do it about 10 times. The other limit is far above what the largest picture needs.
JPEG_SCANS = 50
JPEG_MARKERS = 1_000
# Leaves out what only looks like a marker inside the picture data, and markers without a size.
_JPEG_MARKER = re.compile(rb"\xff([^\x00\x01\xd0-\xd8\xff])")
_SCAN, _END, _ARITHMETIC = b"\xda", b"\xd9", (b"\xc9", b"\xca")


class ImageRejected(ValueError):
    """The upload cannot be used. The message is safe to show."""

    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class PayloadLabel:
    type: CandidateType
    label: str
    reason: str


def sniff_type(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def decode_qr_image(data: bytes, declared_type: str | None, limits: Limits) -> list[str | None]:
    """Return payloads in reading order. None marks a code that was found but not readable."""
    if not data:
        raise ImageRejected("empty_file", "The file is empty.")
    if len(data) > limits.image_max_bytes:
        raise ImageRejected("file_too_large", "The image is larger than 10 MiB.", 413)
    actual_type = sniff_type(data)
    if actual_type is None:
        raise ImageRejected("unsupported_type", "Upload a PNG, JPEG or WebP image.", 415)
    declared = (declared_type or "").split(";")[0].strip().lower()
    if declared not in ("", "application/octet-stream", actual_type):
        raise ImageRejected(
            "type_mismatch", "The file's content does not match its declared type.", 415
        )
    payloads = _detect(_load_grayscale(data, _FORMATS[actual_type], limits))
    if not any(payloads):
        raise ImageRejected(
            "no_qr_found",
            "No readable QR code was found. Upload a clearer image or paste the address instead.",
        )
    return payloads


def _check_jpeg(data: bytes) -> None:
    """Refuse files made to keep the decoder busy: a small one could take more than an hour."""
    scans = position = 0
    for _ in range(JPEG_MARKERS):
        marker = _JPEG_MARKER.search(data, position)
        if marker is None or marker[1] == _END:
            return
        scans += marker[1] == _SCAN
        # Arithmetic coding is slow as well, and browsers do not show such pictures.
        if scans > JPEG_SCANS or marker[1] in _ARITHMETIC:
            break
        size = data[marker.end() : marker.end() + 2]
        position = marker.end() + int.from_bytes(size)
    raise ValueError("unusual JPEG")


def _load_grayscale(data: bytes, image_format: str, limits: Limits) -> Image.Image:
    try:
        if image_format == "JPEG":
            _check_jpeg(data)
        with Image.open(io.BytesIO(data), formats=[image_format]) as image:
            # Header only so far. Check the size before any pixels are decoded.
            width, height = image.size
            if (
                width * height > limits.image_max_pixels
                or max(width, height) > limits.image_max_side
            ):
                raise ImageRejected("dimensions_too_large", "The image has too many pixels.")
            size = _reduced(image.size, SCANNED_PIXELS)
            image.draft("L", size)  # JPEG can be decoded at a smaller size straight away
            gray = image.convert("L")
            if image.has_transparency_data:
                on_white = Image.new("L", image.size, "white")
                on_white.paste(gray, mask=image.convert("RGBA").getchannel("A"))
                gray = on_white
            gray = gray if gray.size == size else gray.resize(size, reducing_gap=2)
            return gray.resize(_reduced(size, BUSY_PIXELS)) if _is_busy(gray) else gray
    except ImageRejected:
        raise
    except Exception:
        # Pillow raises many types on corrupt data. Never surface its text.
        raise ImageRejected(
            "corrupt_image", "The image is damaged and could not be read."
        ) from None


def _reduced(size: tuple[int, int], pixels: int) -> tuple[int, int]:
    width, height = size
    scale = min(1, math.sqrt(pixels / (width * height)))
    return max(1, round(width * scale)), max(1, round(height * scale))


def _is_busy(gray: Image.Image) -> bool:
    """Whether neighboring pixels differ strongly in a large part of the picture."""
    steps = ImageChops.difference(gray, ImageChops.offset(gray, 1, 0)).histogram()
    return sum(steps[BUSY_CONTRAST:]) > BUSY_SHARE * sum(steps)


def _detect(gray: Image.Image) -> list[str | None]:
    # Without a white border, parts of a code at the edge are sometimes reported as another code.
    padded = ImageOps.expand(gray, border=32, fill="white")
    codes = zxingcpp.read_barcodes(
        padded, formats=zxingcpp.BarcodeFormat.QRCodeModel2, return_errors=True
    )
    return _in_reading_order(codes)


def _in_reading_order(codes: list[zxingcpp.Barcode]) -> list[str | None]:
    """Row by row. Codes side by side have the same middle, even when their sizes differ."""
    found = []
    for code in codes:
        place = code.position
        corners = (place.top_left, place.top_right, place.bottom_left, place.bottom_right)
        across, down = [c.x for c in corners], [c.y for c in corners]
        text = _to_text(code.bytes) if code.valid else None
        found.append(((min(down) + max(down)) / 2, max(down) - min(down), min(across), text))
    rows: list[tuple[float, list[tuple[int, str | None]]]] = []
    for middle, height, left, text in sorted(found, key=lambda item: item[0]):
        if not rows or middle - rows[-1][0] > height / 2:
            rows.append((middle, []))
        rows[-1][1].append((left, text))
    return [text for _, row in rows for _, text in sorted(row, key=lambda item: item[0])]


def _to_text(payload: bytes) -> str | None:
    try:
        return payload.decode("utf-8") or None
    except UnicodeDecodeError:
        return None


def label_payload(text: str) -> PayloadLabel:
    """Describe a non-web payload by kind only. Its content is never echoed."""
    scheme_match = re.match(r"([a-zA-Z][a-zA-Z0-9+.-]*):", text)
    scheme = scheme_match[1].lower() if scheme_match else ""
    kind, label = CandidateType.TEXT, f"Plain text ({len(text)} characters)"
    if scheme in {
        "upi",
        "bitcoin",
        "ethereum",
        "litecoin",
        "lightning",
        "paypal",
        "sepa",
    } or text.startswith(("000201", "BCD\n", "BCD\r\n")):
        kind, label = CandidateType.PAYMENT, "Payment request"
    elif scheme in {"tel", "mailto", "sms", "smsto", "mecard", "matmsg"} or text.upper().startswith(
        ("BEGIN:VCARD", "BEGIN:VEVENT", "BEGIN:VCALENDAR")
    ):
        kind, label = CandidateType.CONTACT, "Contact, message or calendar details"
    elif scheme == "wifi":
        kind, label = CandidateType.WIFI, "Wi-Fi network details"
    elif scheme in {"javascript", "data", "file", "ftp", "intent", "geo", "market", "otpauth"} or (
        scheme and text[len(scheme) + 1 :].startswith("//")
    ):
        kind, label = CandidateType.OTHER_LINK, f"{scheme[:20]}: link"
    return PayloadLabel(
        kind, label, "Not analyzable. Only http and https addresses can be checked."
    )
