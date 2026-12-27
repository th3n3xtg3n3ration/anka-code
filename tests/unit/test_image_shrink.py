# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A picture above the size limit is shrunk where Pillow is installed, on any system; metadata goes."""

import base64
import io

import pytest

import anka.agent.images as images
from anka.agent.images import MAX_IMAGE_BYTES, load_image


@pytest.fixture
def no_sips(monkeypatch):
    monkeypatch.setattr(images.shutil, "which", lambda _name: None)


def big_picture(folder, name="big.jpg", secret=b""):
    """A JPEG of 1200 by 1200 pixels whose file is padded past the size limit."""
    pil = pytest.importorskip("PIL.Image")
    path = folder / name
    picture = pil.new("RGB", (1200, 1200), (200, 30, 30))
    exif = pil.Exif()
    exif[0x010F] = (
        "CameraMaker" + secret.decode()
    )  # Make: a field that the shrunk file must not keep
    picture.save(path, format="JPEG", quality=95, exif=exif)
    path.write_bytes(path.read_bytes() + b"\0" * (MAX_IMAGE_BYTES + 1))
    return path


def test_a_large_picture_is_shrunk_and_its_metadata_is_left_out(tmp_path, no_sips):
    path = big_picture(tmp_path)
    assert path.stat().st_size > MAX_IMAGE_BYTES
    image = load_image(path)
    data = base64.b64decode(image["data"])
    assert image["media_type"] == "image/jpeg"
    assert len(data) <= MAX_IMAGE_BYTES
    assert b"CameraMaker" not in data


def test_a_large_picture_with_pixels_above_the_limit_is_not_decoded(tmp_path, no_sips, monkeypatch):
    path = big_picture(tmp_path)
    monkeypatch.setattr(images, "MAX_SHRINK_PIXELS", 1_000)
    with pytest.raises(RuntimeError, match="make it smaller first"):
        load_image(path)


def test_without_pillow_the_error_says_what_helps(tmp_path, no_sips, monkeypatch):
    path = tmp_path / "huge.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * (MAX_IMAGE_BYTES + 1))
    monkeypatch.setattr(images, "_shrunk_with_pillow", lambda _path: None)
    monkeypatch.setattr(images, "_has_pillow", lambda: False)
    with pytest.raises(RuntimeError, match="pip install pillow"):
        load_image(path)


def test_a_small_picture_is_sent_as_it_is(tmp_path):
    path = tmp_path / "small.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 100)
    assert base64.b64decode(load_image(path)["data"]) == path.read_bytes()


def test_a_rotated_picture_is_turned_before_its_metadata_is_left_out(tmp_path, no_sips):
    pil = pytest.importorskip("PIL.Image")
    path = tmp_path / "rotated.jpg"
    picture = pil.new("RGB", (1200, 800), (10, 200, 10))
    exif = pil.Exif()
    exif[0x0112] = 6  # The camera held the picture upright: turn it a quarter to the right.
    picture.save(path, format="JPEG", quality=95, exif=exif)
    path.write_bytes(path.read_bytes() + b"\0" * (MAX_IMAGE_BYTES + 1))
    data = base64.b64decode(load_image(path)["data"])
    with pil.open(io.BytesIO(data)) as shrunk:
        assert shrunk.height > shrunk.width
        assert shrunk.getexif().get(0x0112) in (None, 1)


def test_an_animation_keeps_its_first_frame_only(tmp_path):
    pil = pytest.importorskip("PIL.Image")
    red = pil.new("RGB", (40, 40), (255, 0, 0))
    blue = pil.new("RGB", (40, 40), (0, 0, 255))
    path = tmp_path / "moving.gif"
    red.save(path, save_all=True, append_images=[blue], duration=100, loop=0)
    data = images._shrunk_with_pillow(path)
    with pil.open(io.BytesIO(data)) as frame:
        assert frame.getpixel((5, 5))[0] > 200 and frame.getpixel((5, 5))[2] < 60


def test_a_picture_too_large_to_decode_or_out_of_memory_is_not_a_crash(tmp_path, monkeypatch):
    pytest.importorskip("PIL.Image")
    import PIL.Image

    path = tmp_path / "bomb.jpg"
    path.write_bytes(b"\xff\xd8\xff" + b"0" * 100)

    def bomb(*_args, **_kwargs):
        raise PIL.Image.DecompressionBombError("too many pixels")

    monkeypatch.setattr(PIL.Image, "open", bomb)
    assert images._shrunk_with_pillow(path) is None
    monkeypatch.setattr(PIL.Image, "open", lambda *_a, **_k: (_ for _ in ()).throw(MemoryError()))
    assert images._shrunk_with_pillow(path) is None
