"""Local synthetic Memory panel regression tests. No provider or microphone."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QScrollArea
from PyQt6.QtTest import QTest
from gui.overlays import MemoryOverlay, _FactEditor
from memory import memory_manager as memory


class FactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(dir="."))
        self.store = Path(directory) / "long_term.json"
        self.enterContext(patch.object(memory, "MEMORY_PATH", self.store))

    def test_scope_and_persistence(self):
        old = {"notes": {"Legacy": "Earlier topic"}, "sessions": [{"summary": "Private"}]}
        self.store.write_text(json.dumps(old))
        memory.save_confirmed_fact("identity", "name", "River")
        memory.save_confirmed_fact("preferences", "Tone", "Be brief")
        self.assertEqual({f["value"] for f in memory.confirmed_facts()}, {"River", "Be brief"})
        self.assertEqual(self.store.stat().st_mode & 0o077, 0)
        self.assertEqual(json.loads(self.store.read_text())["sessions"], old["sessions"])
        for recalled in (memory.format_memory_for_prompt(memory.load_memory()), memory.search_memory("")):
            self.assertNotIn("River", recalled)
            self.assertNotIn("Be brief", recalled)
        with self.assertRaises(ValueError):
            memory.save_confirmed_fact("preferences", "tone", "Changed")
        memory.save_confirmed_fact("preferences", "Tone", "Concise", replace=True)
        memory.forget("name", "identity")
        self.assertEqual([f["value"] for f in memory.confirmed_facts()], ["Concise"])
        with self.assertRaises(ValueError):
            memory.save_confirmed_fact("notes", "Legacy", "Changed", replace=True)
        self.assertEqual(memory.load_memory()["notes"], old["notes"])

    def test_secrets_and_corruption(self):
        for key, value in (("API_key", "dummy"), ("notes", "Bearer synthetic"),
                           ("account", "sk-" + "x"*24), ("meta", "bad\nline"),
                           ("notes", "a " * 200), ("User credentials", "example")):
            with self.assertRaises(ValueError):
                memory.save_confirmed_fact("notes", key, value)
        self.assertFalse(self.store.exists())
        self.store.write_text(json.dumps({"notes": {"password": {"value": "synthetic",
                                                                   "origin": "lyra-ui"}}}))
        self.assertEqual(memory.confirmed_facts(), [])
        self.assertEqual(memory.all_entries_for_ui()[0]["value"], "")
        self.store.write_text("bad data")
        with self.assertRaises(ValueError):
            memory.save_confirmed_fact("notes", "Coffee", "Black")
        self.assertEqual(self.store.read_text(), "bad data")
        panel = MemoryOverlay()
        self.addCleanup(panel.close)
        panel.show()
        QTest.qWait(20)
        self.assertTrue(any("Cannot read" in label.text() for label in panel.findChildren(QLabel)))
        self.assertFalse(next(b for b in panel.findChildren(QPushButton)
                              if b.text() == "Add memory").isEnabled())

    def test_memory_overlay_add_edit_and_forget(self):
        panel = MemoryOverlay()
        self.addCleanup(panel.close)
        panel.show()
        QTest.qWait(25)

        def click(label):
            next(b for b in panel.findChildren(QPushButton)
                 if b.isVisible() and b.text() == label).click()
            QTest.qWait(25)

        def add(dialog):
            dialog.key.setText("Cafe")
            dialog.value.setText("<b>tea</b>")
            dialog.save.click()
            return dialog.result()

        with patch.object(_FactEditor, "exec", add):
            click("Add memory")
        label = next(w for w in panel.findChildren(QLabel) if "<b>tea</b>" in w.text())
        self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)

        def edit(dialog):
            dialog.value.setText("coffee")
            dialog.save.click()
            return dialog.result()

        with patch.object(_FactEditor, "exec", edit):
            click("Edit")
        self.assertEqual(memory.confirmed_facts()[0]["value"], "coffee")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            click("Forget")
        self.assertEqual(len(memory.confirmed_facts()), 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            click("Forget")
        self.assertEqual(memory.confirmed_facts(), [])

    def test_hud_memory_updates_and_restart(self):
        # gui.look initialises preferences at import. Isolate settings first.
        from memory import config_manager as cm
        from gui import theme
        directory = self.store.parent
        self.enterContext(patch.object(cm, "CONFIG_DIR", directory))
        self.enterContext(patch.object(cm, "CONFIG_FILE", directory / "settings.json"))
        self.enterContext(patch.object(theme, "CONFIG_DIR", directory))
        self.enterContext(patch.object(theme, "API_FILE", cm.CONFIG_FILE))
        from core import lyra_transport as api
        from gui import window
        from gui.lyra import Hud
        self.enterContext(patch.object(window, "HAVE_VIDEO", False))
        self.enterContext(patch.object(Hud, "_check_autostart", return_value=False))
        self.enterContext(patch.object(Hud, "_update_metrics", return_value=None))
        network = self.enterContext(patch.object(api, "request"))
        vault = self.enterContext(patch.object(api, "vault"))

        def open_hud():
            hud = Hud("face.png")
            self.addCleanup(hud.close)
            hud.resize(970, 580)
            hud.show()
            next(b for b in hud._dock.findChildren(QPushButton) if b.text() == "MEMORY").click()
            QTest.qWait(25)
            return hud

        def values():
            return [label.text() for label in panel.findChildren(QLabel, "memoryValue")
                    if label.isVisible()]

        def click(label, value=None):
            if value is not None:
                def fill():
                    editor = self.app.activeModalWidget()
                    if isinstance(editor, _FactEditor):
                        if not editor.editing:
                            editor.key.setText("Display")
                        editor.value.setText(value)
                        editor.save.click()
                    if editor and editor.isVisible():
                        editor.reject()
                QTimer.singleShot(0, fill)
            next(b for b in panel.findChildren(QPushButton)
                 if b.isVisible() and b.text() == label).click()
            QTest.qWait(30)

        w = open_hud()
        panel = w._memory_overlay
        click("Add memory", "Light")
        self.assertEqual(values(), ["Light"])
        click("Edit", "Dark")
        # Another local editor saves to the same store while Memory stays open.
        memory.save_confirmed_fact("preferences", "Paper", "Letter")
        sample = ("Line of text " * 20).strip()
        memory.save_confirmed_fact("notes", "Sample", sample)
        QTest.qWait(40)
        self.assertEqual(values(), [sample, "Letter", "Dark"])
        for mode in ("LYRA", "HADES"):
            self.assertEqual(w._assistant_name, mode)
            self.assertTrue(w._muted and panel.isVisible())
            self.assertLess(panel.geometry().bottom(), w._dock.geometry().top())
            scroll = panel.findChild(QScrollArea)
            self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
            # A default light desktop palette previously hid the pale text.
            image = scroll.viewport().grab().toImage()
            self.assertLess(image.pixelColor(3, 3).lightness(), 80)
            for label in panel.findChildren(QLabel, "memoryValue"):
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
            if mode == "LYRA":
                w._title_lbl.click()
                QTest.qWait(25)

        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            click("Forget")
        self.assertEqual(values(), ["Letter", "Dark"])
        w.close()
        restored = open_hud()
        panel = restored._memory_overlay
        self.assertEqual(restored._assistant_name, "HADES")
        self.assertEqual(values(), ["Letter", "Dark"])
        self.assertTrue(restored._muted)
        network.assert_not_called()
        vault.assert_not_called()

    def test_name_confirmation_and_cancel(self):
        for accepted in (False, True):
            dialog = _FactEditor(None)
            dialog.kind.setCurrentIndex(dialog.kind.findData("identity"))
            dialog.value.setText("River")
            self.assertTrue(dialog.key.isHidden())
            if accepted:
                dialog.save.click()
                self.assertEqual(memory.confirmed_facts()[0]["key"], "name")
            else:
                dialog.reject()
                self.assertFalse(self.store.exists())


if __name__ == "__main__":
    unittest.main()
