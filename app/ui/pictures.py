"""A picture going with a message, made the size a model's service takes (the «Чаты» audit of 2026-12-14, Ч23).

A phone's photograph is 3-15 MB and 4000 dots wide. A cloud service refuses a picture over a few megabytes - the
hub's limits are in hub/attachments.py - and no model looks at more than some 2500 dots of a side. The window makes
such a picture smaller before it goes (the hub has nothing to draw with):

- a photograph (JPEG) wider than SIDE is scaled down to it and written as JPEG again, turned upright as its camera
  recorded; the camera's records - the place it was taken at among them - are not written;
- any picture heavier than BYTES, or with a side over LONGEST, is scaled down until it fits: as PNG while that
  fits (a screenshot's letters stay sharp), else as JPEG on white.

A picture in a format no model's server takes but Windows' programs write - BMP, TIFF - goes as PNG (Ч43 of the same
audit: it was refused «не текст и не картинка»). Any other within all that goes as it is, byte for byte; so does one
Qt cannot read - the hub says what is wrong with
it. Called off the window's thread: a large photograph takes a part of a second.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter

BYTES = 3_000_000  # what a picture is made to fit: under the least a cloud service takes of one (3.75 MB)
SIDE = 2576  # dots of a photograph's longer side: what the sharpest-eyed models look at
LONGEST = 8000  # no service takes a longer side
SIDES = (2576, 2000, 1568, 1280, 1024, 768)  # tried in turn while the picture is still too heavy
QUALITY = 88  # of the JPEG written
WHOLE = 60_000_000  # dots Qt reads whole (it refuses to hold more than 256 MB); a larger picture is read scaled
KINDS = ((b"\xff\xd8\xff", "jpeg"), (b"\x89PNG\r\n\x1a\n", "png"), (b"GIF87a", "gif"), (b"GIF89a", "gif"))


def kind_of(data: bytes) -> str | None:
    """Which picture the hub would take `data` for, by its first bytes; None - not one of them."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return next((kind for magic, kind in KINDS if data.startswith(magic)), None)


def is_other(data: bytes) -> bool:
    """A picture Qt reads and no service takes as it is: it is written anew (`fitted`). By its first bytes - «BM» and
    the file's own size after it, so that a text beginning with these letters is not one."""
    bitmap = data[:2] == b"BM" and int.from_bytes(data[2:6], "little") == len(data)
    return bitmap or data[:4] in (b"II*\x00", b"MM\x00*")


def fitted(data: bytes, name: str) -> tuple[bytes, str]:
    """`data` as it goes to the hub, and the name it goes under: its own while the picture stays in its format,
    with the extension of the format it was written in otherwise."""
    kind, other = kind_of(data), is_other(data)
    if kind is None and not other:
        return data, name
    source = QBuffer()
    source.setData(QByteArray(data))
    source.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(source)
    reader.setAutoTransform(True)  # upright, as the camera's record says: the record is not written again
    size = reader.size()
    longest = max(size.width(), size.height())
    photograph, heavy = kind == "jpeg", len(data) > BYTES
    if (not other and longest <= 0) or (not heavy and not other and longest <= (SIDE if photograph else LONGEST)):
        return data, name
    if size.width() * size.height() > WHOLE:
        reader.setScaledSize(size.scaled(2 * SIDE, 2 * SIDE, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return data, name
    longest = max(image.width(), image.height())
    top = SIDE if photograph or heavy else LONGEST
    written, whole = b"", False
    for side in (top, *(s for s in SIDES if s < top)):
        if longest > side:
            scaled = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)  # fmt: skip
        elif whole:  # at its own size it was written already
            continue
        else:
            scaled, whole = image, True
        if not photograph:
            written = _written(scaled, "PNG")
            if 0 < len(written) <= BYTES:
                return written, _named(name, ".png")
        written = _written(_on_white(scaled), "JPEG", QUALITY)
        if 0 < len(written) <= BYTES:
            return written, _named(name, ".jpg")
    return (written, _named(name, ".jpg")) if written else (data, name)


def _written(image: QImage, kind: str, quality: int = -1) -> bytes:
    out = QBuffer()
    out.open(QIODevice.OpenModeFlag.WriteOnly)
    return bytes(out.data()) if image.save(out, kind, quality) else b""


def _on_white(image: QImage) -> QImage:
    """`image` with white where it is clear: JPEG keeps no transparency, and Qt would write black there."""
    if not image.hasAlphaChannel():
        return image
    canvas = QImage(image.size(), QImage.Format.Format_RGB32)
    canvas.fill(Qt.GlobalColor.white)
    painter = QPainter(canvas)
    painter.drawImage(0, 0, image)
    painter.end()
    return canvas


def _named(name: str, extension: str) -> str:
    root, old = os.path.splitext(name)
    same = {".jpg": (".jpg", ".jpeg", ".jfif"), ".png": (".png",)}[extension]
    return name if old.lower() in same else (root or name) + extension
