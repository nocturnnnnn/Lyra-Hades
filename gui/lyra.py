"""Lyra/Hades HUD. Only explicit text and audio sessions have a network path."""
from gui.lyra_workers import bridge
from pathlib import Path
from time import monotonic
from PyQt6.QtCore import Qt,QEvent,QTimer
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,
                             QCheckBox,QLineEdit,QMessageBox)
from gui.window import MainWindow
from gui.theme import C
from gui.style import hud_font
from gui.widgets import IconButton
from gui.lyra_review import Review
from gui.lyra_volume import VoiceVolume
from gui.lyra_preview import VoicePreview
from core import lyra_context as context
from gui.lyra_call import Call,choose_devices
from gui.lyra_wake import Wake
from core import lyra_startup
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
             "Chat sends each new typed message to "+api.TEXT+". Live sends microphone "
             "audio to "+api.LIVE+". Both include role instructions. Google may use free-tier "
             "content for training. Memory or earlier replies only via one-use Context review. No files, screen or tools. "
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
        self._context_btn=IconButton("chip",36,"REVIEW CONTEXT   /   LIVE")
        self._input.textChanged.connect(self._context_label)
        self._context_btn.setAccessibleName("Review context")
        self._context_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._context_btn.setToolTip("Choose facts and recent replies for this draft, or leave it empty for Live.")
        self._context_btn.clicked.connect(self._review_context)
        self._code_btn=IconButton("chip",36,"CODE")
        self._code_btn.setAccessibleName("Hades Code and reasoning")
        self._code_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._code_btn.setToolTip("Separate Groq and OpenRouter workspace · /code")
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
            self.recent.items.clear()
        self.ready_hint()

    def ready_hint(self):
        configured=bool(self.digest)
        self._file_hint.setText("Gemini ready · mic off · F4 starts Live" if configured
                                else "Local · F4 to set up Gemini")
        self._mute_btn.set_look("mic_off","START LIVE" if configured else "SETUP","PRI")
        self._mute_btn.setToolTip("Start or end Gemini Live · F4" if configured else "Set up Gemini · F4")

    def _disconnect_button(self):
        self.disconnect_ai()
        self.recent.items.clear()
        self.digest=None
        self.ready_hint()
        try:
            api.remember(None)
        except OSError:
            self._log.append_log("SYS: Disconnected for this run. Could not reset saved settings.")
            return
        self._close_setup()
        self._log.append_log("SYS: Local mode. No new requests will be sent.")

    def disconnect_ai(self):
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
            self.call.end()
        elif self.pending:
            self._log.append_log("SYS: Wait for the chat reply before starting Live.")
        elif not self.digest:
            self._open_providers()
        else:
            self._start_live()

    def _start_live(self,extra="",voice_notes=False):
        self._preview.stop()
        self._persona_fade.finish()
        grant=api.Grant(self.digest,api.LIVE,live_persona(self._assistant_name),monotonic()+900,True,extra,voice_notes)
        self.call=Call(self,grant)
        self.expire()
        self._file_hint.setText("Connecting to Gemini Live · mic off · F4 cancels")
        self._mute_btn.set_look("mic_off","CANCEL","MUTED_C")
        self.call.start()

    def _do_interrupt(self):
        if self._preview.panel is not None:
            self._preview.stop()
        elif self.call:
            self.call.interrupt()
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

    def showEvent(self,event):
        super().showEvent(event)
        if hasattr(self,"_expiry"):
            self._expiry.start()
            QTimer.singleShot(0,self.expire)

    def changeEvent(self,event):
        super().changeEvent(event)
        if not hasattr(self,"_expiry"):
            return
        if event.type()==QEvent.Type.WindowStateChange and self.isMinimized():
            self._preview.stop()
            if self.call:
                self.call.end()
            self.hud._tmr.stop()
        elif event.type() in (QEvent.Type.WindowStateChange,QEvent.Type.ActivationChange):
            self.expire()

    def hideEvent(self,event):
        self.hud._tmr.stop()
        self._expiry.stop()
        if self.call:
            self.call.end()
        super().hideEvent(event)

    def closeEvent(self,event):
        self._voice_control.flush()
        self.disconnect_ai()
        self._persona_fade.finish()
        super().closeEvent(event)

    def _context_label(self):
        coding=persona(self._assistant_name) is HADES
        self._code_btn.setVisible(coding)
        self._code_setup.setVisible(coding)
        target="MESSAGE" if self._input.text().strip() else "LIVE"
        self._context_btn.setText("CONTEXT / "+target if coding else "REVIEW CONTEXT   /   "+target)

    def _open_code(self, checked=False, *, draft=""):
        if self.call or self.pending or persona(self._assistant_name) is not HADES:
            self._log.append_log("SYS: Finish the current request and switch to Hades for Code.")
            return
        from gui.hades_code import CodeDesk
        self._close_setup()
        self._close_controls()
        dialog=CodeDesk(self,draft)
        try:
            dialog.exec()
        finally:
            dialog.cancel()
            dialog.deleteLater()

    def _review_context(self):
        if self.call or self.pending:
            self._log.append_log("SYS: End Live or wait for the current reply before reviewing context.")
            return
        if not self.digest:
            self._open_providers()
            return
        text=self._input.text().strip()
        if text.startswith("/"):
            self._log.append_log("SYS: Use a question, or leave the composer empty for Live.")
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
                self._start_live(dialog.context,dialog.notes.isChecked())
        finally:
            dialog.deleteLater()

    def _send(self):
        text=self._input.text().strip()
        if not text:
            return
        cmd=text.casefold().strip(" .!?")
        role=live_persona(self._assistant_name)
        if text.split(maxsplit=1)[0].casefold()=="/code":
            draft=text[5:].strip()
            if role.name == HADES.name and not self.call and not self.pending:
                self._input.clear()
            self._open_code(draft=draft)
            return
        if cmd=="/off":
            self._disconnect_button()
            self._input.clear()
            return
        if isinstance(self.call,Wake):
            self.call.end()
        if self.call or self.pending:
            self._log.append_log("SYS: End the call or wait for the current reply.")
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
            self._log.append_log(f"{role.name}: {role.voice} · /chat setup, /off disconnect, /memory facts, /code Hades workspace. Context reviews a draft or Live. F11 fullscreen, F4 voice.")
            self._input.clear()
            return
        if cmd=="/chat":
            self._input.clear()
            self._open_providers()
            return
        if not self.digest and cmd in ("hello","hey","hi","halo","hai"):
            greeting="Hello, sir!" if role.use_sir else "Hello!"
            self._log.append_log(f"{role.name}: {greeting} I’m {role.name.title()}. Press F4 to connect Gemini.")
            self._input.clear()
            return
        if not self.digest:
            self._open_providers()
            return
        if self.recent.items and context.followup(text):
            self._review_context()
            return
        self._submit(text)

    def _submit(self,text,extra=""):
        role=live_persona(self._assistant_name)
        self.chat=grant=api.Grant(self.digest,api.TEXT,role,monotonic()+900,True,extra)
        self.question=text
        self.pending=True
        self._input.clear()
        self._file_hint.setText("Gemini · waiting for reply")
        def work(box):
            try:
                if box.stop.is_set():
                    return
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
                self.recent.add(grant.role,response,question)
            self._log.append_log((grant.role.name if ok else "SYS")+": "+response)
            self.ready_hint()
            if ok:
                self._show_content(grant.role.name,response)


def launch():
    from ui import JarvisUI
    desktop=JarvisUI("face.png",window_type=Hud)
    desktop._app.setQuitOnLastWindowClosed(False)
    desktop._app.lastWindowClosed.connect(bridge().quit_when_idle)
    desktop._app.aboutToQuit.connect(desktop._win.disconnect_ai)
    desktop.root.mainloop()
