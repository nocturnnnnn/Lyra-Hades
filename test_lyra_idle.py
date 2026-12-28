"""Offscreen paint measurements, no capture or provider activity."""
import os
import statistics
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"]="offscreen"
from PyQt6.QtCore import QEvent, QEventLoop, QObject, QTimer
from PyQt6.QtWidgets import QApplication
from memory import config_manager as cm


def temperature():
    try:
        return next(int((chip/"temp1_input").read_text())/1000
                    for chip in Path("/sys/class/hwmon").glob("hwmon*")
                    if (chip/"name").read_text().strip()=="k10temp")
    except (StopIteration,OSError,ValueError):
        return None


class PaintCounter(QObject):
    def __init__(self, widget):
        super().__init__(widget)
        self.times=[]
        widget.installEventFilter(self)

    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.Paint:
            self.times.append(time.monotonic())
        return False

    def sample(self,ms):
        loop=QEventLoop()
        watch=QTimer(loop)
        limit=QTimer(loop)
        temps=[]
        def check():
            c=temperature()
            if c is not None:
                temps.append(c)
                if c>=86:
                    loop.quit()
        watch.timeout.connect(check)
        limit.timeout.connect(loop.quit)
        watch.start(80)
        limit.start(ms)
        self.times.clear()
        start=time.monotonic()
        cpu=time.process_time()
        loop.exec()
        elapsed=time.monotonic()-start
        used=time.process_time()-cpu
        watch.stop()
        limit.stop()
        if temps and max(temps)>=86:
            raise unittest.SkipTest("thermal backoff")
        gaps=sorted((b-a)*1000 for a,b in zip(self.times,self.times[1:]))
        return (len(self.times),len(self.times)/elapsed,statistics.median(gaps) if gaps else 0,
                gaps[int(.95*len(gaps))] if gaps else 0,100*used/elapsed,max(temps,default=0))


class IdleTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory(dir="."))).resolve()
        self.enterContext(patch.dict(os.environ,XDG_CONFIG_HOME=str(root)))
        self.enterContext(patch.object(cm,"CONFIG_DIR",root))
        self.enterContext(patch.object(cm,"CONFIG_FILE",root/"settings.json"))
        self.enterContext(patch("gui.theme.API_FILE",cm.CONFIG_FILE))
        from gui.lyra import Hud
        from gui.look import LOOK
        self.enterContext(patch.dict(LOOK,boot=False,motion="full",parallax=False))
        self.app=QApplication.instance() or QApplication([])
        self.app.setStyle("Fusion")
        self.w=w=Hud("face.png")
        self.addCleanup(w.close)
        w.resize(980,700)
        w.hud.hud_style="deck"
        w.show()
        w.activateWindow()
        self.app.processEvents()
        w.expire()
        self.counter=PaintCounter(w.hud)

    def measure(self,style,width,height,ms=1400):
        w=self.w
        w.hud.hud_style=style
        w.resize(width,height)
        self.counter.sample(280)
        interval=w.hud._tmr.interval()
        stats=self.counter.sample(ms)
        print(f"Idle {style} {width}x{height} {interval}→{w.hud._tmr.interval()} ms timer | "
              "%d paints, %.1f FPS, %.1f ms median, %.1f ms p95, %.1f%% one CPU, %.1f°C peak"%stats,flush=True)
        return stats

    def test_measured_paints_and_visibility(self):
        w=self.w
        self.assertTrue(w._muted)
        self.assertIsNone(w.call)
        result=self.measure("deck",980,700,650)
        self.assertGreater(result[0],0)
        for hide in (w.showMinimized,w.hide):
            hide()
            self.app.processEvents()
            self.assertEqual(self.counter.sample(110)[0],0)
            self.assertFalse(w.hud._tmr.isActive())
            w.showNormal()
            w.activateWindow()
            self.app.processEvents()
            w.expire()
            self.assertTrue(w.hud._tmr.isActive())

    def test_live_and_reduced_motion_never_use_fast_path(self):
        from gui.look import LOOK
        for motion in ("calm","off"):
            with patch.dict(LOOK,motion=motion):
                self.w.expire()
                self.assertGreaterEqual(self.w.hud._tmr.interval(),33)
        with patch.object(self.w,"call",object()):
            self.w.expire()
            self.assertGreaterEqual(self.w.hud._tmr.interval(),33)


if __name__=="__main__":
    unittest.main()
