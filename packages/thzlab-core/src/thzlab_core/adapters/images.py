"""Photos with Pillow (HEIC too): when they were taken, their hash, thumbnails and the
JPEG a model gets."""

from __future__ import annotations

import hashlib
import io
import json
import threading
from datetime import datetime
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from thzlab_core.adapters.atomic import write_atomic
from thzlab_core.application.errors import ImageError
from thzlab_core.domain.grouping import InboxItem, time_in_name

pillow_heif.register_heif_opener()

IMAGE_SUFFIXES = frozenset(
    {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff"}
)
MODEL_SIDE = 2048  # long side of what the model gets: handwriting stays legible
MODEL_QUALITY = 90
THUMBNAIL_QUALITY = 85

_EXIF_IFD = 0x8769
_DATETIME_ORIGINAL = 36867
_DATETIME = 306
_EXIF_TIME = "%Y:%m:%d %H:%M:%S"
# Degrees clockwise → Pillow's transpose (its rotations go counter-clockwise)
_CLOCKWISE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_SUFFIXES


class PillowImages:
    """Photos of a journal; what is derived from them is kept in its `.thzlab/`."""

    def __init__(self, cache: Path):
        self._thumbs = cache / "thumbs"
        self._hashes_file = cache / "hashes.json"
        self._hashes: dict[str, list] | None = None  # path → [size, mtime_ns, sha256]
        self._lock = threading.Lock()

    def describe(self, path: Path) -> InboxItem:
        return InboxItem(
            path=path,
            taken_at=self.taken_at(path),
            size=path.stat().st_size,
            sha256=self.sha256(path),
        )

    def taken_at(self, path: Path) -> datetime:
        """When the photo was taken (local time): by its EXIF, else by its name
        (messengers drop EXIF but name the photo by its time), else when its file
        changed."""
        try:
            with Image.open(path) as image:
                exif = image.getexif()
                written = exif.get_ifd(_EXIF_IFD).get(_DATETIME_ORIGINAL) or exif.get(
                    _DATETIME
                )
            if written:
                return datetime.strptime(str(written).strip(), _EXIF_TIME).astimezone()
        except (OSError, ValueError):
            pass  # no readable EXIF time: the name or the file's own time tells
        named = time_in_name(path.name)
        if named is not None:
            return named.astimezone()
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone()

    def sha256(self, path: Path) -> str:
        """The photo's hash, remembered while the same file of the same size and time
        is there. The size and time alone are not the file: a copy keeps the time of
        what it copies, and Windows gives files written in one tick of its clock one
        time, so another photo put where one was may match both; its number in the
        file system (`st_ino`, the file id on Windows) is its own."""
        stat = path.stat()
        key = str(path.resolve())
        stamp = f"{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}"
        with self._lock:
            hashes = self._load_hashes()
            known = hashes.get(key)
            if known and known[0] == stamp:
                return known[1]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with self._lock:
            hashes[key] = [stamp, digest]
            self._save_hashes(hashes)
        return digest

    def thumbnail(self, path: Path, size: int) -> Path:
        target = self._thumbs / f"{self.sha256(path)[:20]}-{size}.jpg"
        if not target.exists():
            write_atomic(target, self._jpeg(path, size, THUMBNAIL_QUALITY))
        return target

    def for_model(self, path: Path, rotation: int = 0) -> bytes:
        return self._jpeg(path, MODEL_SIDE, MODEL_QUALITY, rotation)

    def _jpeg(self, path: Path, side: int, quality: int, rotation: int = 0) -> bytes:
        """The photo turned as it was held and then by `rotation` degrees clockwise,
        shrunk to `side` on its long side, as JPEG."""
        image = self._open(path, side)
        image.thumbnail((side, side))
        if rotation % 360:
            image = image.transpose(_CLOCKWISE[rotation % 360])
        out = io.BytesIO()
        image.save(out, "JPEG", quality=quality)
        return out.getvalue()

    def _open(self, path: Path, side: int) -> Image.Image:
        """The photo turned as it was held (EXIF orientation), in RGB. A JPEG is decoded
        at a fraction of its size where that still leaves twice `side` (`draft`, as
        Pillow's own `thumbnail` does): a phone's photo decoded whole takes tens of
        megabytes, and a thumbnail needs a small part of it."""
        try:
            with Image.open(path) as image:
                image.draft("RGB", (2 * side, 2 * side))
                return ImageOps.exif_transpose(image).convert("RGB")
        except (OSError, Image.DecompressionBombError) as error:
            raise ImageError(f"cannot open {path.name}: {error}") from error

    def _load_hashes(self) -> dict[str, list]:
        if self._hashes is None:
            try:
                self._hashes = json.loads(self._hashes_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._hashes = {}  # a cache: lost or spoiled, it is made again
        return self._hashes

    def _save_hashes(self, hashes: dict[str, list]) -> None:
        write_atomic(self._hashes_file, json.dumps(hashes).encode())
