"""Uploaded images are validated and re-encoded without metadata."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.adapters.storage import is_valid_key
from app.core.errors import BadRequest
from app.modules.facilities.service import process_image


def image_bytes(fmt: str, size: tuple[int, int] = (64, 48), exif: bool = False) -> bytes:
    img = Image.new("RGB", size, (20, 120, 60))
    out = io.BytesIO()
    kwargs = {}
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "SecretCam"  # Make
        ex[0x8825] = {2: (30.0, 16.0, 0.0)}  # GPS IFD
        kwargs["exif"] = ex.tobytes()
    img.save(out, fmt, **kwargs)
    return out.getvalue()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_accepts_common_formats_and_outputs_webp(fmt: str) -> None:
    result = process_image(image_bytes(fmt))
    with Image.open(io.BytesIO(result.data)) as img:
        assert img.format == "WEBP"
        assert (img.width, img.height) == (64, 48) == (result.width, result.height)


def test_strips_exif() -> None:
    raw = image_bytes("JPEG", exif=True)
    with Image.open(io.BytesIO(raw)) as original:
        assert original.getexif()  # sanity: the upload does carry EXIF
    result = process_image(raw)
    with Image.open(io.BytesIO(result.data)) as img:
        assert not img.getexif()
        assert b"SecretCam" not in result.data


def test_downscales_large_images() -> None:
    result = process_image(image_bytes("PNG", size=(4000, 1000)))
    assert (result.width, result.height) == (2000, 500)


@pytest.mark.parametrize(
    "raw",
    [
        b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
        b"%PDF-1.7 not an image",
        b"",
    ],
)
def test_rejects_non_images(raw: bytes) -> None:
    with pytest.raises(BadRequest):
        process_image(raw)


def test_rejects_other_formats() -> None:
    with pytest.raises(BadRequest):
        process_image(image_bytes("GIF"))


def test_rejects_huge_dimensions() -> None:
    # A tiny PNG whose header claims 10000 x 10000 pixels.
    raw = image_bytes("PNG", size=(10000, 10000))
    with pytest.raises(BadRequest) as exc:
        process_image(raw)
    assert exc.value.code == "image_too_large"


def test_storage_keys_are_strict() -> None:
    assert is_valid_key("facilities/abc123/def456.webp")
    for bad in ("../etc/passwd", "facilities/../x.webp", "/abs.webp", "a.svg", "A.webp", "a/b"):
        assert not is_valid_key(bad)
