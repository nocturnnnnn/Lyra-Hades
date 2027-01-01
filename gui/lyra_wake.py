"""One-shot local wake listener. The wake audio has no transport or file sink."""
from gui.lyra_workers import bridge
from time import monotonic

import numpy as np
from PyQt6.QtWidgets import QApplication
from core.wake_word import WakeWordDetector, is_ready
from core.lyra_transport import Problem
from memory.config_manager import live_persona
from gui.lyra_call import Call, validate_devices


class Wake(Call):
    def __init__(self,window,start_live=False):
        super().__init__(window,None)
        self.start_live=start_live
        self.buffer=bytearray()
        self.detector=None

    def start(self):
        if not self.begin():
            return
        self.guard.start(180)
        self.window._file_hint.setText("Loading local wake model · F4 cancels")
        self.window._mute_btn.set_look("mic_off","CANCEL","MUTED_C")
        self.window._refresh_wake_btns()

        targets=self.targets[:1]
        def load(box):
            def log(line):
                if "inference error" in line:
                    box.post("end","Local wake detection failed. Use F4 instead.")
            detector=WakeWordDetector(lambda:box.post("wake",None),logger=log)
            try:
                validate_devices(targets)
                if box.stop.is_set():
                    return
                if not is_ready() or not detector.start():
                    box.post("end","Hey Jarvis model unavailable. Use F4 instead.")
                    return
                box.post("detector",detector)
                box.stop.wait(905)
            except Problem as exc:
                box.post("end",str(exc))
            except Exception:
                box.post("end","Local wake detector unavailable. Use F4 instead.")
            finally:
                detector.stop()
        self.job=bridge().submit("Wake",load,self.handle,self.done)

    def on_listening(self):
        self.window._set_muted(False)
        self.window._apply_state("WAKE")
        suffix="then Gemini Live" if self.start_live else "local only"
        self.window._file_hint.setText("Hey Jarvis · "+suffix+" · F4 stops")
        self.window._mute_btn.set_look("mic","STOP WAKE","RED")

    def samples(self,data):
        self.duplex.filter_input(data,monotonic())
        self.buffer.extend(data[-10240:])
        while len(self.buffer)>=2560:
            # 1280 mono samples at 16 kHz, the detector's 80 ms stride.
            frame=bytes(self.buffer[:2560])
            del self.buffer[:2560]
            self.detector.feed(np.frombuffer(frame,dtype="<i2"))

    def handle(self,kind,data):
        if not self.current():
            return
        if kind=="detector":
            self.check()
            if not self.done.is_set() and not self.rec:
                self.detector=data
                self.device(True)
        elif kind=="wake" and self.capturing:
            self.check()
            if self.done.is_set():
                return
            home=self.window
            self.end("Hey Jarvis detected.")
            if self.start_live and home.digest and not home.pending:
                # A separate new session and capture process, no wake samples.
                home._start_live(extra="",from_wake=True)
            else:
                QApplication.alert(home)
                home._input.setFocus()
                greeting="Yes, sir?" if live_persona(home._assistant_name).use_sir else "Awake"
                home._file_hint.setText(greeting+" · mic off · F4 for Live")
        elif kind=="end":
            self.end(data)

    def interrupt(self):
        self.end("Wake listening stopped.")

    def end(self,reason="Wake listening stopped."):
        if self.phase=="ended":
            return
        active=self.window.call is self
        super().end(reason)
        self.buffer.clear()
        self.detector=None
        if active:
            self.window._refresh_wake_btns()
