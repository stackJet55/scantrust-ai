import cv2
import numpy as np
import pytest

from app.contracts.inputs import CandidateType
from app.tools.qr import ImageRejected, decode_qr_image, label_payload
from tests.helpers import image_bytes, qr_pixels, qr_png

URL = "https://example.com/a"


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP"])
def test_supported_formats(policy, kind):
    data = image_bytes(qr_pixels(URL), kind)
    assert decode_qr_image(data, f"image/{kind.lower()}", policy.limits) == [URL]


def test_multiple_codes_in_reading_order(policy):
    top, bottom = qr_pixels("one", "two"), qr_pixels("three", "four")
    data = image_bytes(np.vstack([top, bottom]))
    assert decode_qr_image(data, None, policy.limits) == ["one", "two", "three", "four"]


def test_cropped_quiet_zone(policy):
    code = cv2.QRCodeEncoder.create().encode(URL)
    tight = cv2.resize(code, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
    tight = tight[8:-8, 8:-8] if tight[0].min() == 255 else tight
    assert decode_qr_image(image_bytes(tight), None, policy.limits) == [URL]


def rejected(data, declared, limits):
    with pytest.raises(ImageRejected) as caught:
        decode_qr_image(data, declared, limits)
    return caught.value.code, caught.value.status


def test_size_limit_is_inclusive(policy):
    data = qr_png(URL)
    exact = data + b"\0" * (policy.limits.image_max_bytes - len(data))
    assert decode_qr_image(exact, "image/png", policy.limits) == [URL]
    assert rejected(exact + b"\0", "image/png", policy.limits) == ("file_too_large", 413)


def test_rejected_content(policy):
    png = qr_png(URL)
    limits = policy.limits
    assert rejected(b"", "image/png", limits) == ("empty_file", 422)
    assert rejected(b"GIF89a....", "image/gif", limits) == ("unsupported_type", 415)
    assert rejected(png, "image/jpeg", limits) == ("type_mismatch", 415)
    assert rejected(png[: len(png) // 2], "image/png", limits) == ("corrupt_image", 422)
    blank = image_bytes(np.full((200, 200), 255, np.uint8))
    assert rejected(blank, "image/png", limits) == ("no_qr_found", 422)


def test_dimensions_are_bounded_before_decoding(policy):
    small = policy.limits.model_copy(update={"image_max_pixels": 1000})
    assert rejected(qr_png(URL), None, small) == ("dimensions_too_large", 422)


@pytest.mark.parametrize(
    ("payload", "kind"),
    [
        ("upi://pay?pa=a@b", CandidateType.PAYMENT),
        ("bitcoin:1abc", CandidateType.PAYMENT),
        ("00020101021126", CandidateType.PAYMENT),
        ("tel:+123", CandidateType.CONTACT),
        ("mailto:a@b.example", CandidateType.CONTACT),
        ("BEGIN:VCARD\nFN:A", CandidateType.CONTACT),
        ("WIFI:S:home;P:secret;;", CandidateType.WIFI),
        ("javascript:alert(1)", CandidateType.OTHER_LINK),
        ("file:///etc/passwd", CandidateType.OTHER_LINK),
        ("hello", CandidateType.TEXT),
    ],
)
def test_other_payloads_are_labelled_without_their_content(payload, kind):
    label = label_payload(payload)
    assert label.type == kind
    assert "Not analyzable" in label.reason
    for secret in ("secret", "a@b", "+123", "passwd", "hello"):
        assert secret not in label.label
