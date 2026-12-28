"""One-use, reviewed Hades reasoning and Python edit requests."""
import json
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                             QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout)

from core import hades_project as project, hades_routes as routes
from core.personas import HADES, persona
from gui.lyra_workers import bridge
from gui.style import mono_font, hud_font
from gui.theme import C


def label(text):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(True)
    return item


def button(text, action):
    item = QPushButton(text)
    item.setAutoDefault(False)
    item.clicked.connect(action)
    return item


def row(layout, *items):
    line = QHBoxLayout()
    for item in items:
        line.addWidget(item)
    layout.addLayout(line)


def review(parent, action, scope, contents, check=""):
    dialog = QDialog(parent)
    dialog.setWindowTitle(action)
    dialog.resize(700, 505)
    box = QVBoxLayout(dialog)
    box.addWidget(label(scope))
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setFont(mono_font(10))
    text.setPlainText(contents)
    box.addWidget(text)
    allow = button(action, dialog.accept)
    if check:
        confirm = QCheckBox(check)
        allow.setEnabled(False)
        confirm.toggled.connect(allow.setEnabled)
        box.addWidget(confirm)
    cancel = button("Cancel", dialog.reject)
    row(box, cancel, allow)
    cancel.setFocus()
    try:
        return dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        dialog.deleteLater()


