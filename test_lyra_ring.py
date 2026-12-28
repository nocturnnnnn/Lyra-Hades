"""Offscreen, synthetic meter tests. No devices, network or saved settings."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication
from memory import config_manager as config


class RingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=".")))
        self.enterContext(patch.object(config, "CONFIG_DIR", root))
        self.enterContext(patch.object(config, "CONFIG_FILE", root / "fixture.json"))
        from gui.look import LOOK
        from gui.hud import HudCanvas
        self.enterContext(patch.dict(LOOK, motion="full", parallax=False))
        self.reduced = self.enterContext(patch("gui.lyra_motion._reduced_motion", return_value=False))
        self.clock = self.enterContext(patch("gui.hud.time"))
        self.clock.time.return_value = self.clock.monotonic.return_value = 100.
        self.h = HudCanvas("", "LYRA")
        self.addCleanup(self.h.close)
        self.h._tmr.stop()
        self.h._tmr.setInterval(33)
        self.h.resize(390, 460)
        self.h.state = "LISTENING"

    def tick(self, dt=.033):
        self.clock.monotonic.return_value += dt
        self.clock.time.return_value += dt
        self.h._step()
        return self.h._amp_disp

    def test_channels_interrupt_and_wake(self):
        h = self.h
        h.set_audio_levels(1., 0.)
        self.assertGreater(self.tick(), .4)
        h.state, h.speaking = "SPEAKING", True
        self.assertEqual(self.tick(), 0.)
        h.set_audio_levels(0., .9)
        self.assertGreater(self.tick(), .4)
        h.state, h.speaking = "LISTENING", False
        self.assertEqual(self.tick(), 0.)
        h.state = "WAKE"
        h.set_audio_levels(.6, 0.)
        self.assertGreater(self.tick(), .25)
        h.muted = True
        h.set_audio_levels(1., 1.)
        self.assertEqual(h._amp_disp, 0.)
        self.assertEqual(self.tick(), 0.)
        h.muted = False
        self.assertEqual(self.tick(), 0.)

    def test_attack_release_stale_and_invalid_input(self):
        h = self.h
        h.set_audio_levels(float("nan"), float("inf"))
        self.assertEqual(self.tick(), 0.)
        h.set_audio_levels(2., 0.)
        first = self.tick()
        second = self.tick()
        self.assertTrue(0. < first < second < 1.)
        self.assertLess(self.tick(.2), first)
        self.assertEqual(self.tick(1.), 0.)
        h.set_audio_levels(-1., 1.)
        self.assertEqual(self.tick(), 0.)

    def test_silent_ring_and_rendered_playback(self):
        h = self.h
        h.state, h.speaking = "SPEAKING", True
        self.tick()
        lines = h._voice_ring(0, 0, 17, 1.4, 13)
        self.assertEqual(len(lines), 60)
        self.assertTrue(all(abs(line.length() - 1.4) < 1e-6 for line in lines))
        for style in ("deck", "core"):
            h.hud_style = style
            h.set_audio_levels(0., 0.)
            self.tick(1.)
            idle = h.grab().toImage()
            with self.subTest(style=style):
                h.set_audio_levels(0., 1.)
                # Fixed phase isolates meter changes from ambient rotation.
                h._advance_level(.05, self.clock.monotonic.return_value)
                self.assertNotEqual(h.grab().toImage(), idle)
                self.assertTrue(all(1.4 < line.length() <= 14.4
                                    for line in h._voice_ring(0, 0, 17, 1.4, 13)))

    def test_cool_idle_paces_each_frame_only_on_screen(self):
        h = self.h
        h.muted = True
        h.state = "MUTED"
        h._tmr.setInterval(16)
        with patch.object(h, "_on_screen", return_value=True) as shown, patch.object(h, "update") as paint:
            for style in ("deck", "core"):
                h.hud_style = style
                paint.reset_mock()
                for _ in range(6):
                    self.tick(.016)
                self.assertEqual(paint.call_count, 6)
            shown.return_value = False
            self.tick(.016)
            self.assertEqual(paint.call_count, 6)
            shown.return_value = True
            self.reduced.return_value = True
            paint.reset_mock()
            for _ in range(12):
                self.tick(.016)
            self.assertLessEqual(paint.call_count, 2)
            self.reduced.return_value = False
            h.muted = False
            h.speaking = True
            paint.reset_mock()
            for _ in range(6):
                self.tick(.016)
            self.assertLessEqual(paint.call_count, 3)

    def test_deck_cache_reuse_and_invalidation(self):
        from gui.theme import C
        h = self.h
        h.hud_style = "deck"
        h.muted = True

        def layers():
            h.grab()
            return {name: tile.cacheKey() for name, (_, tile) in h._deck_layers.items()}

        first = layers()
        self.assertEqual(set(first), {"glow", "scale", "metrics"})
        self.tick(.016)
        h._par = (.5, -.5)
        self.assertEqual(layers(), first)
        h.set_readouts(28., 51., "fixture")
        updated = layers()
        self.assertEqual([k for k in updated if first[k] != updated[k]], ["metrics"])
        with patch.object(C, "PRI", "#102030"):
            self.assertTrue(all(updated[k] != key for k, key in layers().items()))
        h.resize(340, 380)
        self.assertTrue(all(first[k] != key for k, key in layers().items()))

    def test_motion_and_heat_limits(self):
        from gui.look import LOOK
        h = self.h
        h.hud_style = "core"
        h.state, h.speaking = "SPEAKING", True
        spin = h._reactor.spin if h._reactor else None
        with patch.dict(LOOK, motion="off"):
            self.tick()
        self.reduced.return_value = True
        self.tick()
        self.assertEqual(h._core_phase, 0.)
        if h._reactor:
            self.assertEqual(h._reactor.spin, spin)
        self.reduced.return_value = False
        with patch.object(h, "_on_screen", return_value=True), patch.object(h, "update") as paint:
            for interval in (33, 100, 250):
                h._tmr.setInterval(interval)
                paint.reset_mock()
                for _ in range(6):
                    self.tick(interval / 1000)
                self.assertEqual(paint.call_count, 6 if interval == 33 else 3)
        self.assertGreater(h._core_phase, 0.)


if __name__ == "__main__":
    main()
