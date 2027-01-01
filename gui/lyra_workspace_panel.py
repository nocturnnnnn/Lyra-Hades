"""Local workspace controls. The controller owns every query and action."""
from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QHeaderView, QHBoxLayout, QLabel, QPushButton,
    QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from core.lyra_desktop import REGISTERED
from gui.style import px_font, scroll_css
from gui.theme import C


def _label(text, size=12, *, heading=False):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(not heading)
    if heading:
        label.setFont(px_font(size, QFont.Weight.DemiBold, spacing=1.1))
        label.setStyleSheet(f"color:{C.TEXT};")
    return label


def _button(text, slot, kind=""):
    button = QPushButton(text)
    button.setObjectName(kind)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(slot)
    return button


class WorkspacePanel(QDialog):
    """Emit the selected registered app or exact snapshot entry, never a row number."""
    refresh_requested = pyqtSignal()
    open_requested = pyqtSignal(object, int)
    move_requested = pyqtSignal(object, int)
    undo_requested = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._rows = ()
        self._busy = self._can_undo = self._loaded = False
        self.setWindowTitle("Workspace Control")
        self.resize(580, 510)
        self.setFont(px_font(13))
        self.setStyleSheet(f"""
            QDialog {{ background:{C.BG}; }}
            QLabel {{ color:{C.WHITE}; }}
            QPushButton, QComboBox, QSpinBox, QTreeWidget, QComboBox QAbstractItemView {{
                background:{C.PANEL}; color:{C.WHITE}; border:1px solid {C.BORDER_B};
                selection-background-color:{C.BORDER_B}; selection-color:{C.WHITE}; }}
            QPushButton, QComboBox, QSpinBox {{ min-height:30px; padding:0 9px; }}
            QPushButton#tile {{ min-width:22px; padding:0 3px; }}
            QPushButton#action:enabled, QPushButton:checked:enabled {{
                background:{C.PRI_GHO}; color:{C.WHITE}; border-color:{C.PRI_DIM};
                border-bottom:2px solid {C.PRI}; }}
            QPushButton#action:enabled:hover, QPushButton#action:enabled:focus,
            QPushButton:enabled:hover, QPushButton:enabled:focus, QComboBox:focus, QSpinBox:focus,
            QTreeWidget:focus {{ border-color:{C.PRI}; }}
            QPushButton:disabled, QComboBox:disabled, QSpinBox:disabled {{
                background:{C.PANEL}; color:{C.TEXT_DIM}; border:1px solid {C.BORDER}; }}
            QHeaderView::section {{ background:{C.BAR_BG}; color:{C.TEXT};
                border:none; padding:5px; }}
            QTreeWidget::item {{ min-height:27px; padding:0 5px; }}
            QTreeWidget::item:hover {{ background:{C.PANEL2}; }}
            QTreeWidget::item:selected {{ background:{C.BORDER_B}; color:{C.WHITE}; }}
        """ + scroll_css())
        body = QVBoxLayout(self)
        body.setContentsMargins(18, 16, 18, 16)
        body.setSpacing(8)

        def line():
            layout = QHBoxLayout()
            layout.setSpacing(6)
            body.addLayout(layout)
            return layout

        top = line()
        top.addWidget(_label("WORKSPACE CONTROL", 15, heading=True))
        top.addStretch()
        self.current = _label("")
        top.addWidget(self.current)
        self.refresh_button = _button("Refresh", self.refresh_requested)
        self.refresh_button.setShortcut("F5")
        self.refresh_button.setToolTip("Refresh the local window list (F5)")
        top.addWidget(self.refresh_button)

        destination_label = _label("&DESTINATION   /   1–99", 11, heading=True)
        body.addWidget(destination_label)
        destinations = line()
        self.destination = QSpinBox()
        self.destination.setRange(1, 99)
        destination_label.setBuddy(self.destination)
        self.destination.setAccessibleName("Destination workspace, 1 to 99")
        self.destination.setFont(px_font(14, mono=True))
        self.destination.setMinimumWidth(72)
        self.tiles = {}
        for n in range(1, 10):
            button = _button(str(n), lambda _, i=n: self._choose(i), "tile")
            button.setCheckable(True)
            button.setFont(px_font(14, QFont.Weight.DemiBold, mono=True))
            button.setAccessibleName(f"Destination workspace {n}")
            self.tiles[n] = button
            destinations.addWidget(button, 1)
        destinations.addWidget(self.destination)

        app_label = _label("REGISTERED &APP", 11, heading=True)
        body.addWidget(app_label)
        launch = line()
        self.apps = QComboBox()
        self.apps.setAccessibleName("Registered application")
        app_label.setBuddy(self.apps)
        self.apps.setPlaceholderText("No registered apps available")
        launch.addWidget(self.apps, 1)
        self.open_button = _button("", self._place, "action")
        launch.addWidget(self.open_button)
        self.app_hint = _label("Checking local windows…")
        body.addWidget(self.app_hint)

        self.window_heading = _label("OPEN &WINDOWS", 11, heading=True)
        body.addWidget(self.window_heading)
        self.windows = QTreeWidget()
        self.window_heading.setBuddy(self.windows)
        self.windows.setAccessibleName("Registered windows, by application and window number")
        self.windows.setHeaderLabels(["Application", "Window", "Workspace", "State"])
        self.windows.setRootIsDecorated(False)
        self.windows.setUniformRowHeights(True)
        self.windows.setMinimumHeight(94)
        self.windows.header().setStretchLastSection(False)
        self.windows.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.windows.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        body.addWidget(self.windows, 1)
        selection = line()
        self.move_hint = _label("")
        selection.addWidget(self.move_hint, 1)
        self.move_button = _button("", self._move, "action")
        selection.addWidget(self.move_button)
        self.status = _label("Only registered apps appear here. Window titles stay private.")
        self.status.setAccessibleName("Workspace action status")
        self.status.setStyleSheet(f"background:{C.BAR_BG}; border-left:2px solid {C.PRI}; padding:7px;")
        body.addWidget(self.status)
        bottom = line()
        self.undo_button = _button("Undo last move", self.undo_requested)
        bottom.addWidget(self.undo_button)
        bottom.addStretch()
        self.close_button = _button("Close", self.reject)
        bottom.addWidget(self.close_button)
        self.apps.currentIndexChanged.connect(self._update_controls)
        self.destination.valueChanged.connect(self._update_controls)
        self.windows.itemSelectionChanged.connect(self._update_controls)
        self.set_busy(False)

    def set_snapshot(self, windows, current=None, apps=None):
        """Only display registry names and the compositor's title-free public fields."""
        selected = self._selected()
        valid = type(current) is int and 1 <= current <= 99
        self.current.setText(f"Current · {current}" if valid else "")
        if not self._loaded and valid:
            self.destination.setValue(current)
        if apps is not None or not self._loaded:
            previous = self.apps.currentData()
            with QSignalBlocker(self.apps):
                self.apps.clear()
                for app in REGISTERED:
                    if apps is None or app in apps:
                        self.apps.addItem(app.name, app)
                        if app is previous:
                            self.apps.setCurrentIndex(self.apps.count() - 1)
                if self.apps.currentIndex() == -1 and self.apps.count():
                    self.apps.setCurrentIndex(0)
        self._loaded = True
        self._rows = tuple(w for w in windows if any(w.app is a for a in REGISTERED))
        self.window_heading.setText(f"OPEN &WINDOWS   /   {len(self._rows)}")
        with QSignalBlocker(self.windows):
            self.windows.clear()
            for entry in self._rows:
                state = "Active" if entry.active else ""
                if not entry.movable:
                    state = "Active · Locked" if entry.active else "Locked"
                item = QTreeWidgetItem(self.windows, [
                    entry.app.name, f"#{entry.ordinal}", str(entry.workspace or "—"), state])
                item.setData(0, Qt.ItemDataRole.UserRole, entry)
                if entry.active:
                    item.setFont(0, px_font(13, QFont.Weight.DemiBold))
                if (entry.movable and selected is not None and entry.app is selected.app
                        and entry.window is not None and entry.window == selected.window):
                    self.windows.setCurrentItem(item)
        self._update_controls()

    def set_busy(self, busy, message=""):
        self._busy = busy
        for control in (self.refresh_button, self.windows, self.destination, *self.tiles.values()):
            control.setEnabled(not busy)
        if message:
            self.set_status(message)
        self._update_controls()

    def set_status(self, message):
        self.status.setText(message)

    def set_undo(self, available, label=""):
        self._can_undo = available
        self.undo_button.setText(label if available and label else "Undo last move")
        self.undo_button.setEnabled(available and not self._busy)

    def _choose(self, number):
        self.tiles[number].setChecked(True)
        self.destination.setValue(number)

    def _selected(self):
        items = self.windows.selectedItems()
        return items[0].data(0, Qt.ItemDataRole.UserRole) if items else None

    def _update_controls(self):
        dest = self.destination.value()
        for n, tile in self.tiles.items():
            tile.setChecked(n == dest)
        self.undo_button.setEnabled(self._can_undo and not self._busy)
        app = self.apps.currentData()
        self.apps.setEnabled(not self._busy and app is not None)
        matches = [w for w in self._rows if w.app is app]
        text, hint = f"Open on {dest}", "Opens the app without files or arguments."
        if not self._loaded:
            hint = "Checking local windows…"
        elif not app:
            hint = "No installed app was verified."
        elif len(matches) > 1:
            text = "Choose window"
            hint = f"{len(matches)} {app.name} windows. Select the exact one below."
        elif matches:
            row = matches[0]
            text = f"Move to {dest}"
            hint = row.reason or (f"Already on workspace {dest}." if row.workspace == dest
                                  else f"Moves the existing {app.name} window from workspace {row.workspace}.")
        self.open_button.setText(text)
        self.open_button.setEnabled(not self._busy and app is not None and
                                    (not matches or (len(matches) == 1 and matches[0].movable
                                                     and matches[0].workspace != dest)))
        self.app_hint.setText(hint)
        selected = self._selected()
        self.move_button.setText(f"Move selected to {dest}")
        self.move_button.setEnabled(not self._busy and selected is not None and selected.movable
                                    and selected.workspace != dest)
        if selected:
            hint = selected.reason or (f"Already on workspace {dest}." if selected.workspace == dest else
                                       f"{selected.app.name} #{selected.ordinal} · {selected.workspace} → {dest}")
        else:
            hint = "Select one window to move." if self._rows else "No registered windows listed."
        self.move_hint.setText(hint)

    def _place(self):
        if not self.open_button.isEnabled():
            return
        app = self.apps.currentData()
        matches = [row for row in self._rows if row.app is app]
        if not matches:
            self.open_requested.emit(app, self.destination.value())
        elif len(matches) == 1:
            self.move_requested.emit(matches[0], self.destination.value())

    def _move(self):
        if self.move_button.isEnabled():
            self.move_requested.emit(self._selected(), self.destination.value())
