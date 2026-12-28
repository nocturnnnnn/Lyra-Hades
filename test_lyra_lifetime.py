"""Lifetime regressions. Uses a local child writing zeros, never a sound device."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, Mock

os.environ["QT_QPA_PLATFORM"]="offscreen"
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QObject
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from core import lyra_transport as api
from gui.lyra_workers import bridge, Mailbox
from memory import config_manager as cm, memory_manager as memory


def synthetic(record, target):
    start="import sys,time;"
    if record:
        start+="sys.stdout.buffer.write(bytes(1280));sys.stdout.flush();"
    return sys.executable,["-I","-S","-c",start+"time.sleep(4)"]


class Lifetime(unittest.TestCase):
    def setUp(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory(dir="."))).resolve()
        self.enterContext(patch.dict(os.environ,XDG_CONFIG_HOME=str(folder)))
        self.enterContext(patch.object(cm,"CONFIG_DIR",folder))
        self.enterContext(patch.object(cm,"CONFIG_FILE",folder/"settings.json"))
        self.enterContext(patch.object(memory,"MEMORY_PATH",folder/"facts.json"))
        self.enterContext(patch("gui.theme.API_FILE",cm.CONFIG_FILE))
        self.enterContext(patch.object(api,"vault",side_effect=AssertionError))
        self.enterContext(patch.object(api,"request",side_effect=AssertionError))
        self.enterContext(patch.object(api,"stream",side_effect=AssertionError))
        from gui.lyra import Hud
        from gui.look import LOOK
        self.enterContext(patch.dict(LOOK,motion="off",boot=False))
        from gui.lyra_call import allowed
        self.real_allowed=allowed
        self.allow=self.enterContext(patch("gui.lyra_call.allowed",return_value=True))
        self.enterContext(patch("gui.lyra_call.validate_devices"))
        self.enterContext(patch("gui.lyra_wake.validate_devices"))
        self.command=self.enterContext(patch("gui.lyra_call.pcm_command",side_effect=synthetic))
        self.app=QApplication.instance() or QApplication([])
        self.w=w=Hud("face.png")
        self.addCleanup(self.cleanup_hud)
        w.show()
        self.app.processEvents()
        w.digest=b"fixture"

    def wait(self,ok,sec=1.6):
        deadline=time.monotonic()+sec
        while not ok() and time.monotonic()<deadline:
            QTest.qWait(4)
        self.assertTrue(ok())

    def cleanup_hud(self):
        self.w.close()
        hub=bridge()
        self.wait(lambda:not hub.jobs and not hub.children_pending)
        self.assertFalse(hub.timer.isActive())
        self.assertFalse(any(t.is_alive() and t.name.startswith("Lyra-") for t in threading.enumerate()))
        self.w.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)

    def test_memory_panel_disposed_before_deferred_layout(self):
        for _ in range(3):
            self.w._open_memory_panel()
            panel=self.w._memory_overlay
            panel._rebuild()
            timer=panel._settle_timer
            self.assertTrue(timer.isActive())
            panel.deleteLater()
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            self.assertTrue(sip.isdeleted(timer))
            QTest.qWait(8)

    def check_thermal_stop(self,call):
        # Exercise the actual cutoff, with an unlocked compositor and a
        # synthetic k10temp chip. Never heat the machine to trip the guard.
        root=cm.CONFIG_DIR
        chip=root/"hwmon0"
        chip.mkdir(exist_ok=True)
        (chip/"name").write_text("k10temp")
        sensor=chip/"temp1_input"
        with patch.dict(os.environ,XDG_RUNTIME_DIR=str(root),HYPRLAND_INSTANCE_SIGNATURE="test"), \
             patch("gui.lyra_call.socket") as ipc, patch("gui.lyra_call.Path",return_value=root), \
             patch("gui.lyra_call.allowed",self.real_allowed):
            ipc.socket.return_value.__enter__.return_value.recv.return_value=b'{"locked":false}'
            sensor.write_text("87999")
            call.check()
            self.assertTrue(call.current())
            sensor.write_text("88000")
            call.check()
            self.assertFalse(call.current())

    def test_cancel_each_stage_and_reject_late_events(self):
        from gui.lyra_call import Call
        from core.personas import persona
        w=self.w
        count=0
        endpoints=[]
        async def stream(grant,mic,notify,stop):
            endpoints.append(notify)
            try:
                if playback:
                    notify("ready",None)
                    await asyncio.sleep(.04)
                    notify("audio",bytes(2400))
                await asyncio.sleep(8)
            finally:
                # A cancellation-resistant finalizer may report an event of
                # every kind well after the session widget has disappeared.
                await asyncio.sleep(.01)
                for pair in (("ready",None),("audio",bytes(640)),("caption","late"),
                             ("interrupt",None),("turn",None),("end","late")):
                    notify(*pair)
        with patch.object(api,"stream",stream):
            for playback in (False,True):
                for action in ("interrupt","switch","revoke","lock","thermal","minimize","hide","close","end")*2:
                    w.showNormal()
                    self.app.processEvents()
                    w.digest=b"fixture"
                    old=w.call=Call(w,api.Grant(w.digest,api.LIVE,persona(w._assistant_name),
                                               time.monotonic()+20,True,"",True))
                    old.start()
                    old.start()
                    count+=1
                    self.wait(lambda:len(endpoints)==count)
                    if playback:
                        self.wait(lambda:old.speaking and old.capturing)
                    if action=="interrupt":
                        w._do_interrupt()
                        if playback:
                            self.assertTrue(old.capturing and old.player is None)
                            old.end()
                    elif action=="switch":
                        w._title_lbl.click()
                    elif action=="revoke":
                        w._disconnect_button()
                    elif action=="lock":
                        self.allow.return_value=False
                        old.check()
                        self.allow.return_value=True
                    elif action=="thermal":
                        self.check_thermal_stop(old)
                    elif action=="minimize":
                        w.showMinimized()
                    elif action=="hide":
                        w.hide()
                    elif action=="close":
                        w.close()
                    else:
                        old.end()
                    old.end()
                    self.assertTrue(old.done.is_set() and w._muted)
                    self.assertIsNone(w.call)
                    self.assertFalse(old.rec or old.player or old.mic)
                    self.assertEqual(old.phase,"ended")
                    w.showNormal()
                    w.digest=b"fixture"
                    # Replace immediately, before the previous stream exits.
                    new=w.call=Call(w,api.Grant(w.digest,api.LIVE,persona(w._assistant_name),
                                               time.monotonic()+20,True))
                    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
                    self.assertTrue(sip.isdeleted(old))
                    endpoints[-1]("end","stale")
                    self.assertIsNone(old.job.take())
                    self.assertIs(w.call,new)
                    self.assertFalse(w.recent.items)
                    new.end()
                    self.wait(lambda:not bridge().jobs and not bridge().children_pending)
            self.assertEqual(count,36)

    def test_restart_before_previous_worker_returns(self):
        w=self.w
        entered=threading.Event()
        release=threading.Event()
        exited=threading.Event()
        async def first(grant,mic,notify,stop):
            entered.set()
            release.wait(1)
            notify("end","obsolete")
            notify("ready",None)
            exited.set()
        async def second(grant,mic,notify,stop):
            notify("ready",None)
            await asyncio.sleep(3)
        with patch.object(api,"stream",first):
            w._toggle_mute()
            self.wait(entered.is_set)
            old=w.call
            w._toggle_mute()
        with patch.object(api,"stream",second):
            w._toggle_mute()
            new=w.call
            self.wait(lambda:new.capturing)
            self.assertTrue(sip.isdeleted(old))
            self.assertFalse(exited.is_set())
            release.set()
            self.wait(lambda:exited.is_set() and len(bridge().jobs)==1)
            self.assertTrue(new.capturing)
            self.assertIs(w.call,new)
            self.assertEqual(self.command.call_count,1)
            w._toggle_mute()

    def test_process_failure_reentrant_and_delayed_exit(self):
        from gui.lyra_call import Call
        from core.personas import LYRA
        w=self.w
        with patch.object(w._log,"append_log") as log:
            for n in range(6):
                w.call=c=Call(w,api.Grant(w.digest,api.LIVE,LYRA,time.monotonic()+10,True))
                self.command.side_effect=(lambda *_:("/no/lyra-fixture",[])) if n%2 else (
                    lambda *_:(sys.executable,["-I","-S","-c","raise SystemExit(19)"]))
                c.handle("ready",None)
                self.wait(lambda:c.done.is_set())
                self.assertEqual(log.call_count,n+1)
                self.assertIn("could not start" if n%2 else "exit 19",log.call_args.args[0])
                self.assertIsNone(w.call)
                self.assertTrue(w._muted)

    def test_late_setup_and_stale_text(self):
        from gui.lyra import Setup
        w=self.w
        for _ in range(3):
            gate=threading.Event()
            def delayed(*_):
                gate.wait(.8)
                return True
            with patch.object(api,"vault",delayed):
                dlg=Setup(w)
                dlg.reject()
                dlg.deleteLater()
                QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
                self.assertTrue(sip.isdeleted(dlg))
                gate.set()
                self.wait(lambda:not bridge().jobs)
        sent=threading.Event()
        gate=threading.Event()
        def answer(grant,text):
            if text=="first":
                sent.set()
                gate.wait(.8)
            return text+" reply"
        with patch.object(api,"answer",answer):
            w._submit("first")
            self.wait(sent.is_set)
            w._do_interrupt()
            self.assertFalse(w.pending)
            w._submit("second")
            self.wait(lambda:not w.pending)
            gate.set()
            self.wait(lambda:not bridge().jobs)
            self.assertEqual(w._content_display.toPlainText(),"second reply")
            self.assertEqual(len(w.recent.items),1)

    def test_cancel_transport_before_local_cleanup(self):
        # aboutToQuit may cancel the shared transport before Hud.closeEvent.
        async def live(grant,mic,notify,stop):
            notify("ready",None)
            await asyncio.sleep(3)
        with patch.object(api,"stream",live):
            w=self.w
            w._toggle_mute()
            c=w.call
            self.wait(lambda:c.capturing)
            bridge().cancel_all()
            w.disconnect_ai()
            self.assertTrue(w._muted and c.done.is_set())
            self.assertFalse(c.guard.isActive() or c.meter.isActive())
            self.assertIsNone(c.rec)
            self.assertIsNone(w.call)

    def test_child_start_and_early_stop(self):
        from gui.lyra_call import Call
        from core.personas import LYRA
        w=self.w
        for _ in range(8):
            w.call=c=Call(w,api.Grant(w.digest,api.LIVE,LYRA,time.monotonic()+10,True))
            c.handle("ready",None)
            child=c.rec
            c.end()
            self.wait(lambda:sip.isdeleted(child))
            self.assertTrue(w._muted)
        self.assertFalse(bridge().children_pending)

    def test_delayed_wake_loader(self):
        from gui.lyra_wake import Wake
        w=self.w
        gate=threading.Event()
        entered=threading.Event()
        def load():
            entered.set()
            gate.wait(.9)
            return True
        detector=Mock()
        detector.start.side_effect=load
        with patch("gui.lyra_wake.is_ready",return_value=True),patch("gui.lyra_wake.WakeWordDetector",return_value=detector):
            w.call=c=Wake(w,True)
            c.start()
            self.wait(entered.is_set)
            w.hide()
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            self.assertTrue(sip.isdeleted(c))
            gate.set()
            self.wait(lambda:not bridge().jobs)
        detector.stop.assert_called_once()
        self.command.assert_not_called()
        self.assertTrue(w._muted)
        self.assertIsNone(w.call)

    def test_mailbox_bound_and_no_gui_in_worker(self):
        box=Mailbox(threading.Event())
        box.post("audio",bytes(480001))
        self.assertEqual(box.take()[0],"end")
        box.cancel()
        box.post("ready",None)
        self.assertIsNone(box.take())
        seen=[]
        class Receiver(QObject):
            def handle(self,v):
                seen.append((v,threading.get_ident()))
        receiver=Receiver()
        def post(box):
            box.post(threading.get_ident())
        bridge().submit("Test",post,receiver.handle)
        self.wait(lambda:len(seen)==1)
        self.assertNotEqual(*seen[0])
        self.assertEqual(seen[0][1],threading.get_ident())
