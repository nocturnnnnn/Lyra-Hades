import os
os.environ["QT_QPA_PLATFORM"]="offscreen"
import asyncio,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from PyQt6.QtWidgets import QApplication,QDialog
from PyQt6.QtCore import QTimer, QObject, pyqtSignal, QProcess
from PyQt6.QtTest import QTest
from gui.lyra import Hud,Setup
from gui import lyra_call
from core import lyra_transport as api
from core.personas import LYRA,HADES
from memory import config_manager as cm

class FakeProcess(QObject):
    readyReadStandardOutput=pyqtSignal()
    readyReadStandardError=pyqtSignal()
    errorOccurred=pyqtSignal(object)
    finished=pyqtSignal(int,object)
    ProcessError=QProcess.ProcessError
    output=b""
    error=b""
    writes=b""
    stopped=False

    def start(self,binary,flags):
        self.command=(binary,flags)
    def readAllStandardOutput(self):
        return self.output
    def readAllStandardError(self):
        data,self.error=self.error,b""
        return data
    def write(self,data):
        self.writes+=data
        return len(data)
    def bytesToWrite(self):
        return len(self.writes)
    def kill(self):
        self.stopped=True
        self.finished.emit(9,None)
    def waitForFinished(self,timeout):
        return True


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        directory=Path(self.enterContext(tempfile.TemporaryDirectory(dir=".")))
        self.enterContext(patch.object(cm,"CONFIG_DIR",directory))
        self.enterContext(patch.object(cm,"CONFIG_FILE",directory/"settings.json"))
        self.enterContext(patch("gui.theme.API_FILE",cm.CONFIG_FILE))
        self.enterContext(patch("memory.memory_manager.MEMORY_PATH",directory/"facts.json"))
        self.secret="synthetic-fixture"
        self.key=self.enterContext(patch.object(api,"vault",side_effect=lambda op:self.secret if op=="lookup" else True))
        def request(key,model,body=None):
            if body is None:
                return dict(name="models/"+model,supportedGenerationMethods=["generateContent","bidiGenerateContent"])
            return {"candidates":[{"content":{"parts":[{"text":"Hello back"}]}}]}
        self.http=self.enterContext(patch.object(api,"request",side_effect=request))
        self.w=Hud("face.png")
        self.w.show()
        self.addCleanup(self.w.close)

    def wait(self,fn):
        for i in range(250):
            QTest.qWait(8)
            if fn():return
        self.fail("timeout")

    def test_hud(self):
        w=self.w
        for role in (LYRA,HADES):
            self.assertTrue(w.hud.muted and w._muted)
            self.assertEqual(w._assistant_name.upper(),role.name)
            w._title_lbl.click()
        restored=Hud("face.png")
        self.assertEqual(restored._assistant_name.upper(),"LYRA")
        restored.close()
        w._input.setText("hello")
        w._send()
        self.assertFalse(w._input.text())
        w._drawer_btn.click()
        self.assertTrue(w._quick_drawer.isVisible())
        w._ctrl_btn.click()
        self.assertTrue(w._ctrl_drawer.isVisible())
        w._fs_btn.click()
        self.assertTrue(w.isFullScreen())
        w._fs_btn.click()
        w._open_appearance()
        w._open_plugin_manager()
        with patch("memory.memory_manager.all_entries_for_ui",return_value=[]):
            w._open_memory_panel()
        self.key.assert_not_called()
        self.http.assert_not_called()

    def test_setup_controls(self):
        w=self.w
        w._open_customize()
        self.assertTrue(w._customize_overlay._name_input.isReadOnly())
        with patch.object(lyra_call,"devices",return_value={"Audio/Source":{},"Audio/Sink":{}}),patch.object(QDialog,"exec",return_value=0):
            w._open_audio_devices()
        with patch.object(Setup,"exec",return_value=0):
            w._toggle_mute()
        self.assertTrue(w._muted)
        self.http.assert_not_called()

    def test_errors(self):
        for code in (400,401,402,403,404,429):
            self.http.side_effect=api.failure(code)
            with self.assertRaises(api.Problem) as caught:
                api.verify(api.LIVE)
            self.assertNotIn(self.secret,str(caught.exception))

    def test_chat(self):
        w=self.w
        def approve(dialog):
            self.wait(lambda:not dialog.busy)
            dialog.test.click()
            self.wait(lambda:not dialog.busy)
            self.assertFalse(dialog.text.isEnabled())
            dialog.free.click()
            dialog.text.click()
            return int(dialog.grant is not None)
        with patch.object(Setup,"exec",approve):
            w._open_providers()
        self.assertEqual(self.http.call_count,2)
        w._input.setText("hello")
        w._send()
        self.wait(lambda:not w.pending)
        self.assertEqual(w._content_display.toPlainText(),"Hello back")
        payload=self.http.call_args.args[-1]
        self.assertEqual(payload["contents"],[{"role":"user","parts":[{"text":"hello"}]}])
        self.assertNotIn("tools",payload)
        w._title_lbl.click()
        self.assertIsNone(w.chat)

    def test_shared_review_restart_revoke(self):
        api.remember(api.fingerprint(self.secret))
        self.assertNotIn(self.secret,cm.CONFIG_FILE.read_text())
        w=Hud("face.png")
        self.addCleanup(w.close)
        w.show()
        self.assertTrue(w._muted)
        with patch.object(Setup,"exec",side_effect=AssertionError),patch.object(lyra_call.Call,"start") as start:
            for _ in range(2):
                w._input.setText("hello")
                w._send()
                self.wait(lambda:not w.pending)
                self.assertEqual(w._content_display.toPlainText(),"Hello back")
                w._mute_btn.click()
                self.assertIsNotNone(w.call)
                self.assertEqual(w.call.grant.authorize(api.LIVE),self.secret)
                w._mute_btn.click()
                self.assertIsNone(w.call)
                self.assertTrue(w._muted)
                w._title_lbl.click()
            self.assertEqual(start.call_count,2)
            self.assertEqual(self.http.call_count,2)
            grant=api.Grant(w.digest,api.TEXT,LYRA,time.monotonic()+60,True)
            self.secret="different-test-fixture"
            with self.assertRaises(api.Problem):
                api.answer(grant,"hello")
            w._input.setText("/off")
            w._send()
            self.assertIsNone(api.reviewed())
            self.assertIsNone(w.digest)
            self.assertEqual(self.http.call_count,2)

    def test_denial_and_change(self):
        for model,free,expiry in ((api.TEXT,False,999),(api.TEXT,True,-1),(api.LIVE,True,100)):
            grant=api.Grant(api.fingerprint(self.secret),model,LYRA,time.monotonic()+expiry,free)
            with self.assertRaises(api.Problem):
                api.answer(grant,"hello")
        with self.assertRaises(api.Problem):
            api.answer(api.Grant(b"wrong",api.TEXT,HADES,time.monotonic()+5,True),"hello")
        self.http.assert_not_called()

    def test_live(self):
        from collections import deque
        from threading import Event
        from base64 import b64encode
        from websockets.asyncio.client import connect
        api.remember(api.fingerprint(self.secret))
        for role in (LYRA,HADES):
            voice_notes=role is HADES
            extra="Reviewed sample" if voice_notes else ""
            grant=api.Grant(api.fingerprint(self.secret),api.LIVE,role,time.monotonic()+5,True,extra,voice_notes)
            events=[];sent=[]
            done=Event()
            class Wire:
                async def send(self,data):sent.append(json.loads(data))
                async def recv(self):
                    await asyncio.sleep(.01)
                    return json.dumps(frames.pop(0))
            frames=[{"setupComplete":{}},{"serverContent":{"modelTurn":{"parts":[{"inlineData":{
                "mimeType":"audio/pcm;rate=24000","data":b64encode(bytes(960)).decode()}}]}}},
                {"serverContent":{"outputTranscription":{"text":"Test response"},"turnComplete":True}},
                {"serverContent":{"interrupted":True}},{"toolCall":{}}]
            with patch.object(connect,"__aenter__",return_value=Wire()),patch.object(connect,"__aexit__",return_value=False):
                with self.assertRaisesRegex(api.Problem,"refused"):
                    asyncio.run(api.stream(grant,deque([bytes(640)]),lambda kind,data:events.append(kind),done))
            self.assertEqual(events,["ready","audio"]+(["caption"] if voice_notes else [])+["turn","interrupt"])
            self.assertEqual(api.setup(role,extra,voice_notes),sent[0])
            self.assertEqual("outputAudioTranscription" in sent[0]["setup"],voice_notes)
            self.assertNotIn("inputAudioTranscription",sent[0]["setup"])
            self.assertIn(role.voice,str(sent[0]))
            self.assertIn("realtimeInput",sent[1])
            self.assertNotIn(self.secret,str(sent))

    def send(self,text):
        self.w._input.setText(text)
        self.w._send()
        self.wait(lambda:not self.w.pending)

    def setup_reviewed(self):
        api.remember(api.fingerprint(self.secret))
        self.w.restore_access()

    def test_local_roles_and_confirmed_recall(self):
        from gui.overlays import _FactEditor
        from memory import memory_manager as memory
        self.setup_reviewed()
        self.send("who am I?")
        self.assertIn("preferred name",self.w._content_display.toPlainText())
        with patch.object(_FactEditor,"exec",return_value=False):
            self.send("remember my name is River")
            self.assertFalse(memory.confirmed_facts())
        def save(dialog):
            dialog.save.click()
            return dialog.result()
        with patch.object(_FactEditor,"exec",save):
            self.send("remember my name is River")
        memory.save_confirmed_fact("preferences","Coffee","Espresso")
        for role in (LYRA,HADES):
            self.send("Hello, who are you?")
            self.assertEqual(self.w._content_display.toPlainText(),"I’m "+role.name.title()+".")
            self.send("who am I?")
            self.assertEqual(self.w._content_display.toPlainText(),"You’re River.")
            self.send("What's my coffee?")
            self.assertIn("Espresso",self.w._content_display.toPlainText())
            self.w._title_lbl.click()
        memory.forget("name","identity")
        self.send("Who am I?")
        self.assertNotIn("River",self.w._content_display.toPlainText())
        self.http.assert_not_called()
        self.key.assert_not_called()

    def test_reviewed_once_exact_chat(self):
        from gui.lyra_review import Review
        from memory import memory_manager as memory
        from PyQt6.QtCore import Qt
        self.setup_reviewed()
        memory.save_confirmed_fact("preferences","Coffee","Espresso")
        memory.save_confirmed_fact("notes","Holiday","Seaside")
        self.send("I need a new coffee recipe")
        self.assertNotIn("Espresso",str(self.http.call_args))
        self.w._title_lbl.click()
        with patch.object(Review,"exec",return_value=0):
            self.send("tell me more")
        self.assertEqual(self.w._input.text(),"tell me more")
        self.assertEqual(self.http.call_count,1)
        previews=[]
        def review(d):
            self.assertEqual(d.context,"")
            for i,item in enumerate(d.items):
                if item.label in {"Coffee","LYRA"}:
                    d.list.item(i).setCheckState(Qt.CheckState.Checked)
            d.raw.setChecked(True)
            previews.append(json.loads(d.preview.toPlainText()))
            return 1
        with patch.object(Review,"exec",review):
            self.w._context_btn.click()
            self.wait(lambda:not self.w.pending)
        self.assertEqual(self.http.call_args.args[-1],previews[0])
        self.assertIn("You are HADES",previews[0]["systemInstruction"]["parts"][0]["text"])
        self.assertIn("Espresso",str(previews[0]))
        self.assertIn("coffee recipe",str(previews[0]))
        self.assertNotIn("Seaside",str(previews[0]))
        self.assertNotIn(self.secret,str(previews))
        self.send("okay")
        self.assertEqual(self.http.call_args.args[-1]["contents"][0]["parts"],[{"text":"okay"}])
        self.assertNotIn("Espresso",str(self.http.call_args))
        self.assertNotIn("coffee recipe",str(self.http.call_args))

    def test_live_context_declined_then_approved_and_switched(self):
        from gui.lyra_review import Review
        from memory import memory_manager as memory
        from PyQt6.QtCore import Qt
        self.setup_reviewed()
        memory.save_confirmed_fact("identity","name","River")
        previews=[]
        def review(d):
            self.assertNotIn("River",d.preview.toPlainText())
            d.list.item(0).setCheckState(Qt.CheckState.Checked)
            d.notes.setChecked(True)
            d.raw.setChecked(True)
            previews.append(json.loads(d.preview.toPlainText()))
            return 1
        with patch.object(lyra_call.Call,"start") as start:
            with patch.object(Review,"exec",return_value=0):
                self.w._context_btn.click()
            start.assert_not_called()
            self.assertTrue(self.w._muted)
            with patch.object(Review,"exec",review):
                self.w._context_btn.click()
                call=self.w.call
                self.assertEqual(previews[0],api.setup(LYRA,call.grant.context,True))
                self.assertIn("River",call.grant.context)
                call.handle("caption","Interrupted material")
                call.handle("interrupt",None)
                call.handle("turn",None)
                self.assertFalse(self.w.recent.items)
                call.handle("caption","Your travel ")
                call.handle("caption","list is ready.")
                call.handle("turn",None)
                self.w._title_lbl.click()
                self.assertTrue(call.done.is_set())
                self.w._context_btn.click()
                call=self.w.call
                self.assertEqual(previews[1],api.setup(HADES,call.grant.context,True))
                self.assertIn("Your travel list",call.grant.context)
                self.assertNotIn("River",call.grant.context)
                self.assertNotIn("Interrupted",str(previews))
                call.end()
            self.w._mute_btn.click()
            self.assertEqual(self.w.call.grant.context,"")
            self.assertFalse(self.w.call.grant.voice_notes)
            self.w.call.handle("caption","Should be ignored")
            self.w.call.handle("turn",None)
            self.assertEqual(len(self.w.recent.items),1)
            self.w.call.end()
        self.http.assert_not_called()

    def test_context_bounds_stale_and_private(self):
        from gui.lyra_review import Review
        from memory import memory_manager as memory
        from PyQt6.QtCore import Qt
        self.setup_reviewed()
        r=self.w.recent
        for s in ("[Attachment: old.pdf]","file:///example","api_key=mock","/home/example","Bearer x"):
            r.add(LYRA,"private",s)
            r.add(HADES,s)
        self.assertFalse(r.items)
        for i in range(13):
            r.add(LYRA,"Old item "+str(i)+" "+("one day "*140),"Rome")
        self.assertEqual(len(r.items),6)
        self.assertFalse(r.candidates("hey"))
        self.assertFalse(r.candidates("i dunno"))
        self.assertEqual(len(r.candidates("Tell me about Rome")),6)
        dialog=Review(self.w,LYRA,"continue")
        for i in range(6):
            dialog.list.item(i).setCheckState(Qt.CheckState.Checked)
        self.assertFalse(dialog.submit.isEnabled())
        dialog.clear.click()
        self.assertFalse(r.items or dialog.context)
        memory.save_confirmed_fact("notes","old","private")
        def revoke(d):
            d.list.item(0).setCheckState(Qt.CheckState.Checked)
            memory.forget("old","notes")
            return 1
        with patch.object(Review,"exec",revoke):
            self.w._input.setText("tell me about it")
            self.w._context_btn.click()
        self.http.assert_not_called()

    def test_empty_and_duplicated_output(self):
        self.setup_reviewed()
        grant=api.Grant(self.w.digest,api.TEXT,LYRA,time.monotonic()+10,True)
        def reply(value):
            self.http.side_effect=None
            self.http.return_value={"candidates":[{"content":{"parts":[{"text":"thought","thought":True},
                                                          {"text":value}]}}]}
            return api.answer(grant,"Test reply")
        with self.assertRaisesRegex(api.Problem,"No usable reply"):
            reply(" ")
        sentence="The daytime train leaves from the station."
        self.assertEqual(reply(sentence+"\n\n"+sentence),sentence)

    def fake_call(self):
        self.safe=self.enterContext(patch.object(lyra_call,"allowed",return_value=True))
        self.enterContext(patch.object(lyra_call,"QProcess",FakeProcess))
        grant=api.Grant(b"",api.LIVE,LYRA,time.monotonic()+30,True)
        self.w.call=c=lyra_call.Call(self.w,grant)
        c.handle("ready",None)
        self.assertTrue(self.w._muted)
        self.assertTrue(c.warmup.isActive())
        return c

    def test_call_stops_on_lock(self):
        c=self.fake_call()
        c.rec.output=bytes(640)
        c.rec.readyReadStandardOutput.emit()
        self.assertFalse(self.w._muted)
        self.safe.return_value=False
        c.check()
        self.assertTrue(self.w._muted and c.done.is_set())
        self.assertIsNone(c.rec)
        c.handle("ready",None)
        self.assertIsNone(c.rec)
        self.assertFalse(c.mic)

    def test_devices_and_commands(self):
        with patch.object(lyra_call,"devices",return_value={"Audio/Source":{"mic":"Input"},"Audio/Sink":{"out":"Speaker"}}):
            for targets in [("",""),("mic","out")]:
                lyra_call.validate_devices(targets)
            for targets in [("out","mic"),("mic","gone"),("gone","out")]:
                with self.assertRaises(api.Problem):
                    lyra_call.validate_devices(targets)
        for mic,speaker in [("",""),("mic","out")]:
            cm.update_config(input_device=mic,output_device=speaker)
            c=self.fake_call()
            c.handle("audio",bytes(320))
            for p,binary,rate,target in ((c.rec,"pw-record","16000",mic),(c.player,"pw-play","24000",speaker)):
                name,flags=p.command
                self.assertEqual(name,"/usr/bin/"+binary)
                self.assertEqual(flags[:4],["--raw","--format=s16","--channels=1","--rate="+rate])
                self.assertEqual(flags[-1],"-")
                self.assertEqual([a for a in flags if a.startswith("--target")],["--target="+target] if target else [])
            c.end()

    def test_pcm_buffer_interrupt_and_switch(self):
        call=self.fake_call()
        rec=call.rec
        rec.output=b"a"
        rec.readyReadStandardOutput.emit()
        self.assertTrue(self.w._muted)
        rec.output=b"bcd"
        rec.readyReadStandardOutput.emit()
        self.assertEqual(list(call.mic),[b"abcd"])
        self.assertFalse(call.warmup.isActive() or self.w._muted)
        rec.output=bytes(1280*24)
        rec.readyReadStandardOutput.emit()
        self.assertEqual(len(call.mic),20)
        self.assertTrue(all(len(block)==1280 for block in call.mic))
        call.handle("audio",bytes(640))
        player=call.player
        self.assertEqual(player.writes,bytes(640))
        self.w._do_interrupt()
        call.handle("audio",bytes(640))
        self.assertTrue(player.stopped and call.player is None)
        call.handle("turn",None)
        call.handle("audio",bytes(640))
        call.handle("turn",None)
        self.w._do_interrupt()
        call.handle("audio",bytes(640))
        self.assertIsNotNone(call.player)
        call.handle("interrupt",None)
        self.assertIsNone(call.player)
        self.w._title_lbl.click()
        self.assertTrue(rec.stopped and self.w._muted and call.done.is_set())
        self.assertIsNone(self.w.call)
        self.assertEqual(self.w._assistant_name.upper(),"HADES")
        call.handle("audio",bytes(640))
        self.assertIsNone(call.player)

    def test_expired_guard_stale_device_and_no_reconnect(self):
        self.setup_reviewed()
        with patch.object(lyra_call,"allowed",return_value=True), \
             patch.object(lyra_call,"devices",return_value={"Audio/Source":{},"Audio/Sink":{}}), \
             patch.object(lyra_call,"QProcess") as proc, patch.object(api,"stream") as remote:
            self.w._mute_btn.click()
            self.wait(lambda:self.w.call is None)
            proc.assert_not_called()
            remote.assert_not_called()
            self.assertTrue(self.w._muted)
            self.w.call=c=lyra_call.Call(self.w,api.Grant(b"",api.LIVE,HADES,time.monotonic()-1,True))
            c.start()
            self.assertTrue(c.done.is_set())
            proc.assert_not_called()
            remote.assert_not_called()

    def test_audio_failures(self):
        with patch.object(self.w._log,"append_log") as log:
            for kind in ("mic","speaker","timeout","missing","overrun"):
                c=self.fake_call()
                if kind=="timeout":
                    c.warmup.timeout.emit()
                    self.assertIn("No microphone samples",log.call_args.args[0])
                elif kind=="missing":
                    c.rec.errorOccurred.emit(QProcess.ProcessError.FailedToStart)
                    self.assertIn("could not start",log.call_args.args[0])
                elif kind=="overrun":
                    c.handle("audio",bytes(480002))
                    self.assertIn("backlog",log.call_args.args[0])
                else:
                    if kind=="speaker":
                        c.handle("audio",bytes(320))
                    p=c.player or c.rec
                    p.error=b"Permission denied /private/path "+self.secret.encode()
                    p.readyReadStandardError.emit()
                    p.finished.emit(17,None)
                    msg=log.call_args.args[0]
                    self.assertIn("permission denied (exit 17)",msg)
                    self.assertIn("Speaker" if kind=="speaker" else "Microphone",msg)
                    self.assertNotIn("/private",msg)
                    self.assertNotIn(self.secret,msg)
                self.assertTrue(c.done.is_set() and self.w._muted)
                self.assertIsNone(self.w.call)

    def test_explicit_start_only_and_f4(self):
        import threading
        with patch.object(lyra_call,"QProcess",side_effect=FakeProcess) as proc, \
             patch.object(lyra_call,"allowed",return_value=True), \
             patch.object(lyra_call,"devices",return_value={"Audio/Source":{"a":"Mic"},"Audio/Sink":{"b":"Out"}}):
            ready=threading.Event()
            async def live(grant,queue,notify,done):
                while not ready.is_set() and not done.is_set():await asyncio.sleep(.005)
                notify("ready",None)
                while not done.is_set():await asyncio.sleep(.005)
            api.remember(api.fingerprint(self.secret))
            self.w.restore_access()
            with patch.object(api,"stream",side_effect=live) as stream:
                proc.assert_not_called()
                stream.assert_not_called()
                self.w._mute_btn.click()
                c=self.w.call
                self.wait(lambda:stream.called)
                proc.assert_not_called()
                ready.set()
                self.wait(lambda:c.rec is not None)
                self.assertTrue(self.w._muted)
                c.rec.output=bytes(640)
                c.rec.readyReadStandardOutput.emit()
                self.assertFalse(self.w._muted)
                from PyQt6.QtCore import Qt
                QTest.keyClick(self.w,Qt.Key.Key_F4)
                self.wait(lambda:c.done.is_set())
                self.assertTrue(self.w._muted)
                self.assertEqual(proc.call_count,1)

if __name__=="__main__":
    unittest.main()
