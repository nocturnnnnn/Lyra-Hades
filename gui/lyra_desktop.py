"""Local actions. This panel has no model, history, keyring or upload path."""
import json
import os
from pathlib import Path
import subprocess

from PyQt6.QtCore import Qt, QProcess, QProcessEnvironment
from PyQt6.QtWidgets import (QGridLayout, QDialog, QLabel, QPushButton, QListWidget, QPlainTextEdit,
                             QVBoxLayout, QHBoxLayout)
from core import lyra_desktop as desktop
from gui.theme import C


def launch(app):
    program = desktop.launch_path(app)
    env = QProcessEnvironment()
    for key in ("HOME", "USER", "LANG", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR",
                "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "DBUS_SESSION_BUS_ADDRESS",
                "HYPRLAND_INSTANCE_SIGNATURE", "XDG_DATA_DIRS", "XDG_CONFIG_HOME"):
        if key in os.environ:
            env.insert(key, os.environ[key])
    env.insert("PATH", "/usr/bin:/bin")
    proc = QProcess()
    proc.setProgram(program)
    proc.setWorkingDirectory(str(Path.home()))
    proc.setProcessEnvironment(env)
    proc.setStandardInputFile(QProcess.nullDevice())
    proc.setStandardOutputFile(QProcess.nullDevice())
    proc.setStandardErrorFile(QProcess.nullDevice())
    ok, pid = proc.startDetached()
    if not ok or pid <= 0:
        raise desktop.Problem(f"Could not start {app.name}.")
    return pid


class WindowCheck:
    """Tag each reply for the GUI without holding a widget on a worker thread."""
    def __init__(self, box, app):
        self.stop, self.box, self.app = box.stop, box, app

    def post(self, message):
        self.box.post(self.app, message)


def _verified(box, message, window, pid):
    # A launcher may hand off to an existing instance. A class match alone
    # can report its presence but must never become the target of "move it".
    if isinstance(box, WindowCheck) and window.get("pid") == pid:
        from core.lyra_spaces import identify
        try:
            pinned = identify(window, box.app)
        except desktop.Problem:
            pass
        else:
            box.box.post(box.app, message, pinned)
            return
    box.post(message)


def verify_window(box, app, pid):
    """A started process may exit or hand off to an existing window."""
    if "HYPRLAND_INSTANCE_SIGNATURE" in os.environ:
        for delay in (.18, .32, .65, 1., 1.4, 2., 3., 3.):
            if box.stop.wait(delay):
                return
            try:
                result = subprocess.run(["/usr/bin/hyprctl", "-j", "activewindow"],
                                        timeout=.6, capture_output=True, check=True)
                window = json.loads(result.stdout)
                if (window.get("mapped") and str(window.get("class")).casefold() in app.classes):
                    same = window.get("pid") == pid
                    message = app.name + (" · launched window active." if same else " · matching window active.")
                    _verified(box, message, window, pid)
                    return
                # The user can switch focus while the application starts. For
                # background windows require both the launched PID and class.
                result = subprocess.run(["/usr/bin/hyprctl", "-j", "clients"],
                                        timeout=.6, capture_output=True, check=True)
                clients = json.loads(result.stdout)
                if isinstance(clients, list):
                    for client in clients:
                        if (client.get("mapped") and client.get("pid") == pid
                                and str(client.get("class")).casefold() in app.classes):
                            number = client.get("workspace", {}).get("id")
                            suffix = f" on workspace {number}" if type(number) is int and number > 0 else ""
                            _verified(box, app.name + " · launched window verified" + suffix + ".", client, pid)
                            return
            except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
                break
    box.post(app.name + " · process started. Window not verified.")


class Desktop(QDialog):
    def __init__(self, parent, browse=False):
        super().__init__(parent)
        self.app_choice = None
        self.setWindowTitle("Local apps & files")
        self.resize(630, 456)
        self.setStyleSheet(
            f"QDialog {{background:{C.BG}}} QLabel {{color:{C.TEXT}}}"
            f"QPushButton,QListWidget,QPlainTextEdit {{background:{C.BAR_BG};color:{C.TEXT};"
            f"border:1px solid {C.BORDER};padding:6px}}"
            f"QPushButton:hover,QPushButton:focus {{border-color:{C.PRI}}}"
            f"QListWidget::item:selected {{color:{C.PRI};background:{C.BG}}}"
            f"QPushButton:disabled {{color:{C.TEXT_DIM}}}")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("OPEN APP    /    Starts immediately, with no file or command arguments"))
        apps = QGridLayout()
        layout.addLayout(apps)
        for i, app in enumerate(desktop.REGISTERED):
            button = QPushButton(app.name)
            button.setAutoDefault(False)
            try:
                button.setToolTip(desktop.launch_path(app))
            except desktop.Problem as exc:
                button.setToolTip(str(exc))
                button.setEnabled(False)
            button.clicked.connect(lambda _, a=app: self.choose(a))
            apps.addWidget(button, i // 4, i % 4)
        nav = QHBoxLayout()
        layout.addLayout(nav)
        home = QPushButton("Browse home")
        self.back = QPushButton("Up")
        self.back.setEnabled(False)
        home.clicked.connect(lambda: self.show_folder(Path.home()))
        self.back.clicked.connect(lambda: self.show_folder(self.path.parent))
        self.open_button = QPushButton("Open locally")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self.open_current)
        for button in (home, self.back, self.open_button):
            button.setAutoDefault(False)
            nav.addWidget(button)
        self.info = QLabel("Read only · small UTF-8 text files up to 96 KiB. No uploads or execution.")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.info)
        self.files = QListWidget()
        self.files.itemActivated.connect(self.open_current)
        self.files.currentRowChanged.connect(lambda row: self.open_button.setEnabled(row >= 0))
        self.files.setAccessibleName("Local folders and documents")
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setAcceptDrops(False)
        self.view.hide()
        layout.addWidget(self.files)
        layout.addWidget(self.view)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        if browse:
            self.show_folder(Path.home())

    def choose(self, app):
        self.app_choice = app
        self.accept()

    def show_folder(self, path):
        try:
            rows, limited = desktop.entries(path)
        except (OSError, desktop.Problem):
            self.info.setText("Folder inaccessible or outside the permitted home scope.")
            return
        self.path, self.rows = path, rows
        self.view.clear()
        self.view.hide()
        self.files.show()
        self.files.clear()
        self.files.addItems([("Folder    " if kind == 0 else "Text       ") + name for kind, name in rows])
        self.info.setText(f"{path} · {len(rows)} eligible" + (" · first 512 entries checked" if limited else ""))
        self.back.setEnabled(path != Path.home())
        self.open_button.setEnabled(False)

    def open_current(self):
        index = self.files.currentRow()
        if index < 0 or not self.files.isVisible():
            return
        kind, name = self.rows[index]
        path = self.path / name
        if not kind:
            self.show_folder(path)
            return
        try:
            text = desktop.preview(path)
        except desktop.Problem as exc:
            self.info.setText(str(exc))
            return
        except OSError:
            self.info.setText("File unavailable or changed. Choose it again.")
            return
        self.info.setText(f"{path} · {len(text.splitlines())} lines · local only")
        self.path = path
        self.files.hide()
        self.view.setPlainText(text)
        self.view.show()
        self.open_button.setEnabled(False)
        self.back.setEnabled(True)
