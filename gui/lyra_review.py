"""Preview the exact Gemini prompt for one typed message or one Live call."""
import json
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                             QCheckBox, QPlainTextEdit, QListWidget, QListWidgetItem)
from core import lyra_context as context, lyra_transport as api
from gui.theme import C
from gui.style import hud_font


class Review(QDialog):
    def __init__(self,home,role,text):
        super().__init__(home)
        self.role,self.text,self.recent=role,text,home.recent
        self.digest=home.digest
        self.setWindowTitle(f"{role.name} · Review context")
        self.setStyleSheet(f"QDialog {{background:{C.BG}}} QLabel,QCheckBox {{color:{C.TEXT}}}"
                           f"QPlainTextEdit,QListWidget,QPushButton {{color:{C.TEXT};background:{C.BAR_BG};"
                           f"border:1px solid {C.BORDER};padding:6px}}"
                           f"QListWidget::item {{padding:4px}} QListWidget::item:selected {{color:{C.PRI};background:{C.BG}}}"
                           f"QListWidget::indicator:unchecked {{border:1px solid {C.TEXT_DIM};background:{C.BG}}}"
                           f"QListWidget::indicator:checked {{border:1px solid {C.PRI};background:{C.PRI}}}"
                           f"QPushButton:focus,QPushButton:hover {{border-color:{C.PRI}}}"
                           f"QPushButton:disabled {{color:{C.TEXT_DIM}}}")
        self.resize(650,594)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(18,18,18,18)
        heading=QLabel("ONE MESSAGE   /   "+api.TEXT if text else "ONE LIVE CALL   /   "+api.LIVE)
        heading.setFont(hud_font(13))
        heading.setStyleSheet(f"color:{C.PRI}")
        layout.addWidget(heading)
        scope="the text below" if text else "live microphone audio and the prompt below"
        note=QLabel(f"Gemini receives {scope}. Google may use free-tier content for training. "+
                    ("Selections apply to this message only." if text else
                     "Save fields to reuse checked name and preferences in both personas’ manual Live calls. "
                     "Notes and history are one-use only. Changes below are temporary until saved."))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.list=QListWidget()
        self.list.setAccessibleName("Local context candidates")
        layout.addWidget(self.list,2)
        self.notes=QCheckBox("Keep Gemini’s spoken replies as short text excerpts in RAM for review")
        self.notes.setVisible(not text)
        self.notes.setToolTip("Optional output transcription. No microphone transcript or audio saved. Excerpts can be inaccurate.")
        layout.addWidget(self.notes)
        self.direct=bool(not text and getattr(home,"_direct_apps",False) and api.hands_free_saved(self.digest))
        self.actions=QCheckBox("Voice actions · Gemini transcribes input. "+
                               ("Trusted app launches are hands-free." if self.direct else "Approve each action."))
        self.actions.setVisible(not text)
        if not text and getattr(home, "_voice_actions", None):
            self.actions.setChecked(home._voice_actions.isChecked())
        self.actions.setToolTip("One call only. Only a coding request you approve can be copied into the composer.")
        self.actions.toggled.connect(self.refresh)
        layout.addWidget(self.actions)
        self.examples=QLabel("Say “Run a terminal”, “Open a browser for me”, “Desktop, show system status” or "
                             "“Desktop, set voice volume to 40 percent” (0–75%, this call only)."
                             + (" Hades can scan a linked project or copy a spoken coding task to a draft."
                                if role.name=="HADES" else ""))
        self.examples.setWordWrap(True)
        layout.addWidget(self.examples)
        if not text:
            options=QHBoxLayout()
            self.save_fields=QPushButton("Save Live fields")
            self.forget_fields=QPushButton("Revoke saved sharing")
            for button in (self.save_fields,self.forget_fields):
                button.setAutoDefault(False)
                options.addWidget(button)
            self.save_fields.clicked.connect(self.persist)
            self.forget_fields.clicked.connect(self.revoke)
            layout.addLayout(options)
        self.count=QLabel()
        layout.addWidget(self.count)
        self.raw=QCheckBox("Show full request JSON")
        self.raw.toggled.connect(self.refresh)
        layout.addWidget(self.raw)
        self.preview=QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Exact outbound Gemini request body")
        layout.addWidget(self.preview,3)
        row=QHBoxLayout()
        layout.addLayout(row)
        self.clear=QPushButton("Clear recent context")
        self.clear.setToolTip("Clear both local session histories, up to six excerpts each. Keeps confirmed facts and the HUD log.")
        self.clear.clicked.connect(self.forget_recent)
        self.cancel=QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        self.submit=QPushButton("Send reviewed message" if text else "Start Live · mic on")
        self.submit.clicked.connect(self.accept)
        for button in (self.clear,self.cancel,self.submit):
            button.setAutoDefault(False)
            row.addWidget(button)
        self.cancel.setDefault(True)
        self.list.itemChanged.connect(self.refresh)
        self.notes.toggled.connect(self.refresh)
        self.populate()

    def persist(self):
        try:
            context.remember_live(self.digest,self.selected)
        except (OSError,ValueError):
            self.count.setText("Could not save. Select current name or preferences only, up to 12.")
            return
        count=len(self.selected)
        self.count.setText(f"Saved {count} field{'s' if count!=1 else ''} for manual Live calls. No call started.")
        self.forget_fields.setEnabled(True)

    def revoke(self):
        try:
            context.remember_live(self.digest,[])
        except OSError:
            self.count.setText("Could not revoke. Check permissions before using Live.")
            return
        self.populate()
        self.count.setText("Saved sharing revoked. No fields selected.")

    def forget_recent(self):
        self.recent.clear()
        self.populate()

    def populate(self):
        self.clear.setEnabled(bool(self.recent.items))
        approved=context.saved_live(self.digest) if not self.text else []
        self.items=self.candidates(approved)
        if not self.text:
            self.forget_fields.setEnabled(context.has_live_grant())
        self.list.blockSignals(True)
        self.list.clear()
        for entry in self.items:
            label=f"{entry.kind.title()} · {entry.label}   /   {' '.join(entry.text.split())[:105]}"
            if entry.kind in ("chat","voice reply") and entry.label!=self.role.name:
                label="Handoff · "+label
            row=QListWidgetItem(label)
            row.setCheckState(Qt.CheckState.Checked if entry in approved else Qt.CheckState.Unchecked)
            self.list.addItem(row)
        if not self.items:
            row=QListWidgetItem("No matching context. Add a fact in Memory or send as shown.")
            row.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(row)
        self.list.blockSignals(False)
        self.refresh()

    def refresh(self,*_):
        self.selected=[item for i,item in enumerate(self.items)
                       if self.list.item(i).checkState()==Qt.CheckState.Checked]
        self.context=context.encode(self.selected)
        length=len(self.context)
        self.count.setText(f"Gemini request   ·   {len(self.selected)} selected   ·   {length}/{context.LIMIT} context characters")
        self.submit.setEnabled(length<=context.LIMIT)
        if not self.text:
            self.save_fields.setEnabled(0<len(self.selected)<=12 and length<=context.LIMIT and
                all(f.kind in ("identity","preferences") and f.revision for f in self.selected))
            self.save_fields.setToolTip("Select only owner name and preferences to save. Uncheck one-use items first.")
        self.examples.setVisible(not self.text and self.actions.isChecked())
        payload=(api.chat_body(self.role,self.text,self.context) if self.text else
                 api.setup(self.role,self.context,self.notes.isChecked(),self.actions.isChecked(),self.direct and self.actions.isChecked()))
        if self.raw.isChecked():
            content=json.dumps(payload,indent=2,ensure_ascii=False)
        else:
            body=payload if self.text else payload["setup"]
            instructions=body["systemInstruction"]["parts"]
            message=body["contents"][0]["parts"] if self.text else []
            header="Message" if self.text else f"Live audio · {self.role.voice}"
            if not self.text and self.actions.isChecked():
                header+=" · input transcription on · "+("hands-free apps" if self.direct else "approval required")
            parts=[header,self.text] if self.text else [header]
            if self.context:
                parts.append((message or instructions)[0 if self.text else 1]["text"])
            parts.extend(["Assistant instructions",instructions[0]["text"]])
            content="\n\n".join(parts)
        self.preview.setPlainText(content)

    def candidates(self,approved):
        pool=self.recent.candidates(self.text,self.role)
        return (approved+[entry for entry in pool if entry not in approved])[:64]

    def current(self):
        available=self.candidates(context.saved_live(self.digest) if not self.text else [])
        return self.submit.isEnabled() and all(item in available for item in self.selected)
