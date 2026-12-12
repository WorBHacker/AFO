"""The agent's own test window for computer control (stage 9.6, D41): a small Qt form - a name, a password, a choice,
a note, "Сохранить" and "Отправить", a long history (most of it scrolled out of sight) and a message field Enter
sends, as in a chat - that writes what happened into a file, so a test sees what the agent did.

Usage: python fake_app_window.py <log file> [title] [keys]

On a Mac the window takes neither the front nor the keys - and, brought in front by the agent, gives its fields no focus
until it is clicked. With `keys` it is a program's usual window: it comes in front and takes them.
"""

import ctypes
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

log = Path(sys.argv[1])
QUIET = sys.platform == "darwin" and "keys" not in sys.argv[3:]
if QUIET:  # a Mac: not made a program of the Dock that takes the front - Qt would do it on start
    os.environ["QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM"] = "1"
app = QApplication([])


def accessory() -> None:
    """A Mac: the window is shown and seen, as a utility's, while the person's own program keeps the front and their
    keys (NSApplicationActivationPolicyAccessory)."""
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    get = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
    put = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(("objc_msgSend", objc))
    shared = get(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
    put(shared, objc.sel_registerName(b"setActivationPolicy:"), 1)


if QUIET:
    accessory()
window = QWidget()
window.setWindowTitle(sys.argv[2] if len(sys.argv) > 2 else "Тестовое окно агента")
layout = QVBoxLayout(window)
layout.addWidget(QLabel("Имя"))
name = QLineEdit()
name.setAccessibleName("Имя")
layout.addWidget(name)
layout.addWidget(QLabel("Пароль"))
password = QLineEdit()
password.setAccessibleName("Пароль")
password.setEchoMode(QLineEdit.EchoMode.Password)
password.setText("секрет-123")
layout.addWidget(password)
agree = QCheckBox("Запомнить")
layout.addWidget(agree)
note = QPlainTextEdit()
note.setAccessibleName("Заметка")
layout.addWidget(note)
status = QLabel("Ничего не сохранено")
status.setAccessibleName("Состояние")
layout.addWidget(status)


def write(what: str) -> None:
    with log.open("a", encoding="utf-8") as f:
        f.write(what + "\n")


def save() -> None:
    status.setText(f"Сохранено: {name.text()}")
    write(f"save name={name.text()} remember={agree.isChecked()} note={note.toPlainText()!r}")


save_button = QPushButton("Сохранить")
save_button.clicked.connect(save)
layout.addWidget(save_button)
send_button = QPushButton("Отправить")
send_button.clicked.connect(lambda: write(f"send name={name.text()}"))
layout.addWidget(send_button)
history = QScrollArea()
history.setAccessibleName("История")
lines = QWidget()
lines_layout = QVBoxLayout(lines)
for n in range(1, 301):
    lines_layout.addWidget(QLabel(f"строка {n}"))
history.setWidget(lines)
history.setFixedHeight(90)
layout.addWidget(history)
chats = QListWidget()  # a chat list, as a messenger's: names to find (2026-10-28)
chats.setAccessibleName("Чаты")
chats.addItems(["Behruz Bro", "Бехруз Каримов", "Asadullo Aka"])
chats.setFixedHeight(70)
layout.addWidget(chats)
message = QLineEdit()
message.setAccessibleName("Сообщение")


def sent() -> None:
    write(f"message={message.text()}")
    message.clear()


message.returnPressed.connect(sent)
layout.addWidget(message)
window.resize(360, 560)
if sys.platform == "darwin":  # a Mac keeps a window on a screen: in a corner of it, not given the keys - of the
    # second screen, where there is one: the person works on the main one (the user, 2026-12-11)
    others = [screen for screen in app.screens() if screen != app.primaryScreen()]
    corner = (others or [app.primaryScreen()])[0].availableGeometry()
    window.move(corner.right() - 400, corner.bottom() - 640)
    window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, QUIET)
    window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)  # above the person's windows: what a click there hits
else:
    window.move(-4000, -4000)  # out of the person's sight: it used to pop up over their work while the tests ran
window.show()
write("ready")
sys.exit(app.exec())
