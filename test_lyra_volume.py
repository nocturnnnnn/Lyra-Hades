"""Dashboard voice-level controls with isolated settings and no audio."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from memory import config_manager as config


class VoiceVolumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="."))).resolve()
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(root)))
        self.enterContext(patch.object(config, "CONFIG_DIR", root))
        self.enterContext(patch.object(config, "CONFIG_FILE", root / "settings.json"))
        self.enterContext(patch("gui.theme.API_FILE", config.CONFIG_FILE))
        self.enterContext(patch("core.lyra_transport.reviewed", return_value=None))
        from gui.look import LOOK
        self.enterContext(patch.dict(LOOK, boot=False, motion="off"))

    def dashboard(self):
        from gui.lyra import Hud
        window = Hud("face.png")
        self.addCleanup(window.close)
        window.resize(980, 700)
        window.show()
        self.app.processEvents()
        self.assertTrue(window._muted)
        self.assertIsNone(window.call)
        self.assertTrue(window._voice_control.slider.isVisible())
        return window

    def test_switch_and_immediate_close_keep_both_levels(self):
        config.update_config(output_device="fixture")
        w = self.dashboard()
        control = w._voice_control
        self.assertEqual(w.voice_volume, 55)
        self.assertIn("Lyra", control.slider.accessibleName())
        control.slider.setValue(0)
        self.assertEqual(control.percent.text(), "0%")
        w._title_lbl.click()
        self.assertIn("Hades", control.slider.accessibleName())
        self.assertEqual(w.voice_volume, 55)
        control.slider.setValue(79)
        w._title_lbl.click()
        self.assertEqual(w.voice_volume, 0)
        w.close()
        self.assertFalse(control._save.isActive())
        reopened = self.dashboard()
        self.assertEqual(reopened.voice_volume, 0)
        reopened._title_lbl.click()
        self.assertEqual(reopened.voice_volume, 79)
        self.assertEqual(config.get_output_device(), "fixture")

    def test_keyboard_midcall_and_debounced_save(self):
        w = self.dashboard()
        control = w._voice_control
        with patch.object(w, "call", Mock()) as call, patch.object(
                config, "update_config", wraps=config.update_config) as save:
            control.slider.setFocus()
            QTest.keyClick(control.slider, Qt.Key.Key_End)
            self.assertEqual(w.voice_volume, 100)
            QTest.keyClick(control.slider, Qt.Key.Key_Left)
            self.assertEqual(w.voice_volume, 99)
            self.assertEqual(control.percent.text(), "99%")
            save.assert_not_called()
            QTest.qWait(380)
            save.assert_called_once_with(voice_volumes={"LYRA": 99, "HADES": 55})
            call.end.assert_not_called()
            call.interrupt.assert_not_called()

    def test_malformed_values_never_amplify_or_force_mute(self):
        config.update_config(voice_volumes={"LYRA": False, "HADES": 400})
        w = self.dashboard()
        self.assertEqual(w.voice_volume, 55)
        w._title_lbl.click()
        self.assertEqual(w.voice_volume, 55)


if __name__ == "__main__":
    unittest.main()
