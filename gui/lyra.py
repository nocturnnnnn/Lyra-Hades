"""Lyra/Hades HUD. Only explicit text and audio sessions have a network path."""
from gui.lyra_workers import bridge
from pathlib import Path
from time import monotonic
from PyQt6.QtCore import Qt,QEvent,QTimer
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,
                             QCheckBox,QLineEdit,QMessageBox,QComboBox,QWidget)
from gui.window import MainWindow
from gui.theme import C
from gui.style import hud_font
from gui.widgets import IconButton
from gui.lyra_review import Review
from gui.lyra_volume import VoiceVolume
from gui.lyra_actions import Actions, action_button
from gui.lyra_preview import VoicePreview
from core import lyra_context as context
from gui.lyra_call import Call,choose_devices
from gui.lyra_wake import Wake
from core import lyra_startup, hades_routes, hades_workspace as workspace, lyra_desktop as desktop
from memory import config_manager
from core.personas import persona, HADES
from memory.config_manager import live_persona
from core import lyra_transport as api


class Setup(QDialog):

    def __init__(self,home):
        super().__init__(home)
        self.role=live_persona(home._assistant_name)
        self.grant=None
        self.pins={}
        self.busy=False
        self.setWindowTitle("Gemini · connection and privacy")
        self.setMinimumWidth(550)
        self.setStyleSheet(f"QDialog {{background:{C.BG}}} QLabel,QCheckBox {{color:{C.TEXT}}}"
                           f"QPushButton,QLineEdit {{color:{C.TEXT};background:{C.BAR_BG};"
                           f"border:1px solid {C.BORDER};padding:8px}}"
                           f"QPushButton:hover,QLineEdit:focus {{border-color:{C.PRI}}}"
                           f"QPushButton:disabled {{color:{C.TEXT_DIM}}}")
        box=QVBoxLayout(self)
        box.setContentsMargins(22,20,22,20)
        box.setSpacing(11)
        def note(text):
            item=QLabel(text)
            item.setTextFormat(Qt.TextFormat.PlainText)
            item.setWordWrap(True)
            box.addWidget(item)
            return item
        def row(*items):
            line=QHBoxLayout()
            for b in items:
                b.setAutoDefault(False)
                line.addWidget(b)
            box.addLayout(line)
        title=note(f"{self.role.name}   /   {self.role.voice}       MIC OFF")
        title.setFont(hud_font(14))
        title.setStyleSheet(f"color:{C.PRI}")
        note("01   Shared desktop keyring · Lyra and Hades")
        self.entry=QLineEdit()
        self.entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.entry.setPlaceholderText("Enter a Gemini API key privately")
        self.entry.setMaxLength(512)
        box.addWidget(self.entry)
        self.save=QPushButton("Save key")
        self.reuse=QPushButton("Use previous Lyra key")
        self.delete=QPushButton("Delete local key")
        row(self.save,self.reuse,self.delete)
        self.test=QPushButton("Test connection · model metadata only")
        row(self.test)
        self.status=note("Checking local keyring…")
        note("02   One-time review · Live calls last up to 15 minutes\n"
             "Gemini chat sends each typed message to "+api.TEXT+". Live sends microphone "
             "audio to "+api.LIVE+". Both include role instructions. Google may use free-tier "
             "content for training. Only reviewed fields can recur on manual Live calls. "
             "Review Context manages sharing. No automatic history, files, screen or tools. "
             "Use headphones to reduce echo. F4 ends a call. Esc interrupts speech.")
        note("In Google AI Studio → API keys, check this key’s project. Use only a project "
             "with Free tier and billing disabled. The model check cannot verify billing. "
             "Reset with /off if billing changes. No paid fallback.")
        self.free=QCheckBox("I verified Free tier and disabled billing for this key’s project")
        box.addWidget(self.free)
        self.text=QPushButton("Remember for chat + Live")
        self.live=QPushButton("Revoke access")
        row(self.text,self.live)
        self.off=QPushButton("Close")
        row(self.off)
        self.off.clicked.connect(self.reject)
        self.job=None
        self.finished.connect(self.cancel_job)
        self.text.clicked.connect(lambda:self.allow(api.TEXT))
        self.live.clicked.connect(self.revoke)
        self.free.toggled.connect(self.refresh)
        self.entry.textChanged.connect(self.refresh)
        for b,op in [(self.save,"save"),(self.reuse,"reuse"),(self.delete,"delete"),(self.test,"test")]:
            b.clicked.connect(lambda _,op=op:self.run(op))
        self.saved=False
        self.run("status")

    def cancel_job(self,*_):
        if self.job:
            self.job.cancel()
            self.job=None

    def refresh(self,*_):
        self.save.setEnabled(not self.busy and bool(self.entry.text().strip()))
        self.test.setEnabled(not self.busy and self.saved and not self.entry.text())
        self.delete.setEnabled(not self.busy and self.saved)
        self.reuse.setEnabled(not self.busy)
        self.entry.setEnabled(not self.busy)
        self.free.setEnabled(not self.busy and bool(self.pins))
        ok=self.free.isChecked() and not self.busy and not self.entry.text()
        self.text.setEnabled(ok and bool(self.pins.get(api.TEXT)) and self.pins.get(api.TEXT)==self.pins.get(api.LIVE))
        self.live.setEnabled(not self.busy and api.reviewed() is not None)

    def run(self,op):
        if self.busy:
            return
        if op in ("reuse","delete") or (op=="save" and self.saved):
            question={"reuse":"Copy the previous Lyra key into this fork’s keyring item? This replaces any current fork key.",
                      "save":"Replace this fork’s shared key?","delete":"Remove only this fork’s local key?"}[op]
            if QMessageBox.question(self,"Desktop keyring",question,QMessageBox.StandardButton.Yes |
                                    QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
                return
        if op in ("save","delete","reuse"):
            try:
                api.remember(None)
            except OSError:
                self.status.setText("Cannot reset consent. Check config permissions.")
                return
        value=self.entry.text().strip() if op=="save" else ""
        self.entry.clear()
        self.busy=True
        self.pins={}
        self.free.setChecked(False)
        self.refresh()
        self.status.setText("Checking…" if op in ("status","test") else "Updating keyring…")
        def work(box):
            data=None
            try:
                if op=="test":
                    data={}
                    lines=[]
                    for label,m in (("Chat",api.TEXT),("Live",api.LIVE)):
                        if box.stop.is_set():
                            return
                        try:
                            data[m]=api.verify(m)
                            lines.append(label+" · available")
                        except api.Problem as e:
                            lines.append(label+" · "+str(e))
                    message="\n".join(lines)
                else:
                    if op in ("save","reuse"):
                        key=api.vault("lookup",previous=True) if op=="reuse" else value
                        if not key.isascii() or not key.isprintable() or len(key)<12 or " " in key:
                            raise api.Problem("Enter one API key without spaces.")
                        data=api.vault("save",key)
                    else:
                        data=api.vault(op)
                    message="Key saved · select Test connection" if data else "Save a key or choose the previous Lyra key."
            except api.Problem as e:
                message=str(e)
            except Exception:
                message="Connection check failed. Check the network or desktop keyring."
            box.post(op,data,message)
        self.job=bridge().submit("Setup",work,self.finish)

    def finish(self,op,data,message):
        self.busy=False
        if op=="test":
            self.pins=data or {}
        elif data is not None:
            self.saved=bool(data)
        if op=="status" and self.saved and api.reviewed():
            message="Chat + Live configured · microphone starts only from the dashboard."
        self.status.setText(message)
        self.save.setText("Replace key" if self.saved else "Save key")
        self.refresh()

    def revoke(self):
        try:
            api.remember(None)
        except OSError:
            self.status.setText("Cannot reset consent. Check config permissions.")
            return
        self.pins={}
        self.free.setChecked(False)
        self.status.setText("Access revoked. Key retained. Test again to re-enable.")
        self.refresh()

    def allow(self,model):
        digest=self.pins.get(api.TEXT)
        if (not digest or digest!=self.pins.get(api.LIVE) or not self.free.isChecked()
                or self.busy or self.entry.text()):
            return
        try:
            api.remember(digest)
        except OSError:
            self.status.setText("Could not save consent. Check config permissions.")
            return
        self.grant=api.Grant(digest,api.TEXT,self.role,monotonic()+900,True)
        self.accept()


class Hud(MainWindow):

    def __init__(self,face):
        self.call=self.chat=None
        self.pending=False
        self.recent=context.Recent()
        self.question=""
        super().__init__(face)
        self.chat_job=None
        self._drop_zone.setEnabled(False)
        self._drop_zone.setAcceptDrops(False)
        self._file_hint.setText("Local · F4 for Gemini chat or voice")
        self._input.setPlaceholderText("Ask a question…")
        self._drop_zone.hide()
        self._drop_zone._anim_tmr.stop()
        self._context_btn=IconButton("chip",36,"REVIEW CONTEXT   /   LIVE")
        self._draft_link=None
        self._input.textChanged.connect(self._context_label)
        self._context_btn.setAccessibleName("Review context")
        self._context_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._context_btn.setToolTip("Review context. With an empty draft, review voice actions before starting Live.")
        self._context_btn.clicked.connect(self._review_context)
        self._code_btn=IconButton("chip",36,"CODE")
        self._code_btn.setAccessibleName("Hades Code and reasoning")
        self._code_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._code_btn.setToolTip("Link a project folder, find source and review changes · /code")
        self._code_btn.setFixedWidth(87)
        self._code_btn.clicked.connect(self._open_code)
        row=QHBoxLayout()
        row.addWidget(self._context_btn,1)
        row.addWidget(self._code_btn)
        self._cmd_panel.body.insertLayout(0,row)
        self._code_setup=QPushButton("HADES CODE  /  KEYS")
        self._code_setup.setStyleSheet(self._BTN_DIM)
        self._code_setup.setFixedHeight(30)
        self._code_setup.clicked.connect(self._open_code)
        self._quick_drawer.body.insertWidget(1,self._code_setup)
        self._window_checks={}
        self._project_job=None
        self._project_focus=None
        self._direct_apps=False
        self.local_actions=Actions(self)
        from gui.lyra_background import Background
        self.background=Background(self)
        from gui.lyra_space_control import WorkspaceControl
        self._recent_app=None
        self.spaces=WorkspaceControl(self)
        self.local_actions.workspaces.clicked.connect(self.spaces.open)
        self._tasks_stack.widget(0).widget().layout().insertWidget(0,self.local_actions)
        self._tasks_empty.hide()
        self._routines_empty.setText("No routines in this session. Use Tasks for local actions.")
        self._action_scope=False
        self._voice_options=QWidget()
        opts=QHBoxLayout(self._voice_options)
        opts.setContentsMargins(0,0,0,0)
        self._voice_actions=QCheckBox("Voice actions")
        self._remember_actions=action_button("Remember","Remember or forget input transcription for manual Live calls")
        self._remember_actions.clicked.connect(self._save_action_preference)
        opts.addWidget(self._voice_actions,1)
        opts.addWidget(self._remember_actions)
        self._voice_actions.setToolTip("Gemini transcribes this call. Try “open a browser for me”. "
                                       "Trusted apps follow Hands-free apps in Tasks. Other actions need approval.")
        self._voice_actions.setStyleSheet("QCheckBox {color:"+C.TEXT+";padding:2px;}"
            "QCheckBox::indicator:unchecked {border:1px solid "+C.TEXT_DIM+";background:"+C.BG+";}"
            "QCheckBox::indicator:checked {border:1px solid "+C.TEXT+";background:"+C.TEXT+";}")
        self._voice_actions.toggled.connect(self._action_hint)
        self._cmd_panel.body.insertWidget(1,self._voice_options)
        self._engine=QComboBox()
        self._engine.setAccessibleName("Text model for both assistants")
        self._engine.setToolTip("Text only. F4 always uses Gemini Live. GLM needs a separate review per message.")
        self._engine.addItem("Chat  ·  Gemini 3.1 Flash-Lite",api.TEXT)
        self._engine.addItem("Chat  ·  OpenRouter GLM Free",hades_routes.GLM.model)
        self._engine.setFixedHeight(30)
        self._engine.setStyleSheet(f"QComboBox,QAbstractItemView {{background:{C.BAR_BG};color:{C.TEXT};"
                                   f"border:1px solid {C.BORDER_B};padding:3px;selection-background-color:{C.PRI_DIM}}}")
        if config_manager.load_api_keys().get("text_engine")==hades_routes.GLM.model:
            self._engine.setCurrentIndex(1)
        self._engine.currentIndexChanged.connect(self.engine_changed)
        self._quick_drawer.body.insertWidget(1,self._engine)
        self.retry=None
        self._recovery=QWidget()
        options=QHBoxLayout(self._recovery)
        options.setContentsMargins(0,0,0,0)
        self._reconnect=QPushButton("Reconnect · mic on")
        self._reconnect.setToolTip("Fresh session with remaining time. No replay, saved context or voice actions.")
        self._text_mode=QPushButton("GLM Free · text")
        self._text_mode.setToolTip("Select OpenRouter for both assistants. Requires a separate key and review per message. No call data sent.")
        for button,slot in ((self._reconnect,self.reconnect),(self._text_mode,self.use_text)):
            button.setStyleSheet(self._BTN_DIM)
            button.setFixedHeight(30)
            button.clicked.connect(slot)
            options.addWidget(button)
        self._recovery.hide()
        self._cmd_panel.body.insertWidget(1,self._recovery)
        self._context_label()
        self._voice_control=VoiceVolume(self._assistant_name,self._cmd_panel)
        self._voice_control.save_failed.connect(lambda:self._log.append_log(
            "SYS: Voice volume changed for this session. Could not save the setting."))
        self._cmd_panel.body.addWidget(self._voice_control)
        self._preview=VoicePreview(self)
        self._mute_btn.setToolTip("Gemini setup / end call · F4")
        self.hud._tmr.setInterval(40)
        self.restore_access()
        self._refresh_wake_btns()
        self._brief_btn.setText("GEMINI CHAT + LIVE")
        self._ptt_btn.setText("AUDIO DEVICES")
        self._ptt_btn.setToolTip("Select PipeWire microphone and speaker")
        self._autostart_btn.setToolTip("Open Lyra-Hades at desktop login with the microphone off")
        self._expiry=QTimer(self)
        self._expiry.timeout.connect(self.expire)
        self._expiry.start(1000)

    @property
    def voice_volume(self):
        return self._voice_control.value

    def expire(self):
        if self.retry and monotonic()+3>=self.retry[0]:
            self.retry=None
            self._reconnect.hide()
            self._file_hint.setText("Reconnect window expired · mic off. F4 starts a fresh call.")
        if not self.pending and self.chat and monotonic()>=self.chat.expires:
            self.chat=None
        try:
            temp=next(int((chip/"temp1_input").read_text()) for chip in Path("/sys/class/hwmon").glob("hwmon*")
                      if (chip/"name").read_text().strip()=="k10temp")
        except (OSError,ValueError,StopIteration):
            temp=85000
        timer=self.hud._tmr
        handle=self.windowHandle()
        if not self.isVisible() or self.isMinimized() or (handle and not handle.isExposed()):
            timer.stop()
            return
        from gui.look import LOOK
        from gui.lyra_motion import _reduced_motion
        if temp>=85000:
            interval=250
        elif not self.isActiveWindow() or temp>=79000:
            interval=100
        elif self.call or self.pending or LOOK.motion<1 or _reduced_motion() or self.hud.hud_style=="face":
            interval=33
        else:
            screen=self.screen()
            hz=screen.refreshRate() if screen else 60.
            interval=round(1000/min(60.,max(35.,hz or 60.)))
        if timer.interval()!=interval:
            timer.setInterval(interval)
        if not timer.isActive():
            timer.start()

    def _check_config(self):
        return True

    def _warm_wake_state(self):
        pass

    def _refresh_wake_btns(self):
        active=isinstance(self.call,Wake)
        self._wake_btn.setText("STOP WAKE · F4" if active else "HEY JARVIS · OFF")
        self._wake_btn.setToolTip("Local wake word · Hey Jarvis only. F4 starts Live without a wake word.")
        self._wake_btn.setEnabled(active or not self.call)
        self._wake_sleep_btn.hide()

    def _toggle_wake_word(self):
        self._preview.stop()
        if isinstance(self.call,Wake):
            self.call.end()
            return
        if self.call or self.pending:
            self._log.append_log("SYS: Finish the current request before arming wake detection.")
            return
        self._close_controls()
        box=QMessageBox(self)
        box.setWindowTitle("Local wake word")
        box.setText("Listen for “Hey Jarvis” once?")
        box.setInformativeText(
            "This turns on the microphone for up to 15 minutes. Detection runs on this device. "
            "No recording is saved. F4, Esc, hiding, locking or switching personas stops it. "
            "Use F4 directly for Lyra or Hades. Their names are not trained wake words.")
        opt=QCheckBox("After detection, start one Gemini Live call")
        opt.setEnabled(bool(self.digest))
        box.setCheckBox(opt)
        box.setInformativeText(box.informativeText()+"\n\nBy default the phrase only wakes the dashboard. "
            "With the call option, microphone audio after detection goes to Google, even on a false match. "
            "Google may use free-tier content for training. No saved context is included.")
        box.addButton(QMessageBox.StandardButton.Cancel)
        allow=box.addButton("Listen once",QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        start=bool(self.digest and opt.isChecked())
        approved=box.clickedButton() is allow
        box.deleteLater()
        if approved and not self.call and not self.pending:
            self._persona_fade.finish()
            self.call=Wake(self,start)
            self.expire()
            self.call.start()

    def _check_autostart(self):
        try:
            return lyra_startup.enabled()
        except OSError:
            return None

    def _update_autostart_btn(self,enabled):
        super()._update_autostart_btn(bool(enabled))
        if enabled is None:
            self._autostart_btn.setText("AUTO-START: CHECK ENTRY")

    def _toggle_drawer(self,checked):
        if checked:
            self._update_autostart_btn(self._check_autostart())
        super()._toggle_drawer(checked)

    def _toggle_autostart(self):
        before=self._check_autostart()
        if before is None:
            self._log.append_log("SYS: Check permissions or a conflicting lyra-hades.desktop startup entry.")
            return
        question=("Remove the Lyra-Hades login entry?" if before else
                  "Create a personal login entry for this checkout? The dashboard will open with the microphone and wake detection off.")
        if QMessageBox.question(self,"Desktop login",question,QMessageBox.StandardButton.Yes |
                                QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        try:
            lyra_startup.set_enabled(not before)
            if lyra_startup.enabled()==before:
                raise OSError
            self._log.append_log("SYS: Login startup "+("disabled." if before else "enabled · microphone stays off."))
        except OSError:
            self._log.append_log("SYS: Could not verify the login entry. Check your personal autostart folder.")
        self._update_autostart_btn(self._check_autostart())

    def restore_access(self):
        previous=getattr(self,"digest",None)
        self.digest=api.reviewed()
        if previous!=self.digest:
            self.recent.clear()
        self._action_scope=api.actions_saved(self.digest)
        self._direct_apps=api.hands_free_saved(self.digest)
        self._voice_actions.setChecked(self._action_scope)
        self.ready_hint()

    def _refresh_tasks(self):
        super()._refresh_tasks()
        if hasattr(self,"local_actions"):
            self._tasks_empty.hide()

    def _toggle_hands_free(self):
        enable=not self._direct_apps
        digest=self.digest
        if enable:
            if self.call or self.pending or not digest:
                self.local_actions.update_state("Set up Gemini and finish Live before enabling.")
                return
            names=", ".join(a.name for a in desktop.REGISTERED)
            decision=QMessageBox.question(self,"Hands-free app launches",
                "Let Lyra and Hades open or move these apps to numbered workspaces without a click when Voice actions is on?\n\n"
                +names+"\n\nDirect spoken requests only, with no arguments. Anyone within "
                "mic range could trigger them. Gemini transcribes speech. No files, commands or "
                "results are sent by the launcher. Wake and reconnect are excluded. "
                "Use this button to turn it off at any time.",
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if (decision!=QMessageBox.StandardButton.Yes or self.call or self.pending
                    or digest!=self.digest):
                return
        else:
            self._direct_apps=False
            if self.call:
                self.call.cancel_review()
                self._cancel_placement(self.call)
            self._sync_action_controls()
        try:
            api.save_hands_free(digest,enable)
            if api.hands_free_saved(digest)!=enable:
                raise OSError
        except (OSError,ValueError,api.Problem):
            self.local_actions.update_state("Hands-free off this session. Could not save. Check setup.")
            return
        self._direct_apps=enable
        self._sync_action_controls()
        self.local_actions.update_state("Hands-free ready with Voice actions enabled." if enable else
                                        "Hands-free off. Spoken launches need approval.")
        if self.call and not enable:
            self._file_hint.setText("Hands-free off · approval required · F4 ends Live")

    def _save_action_preference(self):
        if self.call or self.pending or not self.digest:
            return
        enable=not self._action_scope
        digest=self.digest
        if enable:
            ask=QMessageBox.question(self,"Remember voice actions?",
                "Use Gemini input transcription for future manual calls with Lyra and Hades? "
                "Google receives live audio and may use free-tier data for training. "
                "App launches follow Hands-free apps in Tasks. Other actions need approval. No mic starts now. "
                "This excludes reconnects and wake calls. Use Forget to revoke.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ask!=QMessageBox.StandardButton.Yes or self.call or self.pending or digest!=self.digest:
                return
        try:
            api.save_actions(digest,enable)
        except (OSError,ValueError,api.Problem):
            self._file_hint.setText("Could not change the saved preference. Check setup and permissions.")
            return
        self._action_scope=enable
        if not enable:
            self._direct_apps=False
        self._voice_actions.setChecked(enable)
        self._action_hint(enable)
        self.local_actions.update_state("Voice actions saved for manual calls." if enable else "Saved voice actions removed.")

    def _sync_action_controls(self):
        self._voice_options.setVisible(not self.call)
        direct=self.local_actions.hands_free
        direct.setText("Hands-free apps · "+("On" if self._direct_apps else "Off"))
        direct.setEnabled(self._direct_apps or bool(self.digest and not self.call and not self.pending))
        self._remember_actions.setText("Forget" if self._action_scope else "Remember")
        self._remember_actions.setEnabled(bool(self.digest) and (self._action_scope or self._voice_actions.isChecked()))
        self._voice_actions.setText("Voice actions · saved" if self._action_scope and self._voice_actions.isChecked()
                                    else "Voice actions · on" if self._voice_actions.isChecked() else "Voice actions · off")

    def engine_changed(self):
        try:
            config_manager.update_config(text_engine=self._engine.currentData())
        except OSError:
            self._log.append_log("SYS: Text model changed for this run only.")
        if not self.call and not self.pending:
            self.ready_hint()
        self._context_label()

    def _refresh_identity_rows(self):
        super()._refresh_identity_rows()
        if hasattr(self,"_engine") and hasattr(self,"digest"):
            self._engine_status("GEMINI LIVE" if self.call and not isinstance(self.call,Wake)
                                else self._selected_label())

    def _selected_label(self):
        if self._engine.currentData()==hades_routes.GLM.model:
            return "GLM FREE"
        return "FLASH-LITE" if self.digest else "LOCAL"

    def _engine_status(self, label):
        self._engine_label=label
        self._row_engine.set_value(label)
        self._refresh_status_strip()

    def live_failure(self,failure,call):
        self.retry=None
        retryable=failure.kind in ("network","server","closed")
        if retryable and not call.reconnected and call.expires>monotonic()+3:
            self.retry=(call.expires,call.grant.digest,call.grant.role.name)
        self._reconnect.setVisible(bool(self.retry))
        self._recovery.show()
        self._file_hint.setText(str(failure)+" Mic off. GLM Free is text only.")

    def reconnect(self):
        retry,self.retry=self.retry,None
        self._recovery.hide()
        if not retry or self.call or self.pending:
            return
        expires,digest,name=retry
        if (monotonic()+3>=expires or digest!=self.digest or api.reviewed()!=digest
                or name!=self._assistant_name or not self.isVisible() or self.isMinimized()):
            self._file_hint.setText("Session expired or changed. Start a new call manually.")
            return
        self._start_live(extra="",retry_until=expires)

    def use_text(self):
        if self.call or self.pending:
            return
        self._engine.setCurrentIndex(self._engine.findData(hades_routes.GLM.model))
        self.ready_hint()
        self._file_hint.setText("GLM Free · text only · mic off. Key in Hades Code. No call data sent.")
        self._input.setFocus()

    def _action_hint(self, checked):
        self._sync_action_controls()
        if self.call or self.pending:
            return
        if checked:
            self._file_hint.setText("Gemini transcribes the next call. "+(
                "Direct app launches on." if self._direct_apps else "Approve actions on screen."))
        else:
            self._file_hint.setText("Voice actions off for the next call. Typed commands still work.")

    def ready_hint(self):
        self._sync_action_controls()
        self.retry=None
        self._recovery.hide()
        configured=bool(self.digest)
        self._engine.setEnabled(True)
        alternate=self._engine.currentData()==hades_routes.GLM.model
        self._engine_status(self._selected_label())
        count=len(context.saved_live(self.digest)) if configured else 0
        live=f"F4 · Live with {count} saved fields" if count else "F4 · Live"
        info="GLM 5.3 Free · review each send" if alternate else "Gemini 3.1 Flash-Lite" if configured else "Local"
        self._file_hint.setText(info+" · mic off · "+(live if configured else "F4 · Gemini setup"))
        self._mute_btn.set_look("mic_off","START LIVE" if configured else "SETUP","PRI")
        self._mute_btn.setToolTip("Start or end Gemini Live · F4" if configured else "Set up Gemini · F4")

    def _disconnect_button(self):
        self.disconnect_ai()
        self.recent.clear()
        self.digest=None
        self._action_scope=self._direct_apps=False
        self._voice_actions.setChecked(False)
        self.ready_hint()
        try:
            api.remember(None)
        except OSError:
            self._log.append_log("SYS: Disconnected for this run. Could not reset saved settings.")
            return
        self._close_setup()
        self._log.append_log("SYS: Gemini disconnected. GLM still requires review before sending.")

    def disconnect_ai(self):
        self._project_focus=None
        self._cancel_project()
        self._voice_actions.setChecked(self._action_scope)
        self._preview.stop()
        if self.call:
            self.call.end()
        if self.chat_job:
            self.chat_job.cancel()
            self.chat_job=None
        self.pending=False
        self.chat=None
        self.question=""
        self._file_hint.setText("Local · F4 for Gemini chat or voice")

    def _open_providers(self):
        self.disconnect_ai()
        self._close_setup()
        self._close_controls()
        dlg=Setup(self)
        dlg.exec()
        dlg.cancel_job()
        dlg.entry.clear()
        dlg.deleteLater()
        self.restore_access()

    _show_setup=_toggle_brief=_open_providers

    def _toggle_mute(self):
        if self.call:
            self.call.end("You ended the call." if not isinstance(self.call,Wake) else "Wake stopped.")
        elif self.pending:
            self._log.append_log("SYS: Wait for the chat reply before starting Live.")
        elif not self.digest:
            self._open_providers()
        else:
            self._start_live(voice_actions=self._voice_actions.isChecked())

    def _start_live(self,extra=None,voice_notes=False,*,retry_until=None,voice_actions=False,from_wake=False):
        self._preview.stop()
        self._persona_fade.finish()
        if extra is None:
            extra=context.encode(context.saved_live(self.digest))
        self.retry=None
        self._recovery.hide()
        self._engine.setEnabled(False)
        self._engine_status("GEMINI LIVE")
        grant=api.Grant(self.digest,api.LIVE,live_persona(self._assistant_name),
                        retry_until if retry_until is not None else monotonic()+900,True,extra,voice_notes,
                        bool(voice_actions and retry_until is None),
                        bool(voice_actions and retry_until is None and self._direct_apps
                             and api.hands_free_saved(self.digest)))
        self.call=Call(self,grant)
        self.call.manual=not from_wake and retry_until is None
        self._voice_actions.setChecked(self._action_scope)
        self._sync_action_controls()
        self.local_actions.details.setText("Activity  ·  This call")
        self.local_actions.update_state("Live · trusted app launches on." if grant.hands_free else
                                  "Live · actions by approval." if grant.voice_actions else
                                  "Live · voice actions off. Type a command or enable before F4.")
        self.call.reconnected=retry_until is not None
        self.expire()
        action="Reconnecting · new session" if retry_until else "Connecting to Gemini Live"
        self._file_hint.setText(action+" · mic off · F4 cancels")
        self._mute_btn.set_look("mic_off","CANCEL","MUTED_C")
        self.call.start()

    def _do_interrupt(self):
        if self._preview.panel is not None:
            self._preview.stop()
        elif self.call:
            self.call.interrupt()
        elif self.spaces.job:
            self._cancel_placement()
        elif self._project_job:
            self._cancel_project()
        elif self.pending:
            self.disconnect_ai()
            self.ready_hint()

    def _open_customize(self):
        super()._open_customize()
        overlay=self._customize_overlay
        self._preview.attach(overlay)
        overlay._name_input.setReadOnly(True)
        overlay._name_input.setToolTip("Select Lyra or Hades using the top-left name")

    def _apply_name_update(self,name,user_name,ui_color="",voice=""):
        role=live_persona(name)
        if role.name != persona(self._assistant_name).name:
            self.disconnect_ai()
            self._log.restore_turns(self.recent.by_role[role.name])
            self._content_display.clear()
            self._content_title_lbl.setText(role.name)
        super()._apply_name_update(role.name,user_name,ui_color or role.accent,role.voice)
        self._voice_control.select(role.name)
        self._context_label()
        if not self.call and not self.pending:
            self.ready_hint()

    def _toggle_persona(self):
        if self._customize_overlay and self._customize_overlay.isVisible():
            self._customize_overlay._cancel()
        if self.call:
            self.call.end()
        self.expire()
        self.spaces.close_panel()
        self._cancel_placement()
        super()._toggle_persona()

    def _open_audio_devices(self):
        if not self.call:
            self._close_setup()
            self._close_controls()
            choose_devices(self)
        else:
            self._log.append_log("SYS: End the call before changing audio devices.")

    _toggle_ptt=_open_audio_devices

    def _restricted(self,*args):
        self._log.append_log("SYS: System changes require a reviewed local action. Nothing executed.")

    _create_desktop_shortcut=_open_remote=_set_unlock_pin=_restricted
    _toggle_routine=_tap_wake_manual=_focus_app=_on_file_selected=_restricted

    def _open_local_actions(self):
        self._local_action("/desktop")

    @staticmethod
    def _launch_targets(target):
        apps=(target,) if isinstance(target,desktop.App) else target
        if (type(apps) is tuple and 1<=len(apps)<=desktop.MAX_LAUNCHES and
                all(any(a is known for known in desktop.REGISTERED) for a in apps)
                and len(set(apps))==len(apps)):
            return apps
        return ()

    def _local_action(self,target):
        from gui import lyra_desktop as panel
        if self.pending or (self.call and not self._launch_targets(target)):
            self._log.append_log("SYS: Finish the active request before using local actions.")
            return
        if target=="/gpu":
            from gui.metrics import _metrics
            self._show_content("GPU — Local",_metrics.snapshot()["gpu_details"])
            return
        if target=="unsupported":
            self.local_actions.update_state("No action taken. Try “open a terminal” or /desktop.")
            self._log.append_log("SYS: No action taken or sent. Use /desktop for allowed apps and home files.")
            return
        if target in ("/desktop","/apps","/files"):
            self._close_setup()
            dialog=panel.Desktop(self,browse=target=="/files")
            try:
                if not dialog.exec() or not dialog.app_choice:
                    return
                target=dialog.app_choice
            finally:
                dialog.deleteLater()
        if self.pending or not self.isVisible() or self.isMinimized():
            self._log.append_log("SYS: No app started. Wait for the current task.")
            return
        self._launch_apps(self._launch_targets(target))

    def _cancel_placement(self, call=None):
        self.spaces.cancel(call)

    def _place(self,request,recent=None,call=None):
        self.spaces.request(request,recent,call)

    def _launch_apps(self,targets):
        background=self.call and self.background.active(self.call)
        if ((not background and (not self.isVisible() or self.isMinimized()))
                or not self._launch_targets(targets)):
            return
        if len(targets)>1:
            try:
                for target in targets:
                    desktop.launch_path(target)
            except (api.Problem,OSError):
                message=f"Cannot verify {target.name}. No apps started."
                self.local_actions.update_state(message)
                self._log.append_log("SYS: "+message)
                return
        self._recent_app=None
        for target in targets:
            self._launch_app(target)
        if len(targets)>1:
            self._recent_app=None

    @property
    def desktop_job(self):
        return next(iter(self._window_checks.values()),None)

    def _launch_app(self,target):
        from gui import lyra_desktop as panel
        if target in self._window_checks:
            self.local_actions.update_state(f"Already checking {target.name}.")
            self._log.append_log(f"SYS: Already checking the {target.name} window.")
            return
        try:
            pid=panel.launch(target)
        except (api.Problem,OSError) as error:
            self.local_actions.update_state(f"{target.name} unavailable. Check installation.")
            self._log.append_log("SYS: "+(str(error) if isinstance(error,api.Problem) else "App unavailable."))
            return
        from core.lyra_spaces import Recent
        self._recent_app=Recent(target,pid,monotonic())
        self.local_actions.update_state(f"{target.name} · checking window…")
        self._log.append_log(f"SYS: {target.name} · process started. Checking window…")
        if not self.call:
            self._file_hint.setText(f"Checking {target.name} window…")
        def check(box):
            panel.verify_window(panel.WindowCheck(box,target),target,pid)
        self._window_checks[target]=bridge().submit("Window",check,self._window_result)

    def _window_result(self,target,message,pin=None):
        self._window_checks.pop(target,None)
        recent=self._recent_app
        if pin and recent and recent.app is target and recent.pid==pin.pid and not recent.window:
            from dataclasses import replace
            self._recent_app=replace(recent,window=pin)
        self.background.result(message)
        self.local_actions.update_state(message)
        self._log.append_log("SYS: "+message)
        if not self.call and not self.pending:
            self._file_hint.setText(message)

    def showEvent(self,event):
        super().showEvent(event)
        if hasattr(self,"_expiry"):
            self._expiry.start()
            for timer in (self._metric_tmr,self._tasks_tmr,self._clock_tmr):
                timer.start()
            self.background.shown()
            QTimer.singleShot(0,self.expire)

    def changeEvent(self,event):
        super().changeEvent(event)
        if not hasattr(self,"_expiry"):
            return
        if event.type()==QEvent.Type.WindowStateChange and self.isMinimized():
            self._cancel_project()
            self._preview.stop()
            if self.call:
                if not self.background.active(self.call):
                    self.call.end()
                elif self.call.review:
                    self.call.review.dismiss("dashboard minimized")
            self.hud._tmr.stop()
        elif event.type() in (QEvent.Type.WindowStateChange,QEvent.Type.ActivationChange):
            self.expire()

    def hideEvent(self,event):
        self._cancel_project()
        self.hud._tmr.stop()
        self._expiry.stop()
        for timer in (self._metric_tmr,self._tasks_tmr,self._clock_tmr):
            timer.stop()
        self.spaces.close_panel()
        if self.call and self.call.review:
            self.call.review.dismiss("dashboard hidden")
        if self.call and not ((self.background.parked or self.isMinimized() or event.spontaneous())
                              and self.background.active(self.call)):
            self.call.end()
        super().hideEvent(event)

    def closeEvent(self,event):
        self.spaces.close_panel()
        self._cancel_placement()
        self.background.shutdown()
        self._voice_control.flush()
        for job in self._window_checks.values():
            job.cancel()
        self._window_checks.clear()
        self.disconnect_ai()
        self._persona_fade.finish()
        super().closeEvent(event)

    def _context_label(self):
        coding=persona(self._assistant_name) is HADES
        self._input.setPlaceholderText("Ask or scan this project…" if coding else "Ask or open an app…")
        if not self._input.text().lstrip().casefold().startswith("/code "):
            self._draft_link=None
        self._code_btn.setVisible(coding)
        if hasattr(self,"local_actions") and getattr(self,"_action_role",None)!=coding:
            self._action_role=coding
            self._sync_project()
        self._code_setup.setVisible(coding)
        if self._draft_link and coding:
            self._context_btn.setText("REVIEW DRAFT")
            return
        if self._engine.currentData()==hades_routes.GLM.model and self._input.text().strip():
            self._context_btn.setText("REVIEW / GLM")
            return
        target="MESSAGE" if self._input.text().strip() else "LIVE"
        self._context_btn.setText("CONTEXT / "+target if coding else "REVIEW CONTEXT   /   "+target)

    def _sync_project(self):
        hades=persona(self._assistant_name) is HADES
        self.local_actions.role(hades,hades and bool(workspace.stored()))

    def _project_shortcut(self):
        if self._project_job:
            self._cancel_project()
            return
        if self.call and not isinstance(self.call,Wake) and (access:=workspace.stored()):
            self._scan_project(access,call=self.call)
            return
        if self.call or self.pending:
            self.local_actions.update_state("Finish Live or the current reply before choosing a project.")
            return
        self._project_request(workspace.Task("scan"))

    def _cancel_project(self):
        if getattr(self, "_project_job", None):
            self._project_job.cancel()
            self._project_job=None
            self._sync_project()
            self.local_actions.update_state("Project scan cancelled.")
            if not self.call:
                self._file_hint.setText("Project scan cancelled.")

    def _scan_project(self,access,query="",*,call=None):
        if (self.pending or self.call is not call or persona(self._assistant_name) is not HADES
                or not self.isVisible() or self.isMinimized()):
            return
        self._cancel_project()
        if len(query)>100 or (query and not query.isprintable()):
            self._log.append_log("SYS: Search for up to 100 printable characters.")
            return
        self.local_actions.project.setText("Cancel scan")
        self.local_actions.update_state("Scanning locally · no upload.")
        self._log.append_log("SYS: Scanning local project · no upload.")
        if not call:
            self._file_hint.setText("Indexing project locally · Esc cancels")

        linked=access==workspace.stored()

        def run(box):
            try:
                rows,limited,report,_=workspace.index(access,query,box.stop)
                kind="matches" if query else "eligible files"
                state=f"{len(rows)} {kind} · "+("partial scan." if limited else "local only.")
                box.post(access,report,False,state,linked)
            except (api.Problem,OSError,ValueError,RuntimeError):
                box.post(access,"Folder unavailable or moved. Select it again in Code.",True,
                         "Choose the project again in Code.")

        self._project_job=bridge().submit("Index",run,self._scan_result)

    def _scan_result(self,access,message,failed,state,linked=False):
        self._project_job=None
        self._sync_project()
        if persona(self._assistant_name) is not HADES or not self.isVisible() or self.isMinimized():
            return
        self._project_focus=None
        if not failed:
            try:
                access.verify()
                if linked and workspace.stored()!=access:
                    raise api.Problem("Link changed.")
            except (OSError,RuntimeError,ValueError,api.Problem):
                self._file_hint.setText("Project access changed. Scan again.")
                self.local_actions.update_state("Project access changed. Scan again.")
                return
            if linked:
                self._project_focus=access
        self._show_content("Local project",message)
        self.local_actions.update_state(state)
        result=state
        self._log.append_log("SYS: "+result)
        if not self.call and not self.pending:
            self._file_hint.setText(result)

    def _project_request(self,task):
        if persona(self._assistant_name) is not HADES:
            self._log.append_log("SYS: Switch to Hades to work with local projects. Nothing sent.")
            return
        if self.call or self.pending:
            self._log.append_log("SYS: Finish the active request before working on the project.")
            return
        self._cancel_project()
        if task.kind=="clarify":
            self._log.append_log("SYS: Choose the folder in Code. Try “scan this project” or “find checkout in this project”. Nothing sent.")
            return
        if task.kind=="forget":
            try:
                workspace.remember(None)
            except (OSError, ValueError):
                self._log.append_log("SYS: Could not remove the link. Check local settings.")
                return
            self._input.clear()
            self._clear_project_report()
            self._file_hint.setText("Project link removed. Files unchanged.")
            return
        if task.kind in ("edit","open"):
            self._input.clear()
            self._open_code(draft=task.query)
            return
        access=workspace.stored()
        if not access:
            from PyQt6.QtWidgets import QFileDialog
            folder=QFileDialog.getExistingDirectory(self,"Choose a project to scan locally",str(Path.home()),
                                                   QFileDialog.Option.DontResolveSymlinks)
            if not folder:
                return
            try:
                access=workspace.Access.inspect(folder)
                if QMessageBox.question(self,"Remember this project?",
                        "Allow Hades to read this project on future project requests?\n"+str(access.root)+
                        "\nNo = scan once. Use /project forget to revoke. No automatic sharing or edits.",
                        QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
                    workspace.remember(access)
            except (OSError, ValueError, RuntimeError, api.Problem):
                self._log.append_log("SYS: Cannot read that project. Choose an owned, non-private folder.")
                return
        if self._input.text().strip() and workspace.intent(self._input.text(),linked=True,followup=True)==task:
            self._input.clear()
        self._scan_project(access,task.query)

    def _clear_project_report(self):
        self._project_focus=None
        self._sync_project()
        if self._content_title_lbl.text()=="LOCAL PROJECT":
            self._content_display.clear()
            self._content_panel.hide()

    def _open_code(self, checked=False, *, draft=""):
        if self.call or self.pending or persona(self._assistant_name) is not HADES:
            self._log.append_log("SYS: Finish the current request and switch to Hades for Code.")
            return
        self._cancel_project()
        from gui.hades_code import CodeDesk
        self._close_setup()
        self._close_controls()
        linked=workspace.stored()
        dialog=CodeDesk(self,draft)
        try:
            dialog.exec()
        finally:
            dialog.cancel()
            dialog.deleteLater()
            if linked!=workspace.stored():
                self._clear_project_report()

    def _review_context(self):
        if self.call or self.pending:
            self._log.append_log("SYS: End Live or wait for the current reply before reviewing context.")
            return
        text=self._input.text().strip()
        if text and self._draft_link:
            self._send()
            return
        if text.startswith("/") or desktop.intent(text) or workspace.intent(text,linked=bool(workspace.stored())):
            self._log.append_log("SYS: Use a question, or leave the composer empty for Live.")
            return
        if text and self._engine.currentData()==hades_routes.GLM.model:
            self._send()
            return
        if not self.digest:
            self._open_providers()
            return
        role=live_persona(self._assistant_name)
        dialog=Review(self,role,text)
        try:
            if not dialog.exec():
                return
            if (self.call or self.pending or not self.digest or not self.isVisible()
                    or self.isMinimized() or self._input.text().strip()!=text
                    or role!=live_persona(self._assistant_name) or not dialog.current()):
                self._log.append_log("SYS: Context changed. Review the request again.")
                return
            if text:
                self._submit(text,dialog.context)
            else:
                self._start_live(dialog.context,dialog.notes.isChecked(),voice_actions=dialog.actions.isChecked())
        finally:
            dialog.deleteLater()
            if not self.call and not self.pending:
                self.ready_hint()

    def _review_glm(self,role,text):
        import json
        try:
            body=hades_routes.payload(hades_routes.GLM,text,chat_role=role)
        except api.Problem as e:
            self._file_hint.setText(str(e))
            return
        box=QMessageBox(self)
        box.setWindowTitle("Review one text request · OpenRouter")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("Send this message and assistant instructions to GLM 5.3 Free via Decart?")
        box.setInformativeText("The provider may retain the text. No audio, saved facts, files or history. "
                               "Zero-price route only. Set the OpenRouter key in Hades Code.\n\n"+text[:180])
        box.setDetailedText(json.dumps(body,indent=2,ensure_ascii=False))
        cancel=box.addButton(QMessageBox.StandardButton.Cancel)
        send=box.addButton("Send once",QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(cancel)
        box.exec()
        approved=box.clickedButton() is send
        box.deleteLater()
        if (approved and self._input.text().strip()==text and not self.call and not self.pending
                and self.isVisible() and not self.isMinimized() and role==live_persona(self._assistant_name)
                and self._engine.currentData()==hades_routes.GLM.model):
            self._submit(text,glm=True)

    def _send(self):
        text=self._input.text().strip()
        if not text:
            return
        cmd=text.casefold().strip(" .!?")
        role=live_persona(self._assistant_name)
        if text.split(maxsplit=1)[0].casefold()=="/code":
            if self._draft_link is not None:
                try:
                    if workspace.stored()!=self._draft_link:
                        raise api.Problem("Project link changed.")
                    self._draft_link.verify()
                except (OSError, RuntimeError, ValueError, api.Problem):
                    self._log.append_log("SYS: Project changed. Clear this draft and choose the folder again.")
                    return
            draft=text[5:].strip()
            if role.name == HADES.name and not self.call and not self.pending:
                self._input.clear()
            self._open_code(draft=draft)
            return
        if cmd in ("/workspaces","/windows","show my workspaces","show my windows"):
            self._input.clear()
            self.spaces.open()
            return
        if cmd in ("/activity","/callstats"):
            self._input.clear()
            self.local_actions.show_details()
            return
        if cmd=="/off":
            self._disconnect_button()
            self._input.clear()
            return
        if isinstance(self.call,Wake):
            self.call.end()
        from core import lyra_spaces as spaces
        request=spaces.parse(text)
        if request:
            self._input.clear()
            access=(self.spaces.windows.undo_token if request.kind=="undo_move" else
                    self._recent_app if request.app is None else None)
            self._place(request,access)
            return
        if spaces.looks_like_request(text) and not desktop.launch_targets(text):
            self._log.append_log("SYS: Name one registered app and a workspace from 1 to 99.")
            return
        linked=workspace.stored() if role.name==HADES.name else None
        task=workspace.intent(text,linked=bool(linked),followup=bool(linked and self._project_focus==linked))
        self._project_focus=None
        if task:
            self._project_request(task)
            return
        target=desktop.intent(text)
        if self.pending or (self.call and not self._launch_targets(target)):
            self._log.append_log("SYS: End the call or wait for the current reply.")
            return
        if target:
            if target!="unsupported":
                self._input.clear()
            self._local_action(target)
            return
        if cmd in ("/context","/memory","what do you remember about me"):
            self._input.clear()
            if cmd=="/context":
                self._review_context()
            else:
                self._open_memory_panel()
            return
        request=context.remember_request(text)
        if request:
            from gui.overlays import _FactEditor
            dialog=_FactEditor(self)
            dialog.kind.setCurrentIndex(dialog.kind.findData(request[0]))
            dialog.value.setText(request[1])
            if dialog.exec():
                self._log.append_log("SYS: Saved locally. Review or forget it in Memory.")
                self._input.clear()
            dialog.deleteLater()
            return
        local=context.local_answer(role,text)
        if local:
            self._input.clear()
            self._log.append_log(f"{role.name}: "+local)
            self._show_content(role.name+" — Local",local)
            return
        if cmd in ("help","/help"):
            self._show_content("Dashboard guide",
                "Type “open a terminal and a browser” to start both immediately.\n"
                "Enable Voice actions before F4. Tasks → Hands-free apps opens named apps without a click.\n"
                "Try “open Spotify on workspace 2” or “move it to workspace 5”.\n"
                "/workspaces   Pick a window · /undo-move   Reverse its last verified move\n"
                "In Live, To tray keeps the mic on. Say “end the call” with Voice actions on.\n"
                "Remember saves transcription for manual calls. Other actions still need approval.\n\n"
                "/desktop   Apps and local file viewer\n/gpu   System graphics\n"
                "/activity   Local actions and last call timings\n/memory   Review saved facts\n"
                "/chat   Gemini setup\n/off   Disconnect\nF4   Start or end Live\nEsc   Interrupt\n\n"
                "HADES   /   Code and projects\n"
                "Type “scan this project” to choose a folder. Find code with /project search term.\n"
                "/code   Review a coding task\n/project forget   Remove folder access")
            self._input.clear()
            return
        if cmd=="/chat":
            self._input.clear()
            self._open_providers()
            return
        if self._engine.currentData()==hades_routes.GLM.model:
            self._review_glm(role,text)
            return
        if not self.digest and cmd in ("hello","hey","hi","halo","hai"):
            greeting="Hello, sir!" if role.use_sir else "Hello!"
            self._log.append_log(f"{role.name}: {greeting} I’m {role.name.title()}. Press F4 to connect Gemini.")
            self._input.clear()
            return
        if not self.digest:
            self._open_providers()
            return
        # An explicit follow-up may request a manual handoff. Nothing is preselected.
        if self.recent.items and context.followup(text):
            self._review_context()
            return
        self._submit(text)

    def _submit(self,text,extra="",*,glm=False):
        role=live_persona(self._assistant_name)
        model=hades_routes.GLM.model if glm else api.TEXT
        self.chat=grant=api.Grant(None if glm else self.digest,model,role,monotonic()+900,True,extra)
        self._engine.setEnabled(False)
        self._recovery.hide()
        self.retry=None
        self.question=text
        self.pending=True
        self._input.clear()
        self._file_hint.setText(model+" · waiting for reply")
        def work(box):
            try:
                if box.stop.is_set():
                    return
                if glm:
                    response,_=hades_routes.send(hades_routes.GLM,text,"",True,box.stop,chat_role=role)
                else:
                    response=api.answer(grant,text)
                ok=True
            except api.Problem as e:
                response,ok=str(e),False
            except Exception:
                response,ok="Chat request failed. Test connection.",False
            box.post(grant,response,ok)
        self.chat_job=bridge().submit("Chat",work,self.receive)

    def receive(self,grant,response,ok):
        if self.chat is grant:
            self.pending=False
            self.chat_job=None
            self.chat=None
            question,self.question=self.question,""
            if ok:
                if self.recent.add(grant.role,response,question):
                    self._log.append_log("You: "+question[:360])
            self._log.append_log((grant.role.name if ok else "SYS")+": "+response)
            self.ready_hint()
            if ok:
                self._show_content(grant.role.name+" — "+grant.model,response)
            else:
                self._file_hint.setText(response+" Change text model in Setup.")


def launch():
    from ui import JarvisUI
    desktop=JarvisUI("face.png",window_type=Hud)
    desktop._app.setQuitOnLastWindowClosed(False)
    desktop._app.lastWindowClosed.connect(bridge().quit_when_idle)
    desktop._app.aboutToQuit.connect(desktop._win.disconnect_ai)
    desktop.root.mainloop()
