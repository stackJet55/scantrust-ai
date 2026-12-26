"""Decode QR images in memory and label each payload."""

import io
import re
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from app.contracts.inputs import CandidateType
from app.policy.loader import Limits

_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}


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
    pixels = _load_grayscale(data, _FORMATS[actual_type], limits)
    payloads = _detect(pixels)
    if not any(payloads):
        raise ImageRejected(
            "no_qr_found",
            "No readable QR code was found. Upload a clearer image or paste the address instead.",
        )
    return payloads


def _load_grayscale(data: bytes, image_format: str, limits: Limits) -> np.ndarray:
    try:
        with Image.open(io.BytesIO(data), formats=[image_format]) as image:
            # Header only so far. Check the size before any pixels are decoded.
            width, height = image.size
            if (
                width * height > limits.image_max_pixels
                or max(width, height) > limits.image_max_side
            ):
                raise ImageRejected("dimensions_too_large", "The image has too many pixels.")
            if image.has_transparency_data:
                rgba = image.convert("RGBA")
                white = Image.new("RGBA", rgba.size, "white")
                return np.asarray(Image.alpha_composite(white, rgba).convert("L"))
            return np.asarray(image.convert("L"))
    except ImageRejected:
        raise
    except Exception:
        # Pillow raises many types on corrupt data. Never surface its text.
        raise ImageRejected(
            "corrupt_image", "The image is damaged and could not be read."
        ) from None


def _detect(pixels: np.ndarray) -> list[str | None]:
    # A white border restores the quiet zone on tightly cropped codes.
    padded = cv2.copyMakeBorder(pixels, 32, 32, 32, 32, cv2.BORDER_CONSTANT, value=255)
    longest = max(padded.shape)
    scales = [1.0]
    if longest < 1200:
        scales.append(2.0)
    if longest > 1600:
        scales.append(1200 / longest)

    best: list[str | None] = []
    for scale in scales:
        interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        view = (
            padded
            if scale == 1
            else cv2.resize(padded, None, fx=scale, fy=scale, interpolation=interpolation)
        )
        found = _detect_once(view)
        if sum(p is not None for p in found) > sum(p is not None for p in best):
            best = found
        if best and None not in best:
            break
    return best


def _detect_once(view: np.ndarray) -> list[str | None]:
    detector = cv2.QRCodeDetector()
    try:
        ok, payloads, points, _ = detector.detectAndDecodeBytesMulti(view)
        if not ok or points is None:
            single, corners, _ = detector.detectAndDecodeBytes(view)
            payloads, points = ([single], corners) if single else ([], [])
    except cv2.error:
        return []
    found = [
        (quad.reshape(-1, 2).min(axis=0), _to_text(payload))
        for payload, quad in zip(payloads, points, strict=True)
    ]
    row_height = max(view.shape[0] / 10, 1)
    found.sort(key=lambda item: (int(item[0][1] // row_height), float(item[0][0])))
    return [text for _, text in found]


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