class CodeDesk(QDialog):
    def __init__(self, home, draft=""):
        super().__init__(home)
        self.setWindowTitle("Hades · Code & reasoning")
        self.resize(735, 580)
        self.setStyleSheet(f"""
            QDialog {{ background:{C.BG}; }}
            QLabel, QCheckBox {{ color:{C.TEXT}; }}
            QPlainTextEdit, QLineEdit, QPushButton, QComboBox, QAbstractItemView {{
                color:{C.TEXT}; background:{C.BAR_BG}; padding:6px;
                border:1px solid {C.BORDER}; border-radius:4px; }}
            QPushButton:focus, QPushButton:hover, QLineEdit:focus, QPlainTextEdit:focus {{
                border-color:{C.PRI}; }}
            QPushButton:disabled {{ color:{C.TEXT_DIM}; }}
            QPushButton#send {{ background:{C.PRI}; color:{C.BG}; }}""")
        self.root = self.source = self.proposed = self.undo_text = self.job = None
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(9)
        title = label("HADES   /   CODE")
        title.setFont(hud_font(14))
        title.setStyleSheet(f"color:{C.PRI}")
        self.models = QComboBox()
        self.models.setAccessibleName("Hades coding provider")
        for route in routes.ROUTES:
            self.models.addItem(f"{route.label}   ·   {route.model}")
        self.settings = button("Key settings", self.keys)
        row(box, title, self.models, self.settings)
        box.addWidget(label("Separate from Gemini. Review before sending. "
                            "No history, voice, saved memory or automatic retries."))
        self.folder = button("Choose project", self.choose_root)
        self.open = button("Select Python file", self.choose_file)
        self.detach = button("Detach", lambda: self.attach(None))
        self.check = button("Check syntax", self.check_source)
        row(box, self.folder, self.open, self.detach, self.check)
        self.target = label("Question only · no file selected")
        box.addWidget(self.target)
        self.task = QPlainTextEdit()
        self.task.setAccessibleName("Hades task")
        self.task.setPlaceholderText("Ask a technical question or describe one change to a selected file…")
        self.task.setPlainText(draft)
        self.task.setMaximumHeight(106)
        box.addWidget(self.task, 1)
        self.status = label("Ready · keys stay in the desktop keyring")
        self.status.setAccessibleName("Task status")
        box.addWidget(self.status)
        self.result = QPlainTextEdit()
        self.result.setReadOnly(True)
        self.result.setFont(mono_font(10))
        self.result.setAccessibleName("Hades response, local source or proposed diff")
        self.result.setPlaceholderText("Selected source, plan, diff and local check results appear here.")
        box.addWidget(self.result, 3)
        self.close_btn = button("Close", self.reject)
        self.restore = button("Undo edit", lambda: self.write(True))
        self.apply = button("Review edit", lambda: self.write(False))
        self.send = button("Review request", self.ask)
        self.send.setObjectName("send")
        self.fallback = button("Review GLM Free", self.offer)
        row(box, self.close_btn, self.restore, self.apply, self.fallback, self.send)
        self.fallback.hide()
        self.models.currentIndexChanged.connect(self.changed)
        self.task.textChanged.connect(self.changed)
        self.finished.connect(self.cancel)
        self.refresh()

    @property
    def route(self):
        return routes.ROUTES[self.models.currentIndex()]

    def current(self):
        home = self.parentWidget()
        return (self.isVisible() and home.isVisible() and not home.isMinimized()
                and persona(home._assistant_name) is HADES and not home.call and not home.pending)

    def changed(self):
        self.proposed = None
        self.fallback.hide()
        self.refresh()

    def refresh(self):
        idle = self.job is None
        for widget in (self.models, self.settings, self.folder, self.task):
            widget.setEnabled(idle)
        self.open.setEnabled(idle and self.root is not None)
        self.detach.setEnabled(idle and self.source is not None)
        self.check.setEnabled(idle and self.source is not None)
        self.apply.setEnabled(idle and self.proposed is not None)
        self.restore.setEnabled(idle and self.undo_text is not None)
        self.send.setEnabled(idle and bool(self.task.toPlainText().strip()))
        self.close_btn.setText("Close" if idle else "Cancel and close")

    def cancel(self, *_):
        if self.job:
            self.job.cancel()
            self.job = None

    def keys(self):
        if self.job or not self.current():
            return
        route = self.route
        dlg = QDialog(self)
        dlg.setWindowTitle(route.label + " · Hades Code key")
        dlg.resize(490, 220)
        box = QVBoxLayout(dlg)
        box.addWidget(label("Use a Groq Free organization with billing disabled. Check the plan at console.groq.com."
                            if route is routes.GROQ else
                            "Use a separate key from openrouter.ai/keys. Only GLM 5.3 Free via Decart is eligible."))
        box.addWidget(label("Save replaces this provider’s local key. Forget removes it from this device only. "
                            "Neither operation contacts the provider."))
        entry = QLineEdit()
        entry.setEchoMode(QLineEdit.EchoMode.Password)
        entry.setMaxLength(512)
        entry.setPlaceholderText(route.label + " API key")
        box.addWidget(entry)
        save = button("Save / replace", dlg.accept)
        delete = button("Forget key", lambda: dlg.done(2))
        row(box, button("Cancel", dlg.reject), delete, save)
        save.setEnabled(False)
        entry.textChanged.connect(lambda value: save.setEnabled(bool(value.strip())))
        choice = dlg.exec()
        value = entry.text().strip() if choice == 1 else ""
        entry.clear()
        dlg.deleteLater()
        if choice not in (1, 2) or not self.current():
            return
        op = "save" if choice == 1 else "delete"
        if op == "delete" and not review(self, "Forget key", route.label, "Remove this local key?"):
            return

        def work(box):
            try:
                if box.stop.is_set():
                    return
                present = routes.keyring(route, op, value)
                if present != (op == "save"):
                    raise routes.Problem("Could not confirm keyring update.")
                msg = "Saved in desktop keyring. Connection untested." if present else "Local key removed."
            except routes.Problem as error:
                msg = str(error)
            box.post(route.label + " · " + msg)

        self.status.setText("Updating desktop keyring…")
        self.job = bridge().submit("CodeKey", work, self.key_done)
        self.refresh()

    def key_done(self, message):
        self.job = None
        self.status.setText(message)
        self.refresh()

    def choose_root(self):
        name = QFileDialog.getExistingDirectory(self, "Choose one project", str(Path.home()),
                                               QFileDialog.Option.DontResolveSymlinks)
        if name:
            try:
                self.root = project.project(name)
                self.attach(None)
            except (OSError, ValueError, routes.Problem):
                self.status.setText("Choose an accessible project folder you own, without links.")

    def choose_file(self):
        name, _ = QFileDialog.getOpenFileName(self, "Choose source", str(self.root), "Python (*.py)",
                                              options=QFileDialog.Option.DontResolveSymlinks)
        if name:
            self.attach(None)
            try:
                self.attach(project.inspect(self.root, Path(name)))
            except routes.Problem as error:
                self.status.setText(str(error))
            except (OSError, ValueError):
                self.status.setText("Cannot safely read this file. Choose regular UTF-8 source without links.")

    def attach(self, source):
        self.source = source
        self.undo_text = None
        self.target.setText(str(source.path) if source else f"Project · {self.root} · no file attached")
        self.result.setPlainText(source.text if source else "")
        self.status.setText("Local preview · the next review shows exactly what would be sent.")
        self.changed()

    def check_source(self):
        try:
            self.source.current()
            project.test(self.source.path, self.source.text)
            self.status.setText("Python syntax passed · no project code ran.")
        except routes.Problem as error:
            self.status.setText(str(error))
        except (OSError, ValueError):
            self.status.setText("Check failed. Reselect the source.")

    def offer(self):
        self.models.setCurrentIndex(routes.ROUTES.index(routes.GLM))
        self.ask()

    def ask(self):
        if self.job or not self.current():
            return
        route, task, snapshot = self.route, self.task.toPlainText(), self.source
        source = snapshot.text if snapshot else ""
        try:
            body = routes.payload(route, task, source)
            scope = (f"{route.label} · {route.model}" + (" via Decart" if route is routes.GLM else "")
                     + "\nThe provider may store or process this request. Inspect the full body below. "
                     "Only share code you have permission to send. No automatic fallback.")
            check = ("I verified this Groq key uses a Free organization with billing off."
                     if route is routes.GROQ else "I approve this one request to OpenRouter and Decart.")
            if not review(self, "Send once", scope, json.dumps(body, indent=2, ensure_ascii=False), check):
                return
            if not self.current() or task != self.task.toPlainText() or snapshot is not self.source or route is not self.route:
                return
            if snapshot:
                snapshot.current()
        except routes.Problem as error:
            self.status.setText(str(error))
            return
        except (OSError, ValueError):
            self.status.setText("Cannot verify the file. Reselect it.")
            return

        def work(box):
            try:
                text, edit = routes.send(route, task, source, True, box.stop)
                box.post("answer", text, edit)
            except routes.Unavailable as error:
                box.post("unavailable", str(error), None)
            except routes.Problem as error:
                box.post("error", str(error), None)
            except Exception:
                box.post("error", "Unexpected response. No local changes.", None)

        self.changed()
        self.result.clear()
        self.status.setText(f"{route.label} · {route.model} · waiting for reply…")
        self.job = bridge().submit("Code", work, self.receive)
        self.refresh()

    def receive(self, kind, message, edit):
        self.job = None
        self.refresh()
        if not self.current():
            return
        route = self.route
        self.status.setText(f"{route.label} · {route.model} · " +
                            (message if kind != "answer" else "Reply received"))
        if kind == "unavailable" and route is routes.GROQ:
            self.fallback.show()
        if kind != "answer":
            return
        self.result.setPlainText(message)
        if edit:
            try:
                self.source.current()
                self.proposed = self.source.draft(*edit)
                self.result.appendPlainText("\nLocal diff · syntax passed\n" + self.source.diff(self.proposed))
                self.refresh()
            except routes.Problem as error:
                self.status.setText(str(error))
            except (OSError, ValueError, RecursionError):
                self.status.setText("Proposal could not be verified. Nothing applied.")

    def write(self, undo):
        source = self.source
        text = self.undo_text if undo else self.proposed
        if text is None or not self.current() or self.job:
            return
        action = "Undo edit" if undo else "Apply edit"
        if not review(self, action, f"{source.path}\nOnly this file changes. Syntax checks do not verify behavior. "
                      "Undo expires on close, another edit or file selection.", source.diff(text)):
            return
        if not self.current() or self.source is not source:
            return
        try:
            saved = source.write(text, approved=True, undo=undo)
            self.attach(saved)
            self.undo_text = None if undo else source.text
            self.status.setText("Original bytes restored." if undo else
                                "Saved and read back · syntax passed · no project code executed.")
        except routes.Problem as error:
            self.status.setText(str(error))
        except (OSError, ValueError, RecursionError):
            self.status.setText("Unable to verify the edit. Inspect the file before retrying.")
        self.refresh()
