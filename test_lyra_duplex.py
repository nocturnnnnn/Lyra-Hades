"""Synthetic-only audio and local controls. No desktop or microphone use."""
import os
os.environ["QT_QPA_PLATFORM"]="offscreen"
import math, time, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
import numpy as np
from PyQt6.QtWidgets import QApplication,QMessageBox
from PyQt6.QtTest import QTest
from core.lyra_audio import Duplex
from core import lyra_transport as api
from core.personas import LYRA
from memory import config_manager as cm
from gui import lyra_call,lyra_wake
from test_lyra import FakeProcess
from gui.lyra import Hud


def tone(rate,seconds,gain=7200,freq=410):
    t=np.arange(round(rate*seconds))/rate
    return (gain*(.75*np.sin(2*math.pi*freq*t)+.25*np.sin(2*math.pi*690*t))).astype("<i2").tobytes()


class TestAudio(unittest.TestCase):
    def test_silence_echo_and_double_talk(self):
        d=Duplex()
        d.enqueue(tone(24000,.3),0.)
        self.assertEqual(d.levels(0.),(0.,0.))
        self.assertGreater(d.levels(.14)[1],.1)
        quiet=np.random.default_rng(3).integers(-48,48,640,dtype=np.int16).tobytes()
        self.assertFalse(any(d.filter_input(quiet,.14)))
        echo=tone(16000,.04,2300)
        self.assertFalse(any(d.filter_input(echo,.2)))
        voice=tone(16000,.04,8400,223)
        mixture=(np.frombuffer(voice,"<i2")+np.frombuffer(echo,"<i2")).tobytes()
        for i in range(3):
            self.assertEqual(d.filter_input(mixture,.24+i*.04),mixture)
        self.assertGreaterEqual(d.near_speech,.12)
        self.assertEqual(d.echo_blocks,1)
        self.assertEqual(d.quiet_blocks,1)
        self.assertEqual(d.filter_input(quiet,.9),quiet)
        self.assertEqual(d.levels(1.2),(0.,0.))
        self.assertFalse(d.enqueue(bytes(480002),2))

    def test_ambient_floor_only_during_playback(self):
        d=Duplex()
        room=np.random.default_rng(7).integers(-260,260,640,dtype=np.int16).tobytes()
        for i in range(80):
            self.assertEqual(d.filter_input(room,i*.04),room)
        d.enqueue(tone(24000,.3),3.2)
        self.assertFalse(any(d.filter_input(room,3.32)))
        voice=tone(16000,.04,1800,290)
        self.assertEqual(d.filter_input(voice,3.36),voice)
        self.assertEqual(d.filter_input(room,4.1),room)

    def test_no_false_repeat_and_server_barge_in_enabled(self):
        cfg=api.setup(LYRA)["setup"]["realtimeInputConfig"]
        self.assertEqual(cfg["activityHandling"],"START_OF_ACTIVITY_INTERRUPTS")
        self.assertEqual(cfg["automaticActivityDetection"]["startOfSpeechSensitivity"],"START_SENSITIVITY_LOW")
        d=Duplex()
        d.enqueue(tone(24000,.2),1)
        d.reset()
        self.assertFalse(d.playing(1.1))
        self.assertEqual(d.levels(1.1),(0.,0.))


class TestControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory(dir=".")).strip()).resolve()
        self.root=root
        self.enterContext(patch.dict(os.environ,XDG_CONFIG_HOME=str(root)))
        self.enterContext(patch.object(cm,"CONFIG_DIR",root))
        self.enterContext(patch.object(cm,"CONFIG_FILE",root/"settings.json"))
        self.enterContext(patch("gui.theme.API_FILE",cm.CONFIG_FILE))
        self.enterContext(patch.object(lyra_call,"allowed",return_value=True))
        self.enterContext(patch.object(lyra_call,"validate_devices"))
        self.enterContext(patch.object(lyra_wake,"validate_devices"))
        self.enterContext(patch.object(lyra_call,"QProcess",FakeProcess))
        self.enterContext(patch.object(api,"vault",side_effect=AssertionError))
        self.stream=self.enterContext(patch.object(api,"stream",side_effect=AssertionError))
        self.w=w=Hud("face.png")
        w.show()
        self.addCleanup(w.close)

    def test_ui_startup_opt_in_undo(self):
        w=self.w
        self.assertFalse(w._check_autostart())
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
            w._autostart_btn.click()
        self.assertFalse(w._check_autostart())
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            w._autostart_btn.click()
            self.assertTrue(w._check_autostart())
            self.assertTrue(w._muted)
            w._autostart_btn.click()
        self.assertFalse(w._check_autostart())

    def test_wake_deny_local_only_stop_and_switch(self):
        w=self.w
        with patch.object(QMessageBox,"exec",return_value=0):
            w._wake_btn.click()
        self.assertIsNone(w.call)
        def accept():
            box=self.app.activeModalWidget()
            next(b for b in box.buttons() if b.text()=="Listen once").click()
        from PyQt6.QtCore import QTimer
        detector=Mock()
        with patch.object(lyra_wake,"is_ready",return_value=True),patch.object(lyra_wake,"WakeWordDetector",return_value=detector):
            for action in ("trigger","f4","switch"):
                QTimer.singleShot(25,accept)
                w._wake_btn.click()
                c=w.call
                for _ in range(90):
                    if c.rec:break
                    QTest.qWait(5)
                rec=c.rec
                self.assertTrue(w._muted)
                rec.output=bytes(2560)
                rec.readyReadStandardOutput.emit()
                self.assertEqual(w.hud.state,"WAKE")
                self.assertFalse(w._muted)
                self.assertEqual(len(detector.feed.call_args.args[0]),1280)
                if action=="trigger":c.handle("wake",None)
                elif action=="switch":w._title_lbl.click()
                else:w._mute_btn.click()
                self.assertTrue(w._muted and rec.stopped)
                self.assertIsNone(w.call)
                self.assertFalse(c.buffer or c.mic)
                c.handle("wake",None)
                self.stream.assert_not_called()

    def test_explicit_wake_handoff_is_one_shot_without_wake_audio(self):
        w=self.w
        w.digest=b"synthetic"
        c=w.call=lyra_wake.Wake(w,True)
        c.handle("detector",Mock())
        c.rec.output=bytes(3010)
        c.rec.readyReadStandardOutput.emit()
        with patch.object(lyra_call.Call,"start") as live:
            c.handle("wake",None)
            c.handle("wake",None)
            live.assert_called_once()
            self.assertTrue(c.done.is_set() and w._muted)
            self.assertIsNone(c.rec)
            self.assertFalse(c.buffer or w.call.mic or w.call.grant.context)
            w.call.end()

    def test_playout_turn_tail_interrupt_and_recovery(self):
        w=self.w
        c=w.call=lyra_call.Call(w,api.Grant(b"",api.LIVE,LYRA,time.monotonic()+30,True))
        c.handle("ready",None)
        c.rec.output=bytes(1280)
        c.rec.readyReadStandardOutput.emit()
        c.handle("audio",tone(24000,.4))
        c.handle("turn",None)
        self.assertEqual(w.hud.state,"SPEAKING")
        c.samples(bytes(3840))
        self.assertTrue(c.speaking)
        c.samples(tone(16000,.12,8900,278))
        self.assertFalse(c.speaking)
        self.assertIsNone(c.player)
        c.handle("audio",tone(24000,.1))
        c.handle("interrupt",None)
        self.assertEqual(w.hud.state,"LISTENING")
        self.assertEqual(c.remote_interrupts,1)
        c.handle("audio",tone(24000,.2))
        c.handle("turn",None)
        with patch.object(lyra_call,"monotonic",return_value=c.duplex.end+.15):
            c.tick()
            self.assertEqual(w.hud.state,"SPEAKING")
            c.player.writes=b""  # PipeWire finished reading stdin
            c.tick()
        self.assertEqual(w.hud.state,"LISTENING")
        c.end()
        self.assertFalse(c.duplex.frames)
