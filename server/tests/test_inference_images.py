"""Fast decoding preserves dimensions, colour and EXIF coordinate semantics."""

import io

import pytest
from PIL import Image, ImageOps


@pytest.mark.parametrize(
    "mode,format", [("RGB", "JPEG"), ("L", "JPEG"), ("CMYK", "JPEG"), ("RGBA", "PNG")]
)
@pytest.mark.parametrize("orientation", [1, 3, 6, 8])
def test_decode_preserves_colour_and_orientation(mode, format, orientation):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from ivistek_inference.images import decode_image

    content = io.BytesIO()
    with Image.new("RGB", (80, 40), (180, 50, 90)) as image:
        image.paste((10, 180, 30), (0, 0, 40, 20))
        exif = Image.Exif()
        exif[274] = orientation
        with image.convert(mode) as converted:
            converted.save(content, format=format, exif=exif)
    raw = content.getvalue()
    result = decode_image(raw)
    with (
        Image.open(io.BytesIO(raw)) as image,
        ImageOps.exif_transpose(image) as oriented,
        oriented.convert("RGB") as rgb,
    ):
        expected = np.asarray(rgb)[:, :, ::-1]
        assert result.shape == expected.shape
        assert np.max(np.abs(result.astype(int) - expected.astype(int))) <= 2
        assert result.flags.c_contiguous


def test_invalid_and_animated_inputs_are_rejected():
    pytest.importorskip("cv2")
    from ivistek_inference.images import decode_image

    with pytest.raises(OSError):
        decode_image(b"not-an-image")
    content = io.BytesIO()
    with Image.new("RGB", (20, 20), "red") as first, Image.new("RGB", (20, 20), "blue") as second:
        first.save(content, format="GIF", save_all=True, append_images=[second])
    with pytest.raises(ValueError):
        decode_image(content.getvalue())
