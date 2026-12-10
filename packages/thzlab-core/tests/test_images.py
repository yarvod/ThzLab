import io
import os
import shutil
from datetime import datetime, timedelta

import pytest
from PIL import Image

from thzlab_core.adapters.images import MODEL_SIDE, PillowImages
from thzlab_core.application.errors import ImageError

TAKEN = datetime(2026, 12, 8, 14, 31, 5).astimezone()


def test_taken_at_from_exif_else_the_file(tmp_path, photo):
    images = PillowImages(tmp_path / "cache")
    assert images.describe(photo("a.jpg", TAKEN)).taken_at == TAKEN
    plain = photo("b.png")
    assert images.describe(plain).taken_at.date() == datetime.now().date()


def test_without_exif_the_name_tells_when_it_was_taken(tmp_path, photo):
    """Messengers drop a photo's EXIF and name it by its time."""
    images = PillowImages(tmp_path / "cache")
    sent = photo("photo_2026-12-08_14-30-12.jpg")
    assert (
        images.describe(sent).taken_at == datetime(2026, 12, 8, 14, 30, 12).astimezone()
    )
    named = photo("IMG_20250101_000000.jpg", TAKEN)
    assert images.describe(named).taken_at == TAKEN  # EXIF first


def test_hashes_are_remembered_until_the_file_changes(tmp_path, photo):
    path = photo("a.jpg", TAKEN)
    images = PillowImages(tmp_path / "cache")
    first = images.sha256(path)
    assert PillowImages(tmp_path / "cache").sha256(path) == first
    stamp = path.stat().st_mtime_ns
    photo("a.jpg", TAKEN, color=(0, 0, 0))
    # The time a later change gets: Windows keeps one time for two writes in a clock tick
    os.utime(path, ns=(stamp, stamp + 1_000_000_000))
    assert images.sha256(path) != first


def test_another_photo_put_where_one_was_is_hashed_anew(tmp_path, photo):
    """A copy keeps the time of what it copies, and Windows gives photos written in one
    clock tick one time: a photo of the same size and time put where another was moved
    from is another photo all the same."""
    path = photo("a.jpg", TAKEN)
    other = photo("b.jpg", TAKEN + timedelta(minutes=1))
    assert path.stat().st_size == other.stat().st_size
    stamp = path.stat().st_mtime_ns
    os.utime(other, ns=(stamp, stamp))
    images = PillowImages(tmp_path / "cache")
    first = images.sha256(path)
    path.rename(tmp_path / "moved.jpg")

    shutil.copy2(other, path)

    assert path.stat().st_mtime_ns == stamp
    assert images.sha256(path) == images.sha256(other) != first


def test_thumbnails_and_model_pictures_are_turned_and_shrunk(tmp_path, photo):
    images = PillowImages(tmp_path / "cache")
    path = photo("a.jpg", size=(3000, 1000), orientation=6)  # held turned by 90°
    with Image.open(images.thumbnail(path, 256)) as thumb:
        assert thumb.size == (85, 256)
    with Image.open(io.BytesIO(images.for_model(path))) as picture:
        assert picture.size == (683, MODEL_SIDE)
        assert picture.format == "JPEG"


def test_the_model_gets_a_page_as_a_person_turned_it(tmp_path, photo):
    images = PillowImages(tmp_path / "cache")
    path = photo("a.jpg", size=(300, 100), orientation=6)  # held turned by 90°
    for rotation, size in ((0, (100, 300)), (90, (300, 100)), (180, (100, 300))):
        with Image.open(io.BytesIO(images.for_model(path, rotation))) as picture:
            assert picture.size == size


def test_heic_photos(tmp_path):
    path = tmp_path / "IMG_1.HEIC"
    Image.new("RGB", (50, 40), (10, 200, 10)).save(path, "HEIF")
    images = PillowImages(tmp_path / "cache")
    with Image.open(io.BytesIO(images.for_model(path))) as picture:
        assert picture.size == (50, 40)


def test_an_unreadable_photo_is_named(tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"not a photo")
    with pytest.raises(ImageError, match="broken.jpg"):
        PillowImages(tmp_path / "cache").for_model(path)
