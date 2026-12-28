"""Exercise the actual persona controls without a key, network, or audio."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from core.personas import LYRA, HADES
from memory import config_manager as config


class PersonaMotionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=".")))
        self.enterContext(patch.object(config, "CONFIG_DIR", root))
        self.enterContext(patch.object(config, "CONFIG_FILE", root / "settings.json"))
        self.enterContext(patch("gui.theme.API_FILE", config.CONFIG_FILE))
        self.enterContext(patch("core.lyra_transport.reviewed", return_value=None))
        from gui.look import LOOK
        from gui.lyra import Hud
        self.enterContext(patch.dict(LOOK, motion="full", boot=False))
        self.reduced = self.enterContext(patch("gui.lyra_motion._reduced_motion", return_value=False))
        self.window = w = Hud("face.png")
        self.addCleanup(w.close)
        # Drive the existing thermal throttle deterministically, including 85°C below.
        self.enterContext(patch.object(w, "expire"))
        w._expiry.stop()
        w.hud._tmr.setInterval(33)
        self.fade = w._persona_fade
        w._apply_state("MUTED")
        w.show()
        w.activateWindow()
        w._input.setText("unsent fixture")
        w._input.setFocus()
        self.app.processEvents()

    def assert_identity(self, w, role):
        from gui.theme import C
        self.assertEqual(w._assistant_name, role.name)
        self.assertEqual(w.hud._assistant_name, role.name)
        self.assertIn(role.name, w._title_lbl.text())
        self.assertIn(role.voice.upper(), w._sub_lbl.text())
        self.assertEqual(w._row_voice._value, role.voice.upper())
        self.assertTrue(w.hud.muted and w._muted)
        self.assertEqual(w.hud._core_colours()[0].name(), role.accent)
        self.assertEqual(C.PRI, role.accent)
        self.assertEqual(config.get_voice(), role.voice)

    def test_both_directions_blend_without_layout_or_focus_changes(self):
        w, fade = self.window, self.fade
        self.assert_identity(w, LYRA)
        geometry = w._title_lbl.geometry(), w.hud.geometry(), w._state_chip.geometry()
        for role in (HADES, LYRA):
            QTest.mouseClick(w._title_lbl, Qt.MouseButton.LeftButton)
            self.assert_identity(w, role)
            self.assertTrue(fade.isVisible())
            self.assertTrue(w._input.hasFocus())
            self.assertEqual(w._input.text(), "unsent fixture")
            self.assertEqual(geometry, (w._title_lbl.geometry(), w.hud.geometry(), w._state_chip.geometry()))
            # Freeze this frame while checking the actual painted pixels.
            fade._timer.stop()
            fade._progress = 0.5
            mid = fade.grab().toImage()
            before, after = fade._before.toImage(), fade._after.toImage()
            for widget in (w._header, w.hud, w._right_panel):
                pos = widget.mapTo(w.centralWidget(), widget.rect().topLeft())
                crop = widget.rect().translated(pos)
                self.assertNotEqual(mid.copy(crop), before.copy(crop))
                self.assertNotEqual(mid.copy(crop), after.copy(crop))
            fade._timer.start()
            QTest.qWait(375)
            self.assertFalse(fade.isVisible() or fade._timer.isActive())
            self.assertIsNone(fade._before)
            self.assertIsNone(fade._after)

    def test_reversal_keeps_rendered_frame_and_latest_persistent_identity(self):
        from gui.lyra import Hud
        w, fade = self.window, self.fade
        w._title_lbl.click()
        fade._progress = 0.4
        shown = fade.grab().toImage()
        QTest.mouseClick(w._title_lbl, Qt.MouseButton.LeftButton)
        self.assertEqual(fade._before.toImage(), shown)
        self.assert_identity(w, LYRA)
        w._title_lbl.click()
        self.assert_identity(w, HADES)
        w.hide()
        self.assertFalse(fade._timer.isActive())
        reopened = Hud("face.png")
        self.addCleanup(reopened.close)
        self.assert_identity(reopened, HADES)

    def test_motion_preferences_heat_and_activity(self):
        from gui.look import LOOK
        w, fade = self.window, self.fade
        with patch.dict(LOOK, motion="off"):
            w._title_lbl.click()
            self.assert_identity(w, HADES)
            self.assertFalse(fade.isVisible())
        self.reduced.return_value = True
        w._title_lbl.click()
        self.assertFalse(fade.isVisible())
        self.reduced.return_value = False
        w.hud._tmr.setInterval(250)
        w._title_lbl.click()
        self.assertFalse(fade.isVisible())
        w.hud._tmr.setInterval(100)
        w._title_lbl.click()
        self.assertEqual(fade._timer.interval(), 100)
        self.assertTrue(fade.isVisible())
        w._apply_state("MUTED")
        self.assertFalse(fade._timer.isActive())

    def test_switch_stops_mock_call_without_restarting(self):
        w = self.window
        class FakeCall:
            def end(self):
                w.call = None
                w._set_muted(True)
        w.call = FakeCall()
        w._set_muted(False)
        w._title_lbl.click()
        self.assertIsNone(w.call)
        self.assert_identity(w, HADES)
        self.assertEqual(w._state_chip._state, "MUTED")


if __name__ == "__main__":
    main()
