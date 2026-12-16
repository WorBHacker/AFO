"""(73.2) An HTML page printed into a PDF by Qt - run by the hub in a process of its own: `python -m app.pdf page.html
page.pdf`. No window is made. It runs on the system's own platform (the hub takes QT_QPA_PLATFORM away): without a
screen Qt has no fonts, and the PDF's text could not be read back. Exit 0 - the PDF is written; else a line why."""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m app.pdf page.html page.pdf", file=sys.stderr)
        return 2
    source, target = Path(argv[0]), Path(argv[1])
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QGuiApplication, QPageLayout, QPageSize, QPdfWriter, QTextDocument

    app = QGuiApplication(sys.argv[:1])  # noqa: F841 - Qt's fonts and printing need it
    document = QTextDocument()
    document.setHtml(source.read_text(encoding="utf-8"))
    writer = QPdfWriter(str(target))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(20, 18, 20, 18), QPageLayout.Unit.Millimeter)
    writer.setTitle(document.metaInformation(QTextDocument.MetaInformation.DocumentTitle) or "AFO")
    writer.setCreator("AFO")
    document.print_(writer)
    del writer  # the file is closed here
    return 0 if target.is_file() and target.stat().st_size > 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
