"""Local dashboard controls. No user input, audio or project paths in diagnostics."""
from collections import deque
from time import monotonic, strftime

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from core.lyra_desktop import APPS
from gui.style import px_font
from gui.theme import C


def action_button(text, hint):
    b = QPushButton(text)
    b.setToolTip(hint)
    b.setAccessibleName(hint)
    b.setAutoDefault(False)
    b.setFont(px_font(11))
    b.setFixedHeight(28)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet(
        f"QPushButton {{ color:{C.TEXT}; background:{C.BAR_BG}; border:1px solid {C.BORDER_B};"
        " padding:2px 4px; border-radius:4px; }"
        f"QPushButton:focus, QPushButton:hover {{color:{C.PRI};border-color:{C.PRI};}}"
        f"QPushButton:disabled {{ color:{C.TEXT_DIM};border-color:{C.BORDER};}}")
    return b


def label(text, color, size):
    node = QLabel(text)
    node.setTextFormat(Qt.TextFormat.PlainText)
    node.setWordWrap(True)
    node.setFont(px_font(size))
    node.setStyleSheet(f"color:{color};background:transparent;")
    return node


class Actions(QWidget):
    """Use the spare space in Tasks, leaving running tasks and routines available."""

    def __init__(self, home):
        super().__init__()
        self.home = home
        self.last_call = ""
        self.events = deque(maxlen=12)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 1, 0, 3)
        body.setSpacing(6)
        self.heading = label("LOCAL ACTIONS", C.PRI, 10)
        body.addWidget(self.heading)
        grid = QGridLayout()
        grid.setSpacing(4)
        self.shortcuts = []
        for i, (name, target) in enumerate(zip(("Browser", "Terminal", "Files", "Editor"), APPS)):
            b = action_button(name, f"Open {target.name} locally without arguments")
            b.clicked.connect(lambda checked=False, app=target: home._local_action(app))
            grid.addWidget(b, i//2, i%2)
            self.shortcuts.append(b)
        body.addLayout(grid)
        self.workspaces = action_button("Workspaces", "Open, move or undo a window placement · /workspaces")
        body.addWidget(self.workspaces)
        self.hands_free = action_button("Hands-free apps · Off",
            "Allow clear spoken requests to open trusted apps during manual Live calls. Click to change.")
        self.hands_free.clicked.connect(home._toggle_hands_free)
        body.addWidget(self.hands_free)
        self.background = action_button("To tray · keep mic on",
            "Hide the dashboard while Live continues. Use the tray microphone to return or end.")
        self.background.hide()
        body.addWidget(self.background)
        self.project = action_button("Scan project", "Scan a linked project locally, or choose a folder")
        self.project.clicked.connect(home._project_shortcut)
        body.addWidget(self.project)
        self.status = label("", C.TEXT, 11)
        self.status.setAccessibleName("Last local action")
        body.addWidget(self.status)
        self.details = action_button("Activity", "Show this session’s local action and call diagnostics")
        self.details.clicked.connect(self.show_details)
        body.addWidget(self.details)

    def role(self, hades, linked):
        self.project.setVisible(hades)
        self.project.setText("Scan project" if linked else "Choose project…")
        self.status.setText("Try “open a terminal on workspace 2”." if not self.events else self.events[-1][1])

    def update_state(self, text):
        self.events.append((strftime("%H:%M:%S"), text))
        self.status.setText(text)
        self.status.setToolTip(text)

    @staticmethod
    def timing(call, elapsed):
        stats = call.playout.stats()
        wait = stats["first_write_ms"]
        wait = "No audio written" if wait is None else f"{wait} ms"
        return (
            f"{call.grant.role.name.title()}   ·   {elapsed//60}:{elapsed%60:02d}   ·   Gemini Live\n"
            f"Voice actions   {'On' if call.grant.voice_actions else 'Off'}\n"
            f"No transcript at turn end   {call.input_pending}   ·   Late matches   {call.late_matches}\n"
            f"Other speech or unmatched commands   {call.missed}\n"
            f"Hands-free launch requests   {call.direct_count}   ·   App tool requests   {call.tool_count}\n"
            f"Proposals   {call.proposals}   ·   Approved   {call.approved}\n"
            f"First audio packet to player write   {wait}\n"
            f"Estimated gaps   {stats['gap_count']}   ·   Longest   {stats['max_gap_ms']} ms\n"
            f"Longest feed delay   {stats['max_feed_delay_ms']} ms\n"
            f"Server interruptions   {call.remote_interrupts}   ·   Without recent speech   {call.unmatched}\n"
            f"Likely echo blocks   {call.duplex.echo_blocks}   ·   Noise blocks   {call.duplex.noise_blocks}\n"
            "These are app timings. Speaker output and network latency are not measured.")

    def call_summary(self, call, elapsed):
        self.last_call = self.timing(call, elapsed)
        stats = call.playout.stats()
        self.details.setText("Activity  ·  Last call")
        self.update_state(f"Call ended · Direct {call.direct_count} · Approved {call.approved}/{call.proposals} · Gaps {stats['gap_count']} (est.)")

    def show_details(self):
        rows = [f"{t}   {text}" for t, text in reversed(self.events)]
        call = self.home.call
        if call and call.grant:
            text = "Current call · snapshot\n" + self.timing(call, max(0, int(monotonic() - call.started)))
        else:
            text = self.last_call or "Call timing appears after a Live session."
        self.home._show_content("Activity", text + "\n\nLOCAL ACTIONS\n" +
                                ("\n".join(rows) or "No actions yet.") +
                                "\n\nThis session only. No audio or transcript is stored here.")
