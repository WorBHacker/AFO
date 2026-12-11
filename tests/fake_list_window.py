"""The agent's own window with a list that drops down (a Qt combo box), for expand and collapse through its own
pattern: it writes into a file when the list opens and closes, so a test sees what the agent did.

Usage: python fake_list_window.py <log file> <title>
"""

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QComboBox, QVBoxLayout, QWidget

log = Path(sys.argv[1])
app = QApplication([])


def write(what: str) -> None:
    with log.open("a", encoding="utf-8") as f:
        f.write(what + "\n")


class City(QComboBox):
    def showPopup(self) -> None:
        super().showPopup()
        write("open")

    def hidePopup(self) -> None:
        super().hidePopup()
        write("closed")


window = QWidget()
window.setWindowTitle(sys.argv[2])
layout = QVBoxLayout(window)
city = City()
city.setAccessibleName("Город")
city.addItems(["Ташкент", "Самарканд", "Бухара"])
layout.addWidget(city)
window.resize(240, 80)
window.move(-4000, -4000)  # out of the person's sight, as the agent's other test window
window.show()
write("ready")
sys.exit(app.exec())
