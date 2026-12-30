"""User-selected local context, reviewed provider requests and reversible patches."""
import json
from pathlib import Path
from threading import Event

from PyQt6.QtCore import Qt, QSignalBlocker, QTimer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                             QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout,
                             QListWidget, QTreeWidget, QTreeWidgetItem, QSplitter, QWidget)

from core import hades_project as project, hades_routes as routes
from core import hades_patch as patches, hades_runner as runner, hades_workspace as workspace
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
        self.setWindowTitle("Hades Code 2.0 · Project workspace")
        self.resize(1040, 690)
        self.setStyleSheet(f"""
            QDialog {{ background:{C.BG}; }}
            QLabel, QCheckBox {{ color:{C.TEXT}; }}
            QTreeWidget, QListWidget, QPlainTextEdit, QLineEdit, QPushButton, QComboBox, QAbstractItemView {{
                color:{C.TEXT}; background:{C.BAR_BG}; padding:6px;
                border:1px solid {C.BORDER}; border-radius:4px; }}
            QTreeWidget::item, QListWidget::item {{ min-height:22px; }}
            QTreeWidget::item:selected, QListWidget::item:selected {{ background:{C.BORDER}; }}
            QTreeWidget::indicator:unchecked {{border:1px solid {C.TEXT_DIM};background:{C.BG}}}
            QTreeWidget::indicator:checked {{border:1px solid {C.PRI};background:{C.PRI}}}
            QSplitter::handle {{background:{C.BORDER};}}
            QPushButton:focus, QPushButton:hover, QLineEdit:focus, QPlainTextEdit:focus {{
                border-color:{C.PRI}; }}
            QPushButton:disabled {{ color:{C.TEXT_DIM}; }}
            QPushButton#send {{ background:{C.PRI}; color:{C.BG}; }}""")
        self.root = self.proposed = self.undo_text = self.job = self.scan_job = None
        self.files = ()
        self.access = None
        self.linked = workspace.stored()
        self.scan_report = ""
        self.suggestions = ()
        self.test_stop = None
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
        self.folder = button("Choose folder to scan…", self.choose_root)
        self.folder.setToolTip("Scan once locally. Use Link to remember a folder for later requests.")
        self.open = button("Add file…", self.choose_file)
        self.check = button("Check Python", self.check_source)
        self.tests = button("Run tests…", self.run_tests)
        self.tests.setToolTip("Select a top-level test_*.py file and the Python modules it imports.")
        row(box, self.folder, self.open, self.check, self.tests)
        panes = QSplitter(Qt.Orientation.Horizontal)
        panes.setChildrenCollapsible(False)
        box.addWidget(panes, 1)
        side, editor = QWidget(), QWidget()
        panes.addWidget(side)
        panes.addWidget(editor)
        side.setMinimumWidth(252)
        editor.setMinimumWidth(430)
        left, right = QVBoxLayout(side), QVBoxLayout(editor)
        left.setContentsMargins(0, 0, 10, 0)
        right.setContentsMargins(10, 0, 0, 0)
        panes.setSizes([295,660])
        self.path = label("LOCAL   /   No project")
        self.path.setStyleSheet(f"color:{C.PRI}")
        self.link = button("Link", self.toggle_link)
        self.link.setAccessibleName("Remember or forget project access")
        self.link.setToolTip("Choose or remember a project for future local reads. Forget revokes that access.")
        self.link.setFixedWidth(80)
        row(left, self.path, self.link)
        self.query = QLineEdit()
        self.query.setMaxLength(100)
        self.query.setPlaceholderText("Search path or text…")
        self.query.setAccessibleName("Search this project locally")
        self.query.setClearButtonEnabled(True)
        self.query.textChanged.connect(self.query_changed)
        self.query.returnPressed.connect(self.search)
        self.find = button("Scan", self.search)
        self.find.setToolTip("Search paths and text locally. Clear the field to rescan the folder.")
        row(left, self.query, self.find)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(13)
        self.tree.setAccessibleName("Local project files, check to include")
        self.tree.itemChanged.connect(self.choose_item)
        left.addWidget(self.tree, 3)
        self.scan_status = label("Choose a folder for one scan, or Link to remember it.")
        left.addWidget(self.scan_status)
        self.suggest = button("Find files for task", self.suggest_files)
        self.suggest.setToolTip("Rank relevant local files using the task. Nothing is sent.")
        left.addWidget(self.suggest)
        self.include = button("Add suggestions", self.include_suggestions)
        left.addWidget(self.include)
        self.target = label("Selected   ·   0 / 6")
        self.target.setToolTip("Select up to 6 files, 12,000 bytes each, 36,000 bytes total.")
        self.target.setStyleSheet(f"color:{C.PRI}")
        left.addWidget(self.target)
        self.chosen = QListWidget()
        self.chosen.setAccessibleName("Selected context")
        self.chosen.currentRowChanged.connect(self.inspect_selected)
        self.chosen.itemClicked.connect(lambda item: self.inspect_selected(self.chosen.row(item)))
        left.addWidget(self.chosen, 2)
        self.detach = button("Remove", self.detach_file)
        self.clear = button("Clear", lambda: self.attach(None))
        row(left, self.detach, self.clear)
        right.addWidget(label("Review every send. Only the task and selected source go to this provider. "
                              "No history, memory, voice or automatic retries."))
        self.task = QPlainTextEdit()
        self.task.setAccessibleName("Hades task")
        self.task.setPlaceholderText("Ask a question or describe a change across the selected files…")
        self.task.setPlainText(draft)
        self.task.setMaximumHeight(106)
        right.addWidget(self.task, 1)
        self.views = QComboBox()
        self.views.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.views.setAccessibleName("Review plan and individual changes")
        self.views.currentIndexChanged.connect(self.show_diff)
        right.addWidget(self.views)
        self.status = label("Ready · keys stay in the desktop keyring")
        self.status.setAccessibleName("Task status")
        right.addWidget(self.status)
        self.result = QPlainTextEdit()
        self.result.setReadOnly(True)
        self.result.setFont(mono_font(10))
        self.result.setAccessibleName("Hades response, local source or proposed diff")
        self.result.setPlaceholderText("Local reports and selected files appear here. No provider key is needed "
                                       "to scan or search. Only checked files can enter a reviewed request.")
        right.addWidget(self.result, 3)
        self.close_btn = button("Close", self.reject)
        self.restore = button("Undo patch", lambda: self.write(True))
        self.apply = button("Review patch", lambda: self.write(False))
        self.send = button("Review request", self.ask)
        self.send.setObjectName("send")
        self.fallback = button("Review GLM Free", self.offer)
        row(box, self.close_btn, self.restore, self.apply, self.fallback, self.send)
        self.fallback.hide()
        self.models.currentIndexChanged.connect(self.changed)
        self.task.textChanged.connect(self.changed)
        self.finished.connect(self.cancel)
        self.refresh()
        self._resume = QTimer(self)
        self._resume.setSingleShot(True)
        self._resume.timeout.connect(self.resume)
        self._resume.start(0)

    @property
    def route(self):
        return routes.ROUTES[self.models.currentIndex()]

    def current(self):
        home = self.parentWidget()
        return (self.isVisible() and home.isVisible() and not home.isMinimized()
                and persona(home._assistant_name) is HADES and not home.call and not home.pending)

    def changed(self):
        if self.proposed:
            self.result.clear()
        self.proposed = None
        self.suggestions = ()
        self.views.clear()
        self.fallback.hide()
        self.refresh()

    def scan_request(self):
        if not self.files and self.task.document().characterCount() <= 241:
            task = workspace.intent(self.task.toPlainText().strip())
            if task and task.kind == "scan":
                return task
        return None

    def refresh(self):
        idle = self.job is None
        for widget in (self.models, self.settings, self.folder, self.task):
            widget.setEnabled(idle)
        self.open.setEnabled(idle and self.root is not None)
        saved = self.linked
        self.link.setEnabled(idle)
        self.link.setText("Forget" if saved and self.access in (None, saved) else
                          "Link" if self.access else "Link…")
        if self.access:
            scope = "LINKED" if self.access == saved else "ONCE"
            self.path.setText(scope + "   /   " + self.root.name[:22])
            self.path.setToolTip(str(self.root))
        self.suggest.setEnabled(idle and not self.proposed and bool(self.root and self.task.toPlainText().strip()))
        self.include.setVisible(bool(self.suggestions))
        self.include.setEnabled(idle)
        for control in (self.tree, self.find, self.query):
            control.setEnabled(idle and self.root is not None)
        self.views.setVisible(self.proposed is not None)
        self.detach.setEnabled(idle and bool(self.files))
        self.clear.setEnabled(idle and bool(self.files))
        self.chosen.setEnabled(idle and bool(self.files))
        self.check.setEnabled(idle and any(s.path.suffix == ".py" for s in self.files))
        self.tests.setText("Cancel tests" if self.test_stop else "Run tests…")
        self.tests.setEnabled((idle and bool(self.files)) or self.test_stop is not None)
        self.apply.setEnabled(idle and self.proposed is not None)
        self.restore.setEnabled(idle and self.undo_text is not None)
        self.send.setText("Scan locally" if self.scan_request() else "Review request")
        self.send.setEnabled(idle and bool(self.task.toPlainText().strip()))
        self.close_btn.setText("Close" if idle else "Cancel and close")

    def cancel(self, *_):
        self._resume.stop()
        if self.test_stop:
            self.test_stop.set()
        self.stop_search()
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

    def resume(self):
        if self.root or not self.current():
            return
        saved = workspace.stored()
        if saved:
            self.bind(saved)

    def bind(self, access):
        try:
            root = access.verify()
        except (routes.Problem, OSError, ValueError, RuntimeError):
            self.status.setText("Folder unavailable or replaced. Choose the project again or forget its link.")
            return
        self.root, self.access = root, access
        self.stop_search()
        self.undo_text = None
        self.query.clear()
        self.attach(None)
        if request := self.scan_request():
            self.local_request(request)
        else:
            self.search(task=self.task.toPlainText().strip())

    def clear_root(self):
        self.stop_search()
        self.root = self.access = self.undo_text = None
        self.path.setText("LOCAL   /   No project")
        self.path.setToolTip("")
        self.tree.clear()
        self.query.clear()
        self.attach(None)
        self.scan_status.setText("Choose a folder for one scan, or Link to remember it.")

    def verify_access(self):
        if not self.access or (self.access == self.linked and self.access != workspace.stored()):
            raise routes.Problem("Project access changed. Choose the folder again.")
        return self.access.verify()

    def toggle_link(self):
        if self.job or not self.current():
            return
        previous = workspace.stored()
        if self.linked != previous:
            self.linked = previous
            self.clear_root()
            self.status.setText("Project link changed. Reopen Code to review it.")
            return
        try:
            if previous and self.access in (None, previous):
                workspace.remember(None)
                self.clear_root()
                self.status.setText("Link removed and local selection cleared. Files are unchanged.")
            else:
                access = self.access or self.pick_root()
                if not access:
                    return
                if not review(self, "Link folder", "Allow local project access across restarts?",
                              str(access.root) + "\n\nHades may read eligible source files here on your next project "
                              "request or when you open Code. Files over 12,000 bytes and up to 128 KiB are "
                              "search only. This replaces any earlier link. No background scan, "
                              "automatic sharing or write permission. Use Forget or /project forget to revoke.",
                              "Allow local reads of this folder"):
                    return
                if not self.current() or self.access not in (None, access) or workspace.stored() != previous:
                    return
                workspace.remember(access)
                self.linked = access
                if not self.access:
                    self.bind(access)
                self.status.setText("Linked for Hades · ask “scan this project” from the dashboard.")
        except (OSError, ValueError, RuntimeError, routes.Problem):
            self.status.setText("Could not change local access. Check the folder and settings.")
        self.linked = workspace.stored()
        self.refresh()

    def pick_root(self):
        if self.job or not self.current():
            return
        name = QFileDialog.getExistingDirectory(self, "Choose an owned project for local scanning", str(Path.home()),
                                               QFileDialog.Option.DontResolveSymlinks)
        if name and self.current():
            try:
                return workspace.Access.inspect(name)
            except routes.Problem as error:
                self.status.setText(str(error))
            except (OSError, ValueError, RuntimeError):
                self.status.setText("Choose an accessible project folder you own, without links.")

    def choose_root(self):
        if access := self.pick_root():
            self.bind(access)

    def query_changed(self):
        self.stop_search()
        self.tree.clear()
        self.suggestions = ()
        self.include.hide()
        if self.scan_report and self.result.toPlainText() == self.scan_report:
            self.result.clear()
        self.scan_report = ""
        self.find.setText("Search" if self.query.text().strip() else "Scan")
        self.scan_status.setText("Press Enter to search locally." if self.query.text().strip()
                                 else "Press Scan for all eligible files.")

    def stop_search(self):
        if self.scan_job:
            self.scan_job.cancel()
            self.scan_job = None
            self.find.setText("Search" if self.query.text().strip() else "Scan")
            self.scan_status.setText("Search cancelled.")

    def suggest_files(self):
        self.stop_search()
        self.query.clear()
        self.search(task=self.task.toPlainText().strip())

    def include_suggestions(self):
        if not self.suggestions or self.job:
            return
        try:
            self.verify_access()
            chosen = list(self.files)
            selected = {s.name for s in chosen}
            for name in self.suggestions:
                if name not in selected and len(chosen) < project.MAX_FILES:
                    src = project.inspect(self.root, self.root / name)
                    if sum(len(s.text.encode()) for s in chosen) + len(src.text.encode()) <= project.MAX_TOTAL:
                        chosen.append(src)
            skipped = set(self.suggestions) - {s.name for s in chosen}
            self.set_files(project.selection(tuple(chosen)))
            if skipped:
                self.status.setText("Some suggestions did not fit. Review or remove files to select others.")
        except (OSError, ValueError, RuntimeError, routes.Problem):
            self.status.setText("The suggested files changed. Refresh the search.")

    def search(self, *, task=""):
        if not self.root or self.job or not self.current():
            return
        if self.scan_job:
            self.stop_search()
            return
        if self.access == self.linked and self.access != workspace.stored():
            self.clear_root()
            self.status.setText("Link changed. Choose the folder again.")
            return
        access, query = self.access, self.query.text()
        self.query_changed()

        def scan(box):
            try:
                stats = project.ScanStats()
                items, limited, report, suggestions = workspace.index(access, query, box.stop, task=task,
                                                                      inventory=stats)
                unit = ("match" if len(items) == 1 else "matches") if query.strip() else (
                    "file" if len(items) == 1 else "files")
                result = f"{len(items)} {unit}"
                if not stats.checked:
                    result = "No eligible source"
                if stats.search_only:
                    result += f" · {len(stats.search_only)} search only"
                result += " · partial scan" if limited else " · local only"
                box.post(box, access, items, result, task, report, suggestions, stats.search_only)
            except routes.Problem as error:
                box.post(box, access, [], str(error))
            except (OSError, ValueError, RuntimeError):
                box.post(box, access, [], "Folder unavailable. Choose it again or check its ignore rules.")

        self.find.setText("Cancel")
        self.scan_status.setText("Scanning locally… No upload.")
        self.scan_job = bridge().submit("Project", scan, self.finish_scan)

    def finish_scan(self, job, access, rows, message, task="", report="", suggestions=(), search_only=()):
        if job is not self.scan_job:
            return
        self.scan_job = None
        self.find.setText("Search" if self.query.text().strip() else "Scan")
        if not self.current() or self.access != access:
            return
        try:
            self.verify_access()
        except (OSError, ValueError, RuntimeError, routes.Problem):
            self.clear_root()
            self.status.setText("Project access changed. Choose the folder again.")
            return
        self.show_tree(rows, message, task, report, suggestions, search_only)

    def show_tree(self, rows, message, task="", report="", suggestions=(), search_only=()):
        self.scan_status.setText(message)
        if (not self.job and not self.proposed and report and
                (not task or task == self.task.toPlainText().strip())):
            self.scan_report = report
            self.result.setPlainText(report)
            self.suggestions = suggestions
            self.include.setVisible(bool(suggestions))
        tree = self.tree
        folders = {"": tree.invisibleRootItem()}
        with QSignalBlocker(tree):
            for rel, line in rows:
                parent = ""
                *parts, leaf = rel.split("/")
                for part in parts:
                    key = parent + part + "/"
                    if key not in folders:
                        folders[key] = QTreeWidgetItem(folders[parent], [part])
                    parent = key
                item = QTreeWidgetItem(folders[parent], [leaf + (f"   ·   L{line}" if line else "")])
                if rel in search_only:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                    item.setText(0, item.text(0) + "  ·  search only")
                    item.setToolTip(0, rel + "\nOver 12,000 bytes. Local search only, no sharing or edits.")
                    continue
                item.setData(0, Qt.ItemDataRole.UserRole, rel)
                item.setToolTip(0, rel)
            tree.expandToDepth(1 if not self.query.text() else 8)
        self.sync_checks()

    def sync_checks(self):
        names = {s.name for s in self.files}
        with QSignalBlocker(self.tree):
            for item in self.tree.findItems("*", Qt.MatchFlag.MatchWildcard | Qt.MatchFlag.MatchRecursive):
                rel = item.data(0, Qt.ItemDataRole.UserRole)
                if rel:
                    item.setCheckState(0, Qt.CheckState.Checked if rel in names else Qt.CheckState.Unchecked)

    def choose_item(self, item, *_):
        name = item.data(0, Qt.ItemDataRole.UserRole)
        if not name or self.job:
            return
        if item.checkState(0) == Qt.CheckState.Checked:
            self.add_path(self.root / name)
        else:
            self.set_files(tuple(s for s in self.files if s.name != name))

    def choose_file(self):
        if self.job or not self.root or not self.current():
            return
        name, _ = QFileDialog.getOpenFileName(self, "Choose source", str(self.root),
            "Source ("+" ".join("*"+ext for ext in sorted(project.EXTENSIONS))+")",
            options=QFileDialog.Option.DontResolveSymlinks)
        if name:
            self.add_path(Path(name))

    def add_path(self, path):
        try:
            self.verify_access()
            self.attach(project.inspect(self.root, path))
        except routes.Problem as error:
            self.status.setText(str(error))
        except (OSError, ValueError, RuntimeError):
            self.status.setText("Cannot safely read this file. Select regular UTF-8 source without links.")
        self.sync_checks()

    def attach(self, source):
        files = () if not source else tuple(s for s in self.files if s.path != source.path) + (source,)
        self.set_files(project.selection(files) if files else ())

    def detach_file(self):
        index = self.chosen.currentRow()
        if 0 <= index < len(self.files):
            self.set_files(self.files[:index] + self.files[index+1:])

    def set_files(self, files):
        self.files = files
        self.changed()
        self.result.clear()
        self.target.setText(f"Selected   ·   {len(files)} / 6   ·   {sum(len(s.text.encode()) for s in files):,} B")
        self.chosen.clear()
        for src in files:
            self.chosen.addItem(src.name)
            self.chosen.item(self.chosen.count()-1).setToolTip(src.name)
        self.chosen.setCurrentRow(len(files)-1)
        self.sync_checks()
        self.status.setText("Local preview · check files to share up to 36,000 bytes.")

    def inspect_selected(self, index):
        if not self.job and 0 <= index < len(self.files):
            self.views.setCurrentIndex(-1)
            self.result.setPlainText(self.files[index].text)

    def check_source(self):
        try:
            checked = 0
            for src in self.files:
                if src.path.suffix == ".py":
                    src.current()
                    project.test(src.path, src.text)
                    checked += 1
            self.status.setText(f"Python syntax passed on {checked} · no project code ran.")
        except routes.Problem as error:
            self.status.setText(str(error))
        except (OSError, ValueError, RecursionError):
            self.status.setText("Check failed. Reselect the source.")

    def offer(self):
        self.models.setCurrentIndex(routes.ROUTES.index(routes.GLM))
        self.ask()

    def local_request(self, request):
        if not self.root:
            self.choose_root()
            return
        if len(request.query) > self.query.maxLength() or (request.query and not request.query.isprintable()):
            self.status.setText("Search for up to 100 printable characters.")
            return
        self.stop_search()
        self.query.setText(request.query)
        self.search()

    def ask(self):
        if self.job or not self.current():
            return
        if request := self.scan_request():
            self.local_request(request)
            return
        route, task, snapshot = self.route, self.task.toPlainText(), self.files
        source = tuple((src.name, src.text) for src in snapshot) or ""
        try:
            if snapshot:
                self.verify_access()
            for src in snapshot:
                src.current()
            body = routes.payload(route, task, source)
            scope = (f"{route.label} · {route.model}" + (" via Decart" if route is routes.GLM else "")
                     + "\nThe provider may store or process this request. Inspect the full body below. "
                     "Only share code you have permission to send. No automatic fallback.")
            check = ("I verified this Groq key uses a Free organization with billing off."
                     if route is routes.GROQ else "I approve this one request to OpenRouter and Decart.")
            if not review(self, "Send once", scope, json.dumps(body, indent=2, ensure_ascii=False), check):
                return
            if not self.current() or task != self.task.toPlainText() or snapshot is not self.files or route is not self.route:
                return
            if snapshot:
                self.verify_access()
            for src in snapshot:
                src.current()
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
        self.stop_search()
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
                self.proposed = patches.propose(self.files, message, edit)
                self.views.addItem("Plan and all changes")
                for src, _ in self.proposed.changes:
                    self.views.addItem("Diff   /   " + src.name)
                count = len(self.proposed.changes)
                self.status.setText(f"{route.label} · {route.model} · {count} proposed "
                                    + ("change" if count == 1 else "changes"))
                self.refresh()
            except routes.Problem as error:
                self.status.setText(str(error))
            except (OSError, ValueError, RecursionError):
                self.status.setText("Proposal could not be verified. Nothing applied.")

    def show_diff(self, index):
        if self.proposed and index >= 0:
            self.result.setPlainText(self.proposed.detail(index-1) if index else self.proposed.review())

    def write(self, undo):
        patch = self.undo_text if undo else self.proposed
        if not patch or not self.current() or self.job:
            return
        action = "Undo patch" if undo else "Apply patch"
        try:
            self.verify_access()
            patch.verify()
            contents = patch.review()
            scope = ("All listed files will be replaced individually. "
                     "Check every diff. Rollback is best effort. Undo expires on another write, project change or close.")
            if not review(self, action, scope, contents, "I reviewed every file and approve these exact changes."):
                return
            if (not self.current() or self.job or patch is not (self.undo_text if undo else self.proposed)
                    or self.root != patch.files[0].root):
                return
            self.verify_access()
            files, inverse = patch.apply(patches.digest(contents))
            self.undo_text = inverse
            self.set_files(files)
            self.status.setText("Original bytes restored and read back." if undo else
                                "Changes saved and read back. No project code executed.")
        except routes.Problem as error:
            self.status.setText(str(error))
        except (OSError, ValueError, RecursionError):
            self.status.setText("Could not verify these files. Inspect and reselect before retrying.")
        self.refresh()

    def run_tests(self):
        if self.test_stop:
            self.test_stop.set()
            self.tests.setEnabled(False)
            self.status.setText("Stopping isolated tests…")
            return
        if not self.current() or self.job or not self.files:
            return
        try:
            self.verify_access()
            run = runner.Run(self.files)
        except (routes.Problem, OSError, RuntimeError, ValueError) as error:
            self.test_result(None, str(error) if isinstance(error, routes.Problem) else runner.MANUAL)
            return
        contents = run.review()
        if (not review(self, "Run isolated tests", "Python unittest discovery on the selected snapshots.",
                       contents, "These tests and imports execute code. Run this set once.")
                or not self.current() or self.files != run.files or self.job):
            run.close()
            return

        self.stop_search()
        self.test_stop = stop = Event()

        def work(box):
            try:
                box.post(*run.run(patches.digest(contents), stop))
            except routes.Problem as error:
                box.post(None, str(error))
            except Exception:
                box.post(None, "Isolated test failed to start or finish. No host retry.")

        self.status.setText("Running selected tests in isolation…")
        self.job = bridge().submit("Tests", work, self.test_result)
        self.refresh()

    def test_result(self, code, output):
        self.test_stop = None
        self.job = None
        self.refresh()
        if not self.current():
            return
        self.views.setCurrentIndex(-1)
        self.status.setText("Test runner stopped" if code is None else
                            f"Isolated unittest · exit {code} · untrusted output")
        self.result.setPlainText(output)
