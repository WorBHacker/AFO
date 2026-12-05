"""AFO's icon: the user's logo (2026-11-04, a chat bubble with </+>; `logo.png`, the white around the bubble made
transparent) - the installer, its shortcuts, the window's taskbar button, the tray and the window's corner. Each size
is made from it by halving (one step from 512 to 16 would lose the strokes). Needs the Qt application."""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap

LOGO = Path(__file__).with_name("logo.png")  # 512x512, transparent around the bubble
SIDES = (16, 24, 32, 48, 64, 128, 256)  # what Windows asks an .ico for: lists, the taskbar, the desktop, large views
MENU_BAR_SIDES = (18, 36)  # a Mac's menu bar icon, and on Retina


def picture(side: int) -> QImage:
    """The icon at `side` pixels."""
    image = QImage(str(LOGO)).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    smooth, keep = Qt.TransformationMode.SmoothTransformation, Qt.AspectRatioMode.KeepAspectRatio
    while image.width() > side * 2:
        image = image.scaled(image.width() // 2, image.height() // 2, keep, smooth)
    return image.scaled(side, side, keep, smooth)


def png(side: int) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    picture(side).save(buffer, "PNG")
    buffer.close()
    return bytes(data.data())


def ico(sides: tuple[int, ...] = SIDES) -> bytes:
    """An .ico of PNG frames, one per size (Windows reads PNG frames at every size since Vista)."""
    frames = [png(side) for side in sides]
    entries, offset = b"", 6 + 16 * len(frames)
    for side, frame in zip(sides, frames, strict=True):
        entries += struct.pack("<BBBBHHII", side % 256, side % 256, 0, 0, 1, 32, len(frame), offset)
        offset += len(frame)
    return struct.pack("<HHH", 0, 1, len(frames)) + entries + b"".join(frames)


# a Mac's .icns (the macOS plan, M4.1): each entry's kind and side in pixels - 16 to 512 and Retina's twice as many
# (the logo is 512: no 1024), PNG in each, as macOS reads them since 10.7
ICNS = (("icp4", 16), ("icp5", 32), ("ic11", 32), ("ic12", 64), ("ic07", 128), ("ic13", 256), ("ic08", 256),
        ("ic14", 512), ("ic09", 512))  # fmt: skip


def icns(entries: tuple[tuple[str, int], ...] = ICNS) -> bytes:
    """AFO.app's icon: Finder, the Dock, Launchpad, the Mac's switcher - big-endian, each entry its kind and length."""
    frames = {side: png(side) for side in {side for _kind, side in entries}}
    body = b"".join(kind.encode("ascii") + struct.pack(">I", 8 + len(frames[side])) + frames[side]
                    for kind, side in entries)  # fmt: skip
    return b"icns" + struct.pack(">I", 8 + len(body)) + body


def icon() -> QIcon:
    """The window's and the tray's icon: the taskbar button, Alt+Tab, the notification area."""
    made = QIcon()
    for side in SIDES:
        made.addPixmap(QPixmap.fromImage(picture(side)))
    return made


def strokes(side: int) -> QImage:
    """The logo's lines alone, in black (the macOS plan, M1.6): the white inside the bubble and the transparency
    around it go, each pixel as opaque as it is far from white."""
    image = picture(side).convertToFormat(QImage.Format.Format_ARGB32)
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            ink = 255 - min(color.red(), color.green(), color.blue())
            image.setPixelColor(x, y, QColor(0, 0, 0, min(255, color.alpha() * ink // 230)))
    return image


def menu_bar_icon() -> QIcon:
    """A Mac's menu bar icon: the logo's lines as a template image - the menu bar colours it as its own icons, black
    on a light bar, white on a dark one. 18 points high, as the system's are, and twice that for Retina."""
    made = QIcon()
    for side in MENU_BAR_SIDES:
        made.addPixmap(QPixmap.fromImage(strokes(side)))
    made.setIsMask(True)
    return made
