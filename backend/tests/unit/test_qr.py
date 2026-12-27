import io
import itertools
import time

import cv2
import numpy as np
import pytest
from PIL import Image

from app.contracts.inputs import CandidateType
from app.tools.qr import ImageRejected, _load_grayscale, decode_qr_image, label_payload
from tests.helpers import grown, image_bytes, qr_pixels, qr_png

URL = "https://example.com/a"


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP"])
def test_supported_formats(policy, kind):
    data = image_bytes(qr_pixels(URL), kind)
    assert decode_qr_image(data, f"image/{kind.lower()}", policy.limits) == [URL]


def test_multiple_codes_in_reading_order(policy):
    top, bottom = qr_pixels("one", "two"), qr_pixels("three", "four")
    data = image_bytes(np.vstack([top, bottom]))
    assert decode_qr_image(data, None, policy.limits) == ["one", "two", "three", "four"]


PAYLOADS = [
    URL,
    "https://www.example.org/apply?token=" + "ab12" * 30,
    "upi://pay?pa=someone@bank",
    "WIFI:S:net;T:WPA;P:secret;;",
    "BEGIN:VCARD\nFN:A\nTEL:1\nEND:VCARD",
    "https://пример.example/",
    "hello",
]


def test_no_code_is_overlooked_next_to_another(policy):
    """FRD scenario I. The code that is missed could be the dangerous one."""
    for pair in itertools.permutations(PAYLOADS, 2):
        data = image_bytes(qr_pixels(*pair, size=200))
        assert decode_qr_image(data, None, policy.limits) == list(pair)


@pytest.mark.parametrize("change", ["rotated", "tilted", "blurred", "light on dark", "see-through"])
def test_pictures_that_are_not_perfect(policy, change):
    page = cv2.copyMakeBorder(qr_pixels(URL), 100, 100, 100, 100, cv2.BORDER_CONSTANT, value=255)
    side = len(page)
    if change == "rotated":
        turn = cv2.getRotationMatrix2D((side / 2, side / 2), 33, 1)
        page = cv2.warpAffine(page, turn, (side, side), borderValue=255)
    elif change == "tilted":
        corners = np.float32([[0, 0], [side, 0], [side, side], [0, side]])
        moved = corners + np.float32([[60, 40], [-20, 0], [0, -50], [30, 0]])
        page = cv2.warpPerspective(
            page, cv2.getPerspectiveTransform(corners, moved), (side, side), borderValue=255
        )
    elif change == "blurred":
        page = cv2.GaussianBlur(page, (0, 0), 2)
    elif change == "light on dark":
        page = 255 - page
    else:  # black modules on nothing, as in a logo file
        page = np.dstack([np.zeros((side, side, 3), np.uint8), 255 - page])
    assert decode_qr_image(image_bytes(page), None, policy.limits) == [URL]


def test_a_code_at_the_edge_is_not_reported_twice(policy):
    pair = [
        "https://www.example.org/apply?token=" + "ab12" * 30 + "&campaign=autumn",
        "https://www.example.org/scholarship?utm_source=poster&utm_medium=print&id=20261227",
    ]
    image = image_bytes(qr_pixels(*pair, size=260))
    assert decode_qr_image(image, None, policy.limits) == pair


def test_a_damaged_code_is_reported_next_to_a_readable_one(policy):
    pixels = qr_pixels(URL, "https://www.example.org/")
    pixels[110:300, 430:600] = 255
    assert decode_qr_image(image_bytes(pixels), None, policy.limits) == [URL, None]


def test_a_small_code_in_the_largest_image(policy):
    page = np.full((6320, 6320), 255, np.uint8)
    page[3000:3400, 4000:4400] = qr_pixels(URL, size=400)
    assert page.size < policy.limits.image_max_pixels
    for kind in ("PNG", "JPEG"):
        assert decode_qr_image(image_bytes(page, kind), None, policy.limits) == [URL]


@pytest.mark.parametrize(("scale", "side", "gap"), [(6, 1080, 2), (1, 2700, 2), (1, 2000, 1)])
def test_drawn_corners_cannot_stall_the_decoder(policy, scale, side, gap):
    """Hundreds of shapes that look like the corner of a code once took gigabytes and minutes."""
    corner = np.full((9, 9), 255, np.uint8)
    corner[1:8, 1:8], corner[2:7, 2:7], corner[3:6, 3:6] = 0, 255, 0
    corner = corner[2 - gap :, 2 - gap :]
    corner = corner.repeat(scale, 0).repeat(scale, 1)
    repeat = side // len(corner)
    begun = time.monotonic()
    with pytest.raises(ImageRejected, match="No readable QR code"):
        decode_qr_image(image_bytes(np.tile(corner, (repeat, repeat))), None, policy.limits)
    assert time.monotonic() - begun < 5


def test_only_pictures_full_of_contrast_are_searched_at_a_smaller_size(policy):
    """Small codes in photos and small print must not be lost to that protection."""
    corner = np.full((8, 8), 255, np.uint8)
    corner[1:, 1:], corner[2:7, 2:7], corner[3:6, 3:6] = 0, 255, 0
    corners = np.tile(corner, (250, 250))
    noise = np.random.default_rng(1).normal(128, 12, (2000, 2000)).clip(0, 255).astype(np.uint8)
    code = cv2.resize(qr_pixels(URL), (125, 125), interpolation=cv2.INTER_AREA)
    codes = np.tile(code, (16, 16))
    for page, side in ((corners, 1414), (noise, 2000), (codes, 2000)):
        assert _load_grayscale(image_bytes(page), "PNG", policy.limits).size == (side, side)


def test_a_jpeg_cannot_be_painted_again_and_again(policy):
    """Without a limit, a file of 200 KB kept the decoder busy for more than a minute."""
    data = io.BytesIO()
    Image.fromarray(qr_pixels(URL)).save(data, "JPEG", progressive=True)
    picture = data.getvalue()
    scans = picture.count(b"\xff\xda")
    assert 1 < scans < 20
    last = picture[picture.rindex(b"\xff\xda") : -2]

    def painted(times):
        return picture[:-2] + last * (times - scans) + picture[-2:]

    assert decode_qr_image(painted(50), None, policy.limits) == [URL]
    for refused in (painted(51), painted(1_000), picture.replace(b"\xff\xc2", b"\xff\xca")):
        with pytest.raises(ImageRejected) as error:
            decode_qr_image(refused, None, policy.limits)
        assert error.value.code == "corrupt_image"


def test_what_a_phone_adds_to_a_jpeg_is_not_counted(policy):
    """A small preview in the header, and a second picture or a film after the end."""
    picture = image_bytes(qr_pixels(URL), "JPEG")
    note = b"\0\2" + b"\xff\xda\0\2" * 100
    header = b"\xff\xe1" + (len(note) + 2).to_bytes(2) + note
    data = picture[:2] + header + picture[2:] + note
    assert decode_qr_image(data, None, policy.limits) == [URL]


def test_cropped_quiet_zone(policy):
    code = cv2.QRCodeEncoder.create().encode(URL)
    tight = cv2.resize(code, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
    tight = tight[8:-8, 8:-8] if tight[0].min() == 255 else tight
    assert decode_qr_image(image_bytes(tight), None, policy.limits) == [URL]


def rejected(data, declared, limits):
    with pytest.raises(ImageRejected) as caught:
        decode_qr_image(data, declared, limits)
    return caught.value.code, caught.value.status


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP"])
def test_size_limit_is_inclusive(policy, kind):
    image, declared = image_bytes(qr_pixels(URL), kind), f"image/{kind.lower()}"
    exact = grown(image, 10_485_760)
    assert len(exact) == policy.limits.image_max_bytes == 10_485_760
    assert decode_qr_image(exact, declared, policy.limits) == [URL]
    larger = grown(image, 10_485_761) if kind != "WEBP" else exact + b"\0"
    assert rejected(larger, declared, policy.limits) == ("file_too_large", 413)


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
