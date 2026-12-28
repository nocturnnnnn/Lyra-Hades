"""On-demand public Google AI Studio samples. No Gemini session or recording."""
from functools import lru_cache, partial
import http.client
import io
from threading import BoundedSemaphore
from time import monotonic
import wave

from PyQt6.QtCore import QObject, QProcess, QTimer

from core.lyra_audio import speaker_pcm
from core.personas import LIVE_VOICES
from gui.lyra_call import allowed, pcm_command
from gui.lyra_workers import bridge
from memory.config_manager import get_output_device


# A stopped HTTPS read can still be winding down during a quick A/B switch.
_fetch_slots = BoundedSemaphore(2)


@lru_cache(maxsize=8)
def sample_pcm(voice):
    """Only named, short mono clips from the fixed public host. Cache in RAM."""
    if voice not in LIVE_VOICES:
        raise ValueError("Unknown preset")
    connection = http.client.HTTPSConnection("www.gstatic.com", timeout=5)
    try:
        connection.request("GET", f"/aistudio/voices/samples/{voice}.wav")
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("Sample unavailable")
        data = response.read(288001)
    finally:
        connection.close()
    if len(data) > 288000:
        raise ValueError("Oversized sample")
    with wave.open(io.BytesIO(data), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 24000):
            raise ValueError("Unsupported sample format")
        count = wav.getnframes()
        if not 0 < count <= 144000:
            raise ValueError("Invalid sample length")
        pcm = wav.readframes(count)
        if len(pcm) != count * 2:
            raise ValueError("Incomplete sample")
        return pcm


class VoicePreview(QObject):
    """One output-only player shared by both pickers. Only the GUI owns Qt."""
    def __init__(self, home):
        super().__init__(home)
        self.home = home
        self.panel = self.job = self.player = None
        self.guard = QTimer(self)
        self.guard.setInterval(150)
        self.guard.timeout.connect(self.check)

    def attach(self, panel):
        panel.preview_closed.connect(self.stop)
        for name, button in panel.preview_buttons.items():
            button.clicked.connect(partial(self.toggle, name))
            panel.voice_pickers[name].currentTextChanged.connect(lambda _: self.stop())

    def check(self):
        if self.panel is None:
            return False
        if self.home.call or self.home._lock_screen.isVisible() or not self.panel.isVisible() or self.home.isMinimized():
            self.stop("End Live or wake listening before previewing.")
        elif monotonic() >= self.deadline:
            self.stop("Preview timed out. Check network or audio output.")
        elif not allowed():
            self.stop("Paused. Check the screen lock or CPU temperature.")
        return self.panel is not None

    def toggle(self, name):
        same = self.panel is not None and self.name == name
        self.stop()
        if same:
            return
        self.panel = panel = self.home._customize_overlay
        self.name = name
        self.deadline = monotonic() + 10
        if not self.check():
            return
        if self.home._voice_control.level_for(name) == 0:
            self.stop(f"Raise {name.title()}’s voice volume to hear a preview.")
            return
        voice = panel.voice_pickers[name].currentText()
        self.voice = voice
        panel.preview_buttons[name].setText("■  STOP")
        panel.preview_buttons[name].setAccessibleName("Stop preview")
        panel.preview_status.setText(f"Loading {voice}…")
        self.guard.start()

        def fetch(box):
            if box.stop.is_set():
                return
            if not _fetch_slots.acquire(blocking=False):
                box.post("Still loading earlier samples. Try again shortly.", None)
                return
            try:
                box.post("", sample_pcm(voice))
            except Exception:
                box.post("Sample unavailable. Check your connection.", None)
            finally:
                _fetch_slots.release()

        self.job = bridge().submit("Preview", fetch, self.play)

    def play(self, error, pcm):
        if not self.check():
            return
        if not pcm:
            self.stop(error)
            return
        volume = self.home._voice_control.level_for(self.name)
        if not volume:
            self.stop("Voice volume is muted.")
            return
        self.panel.preview_status.setText(f"Playing {self.voice}  ·  {volume}%")
        self.deadline = monotonic() + 8
        self.player = player = QProcess(self)
        player.errorOccurred.connect(self.failed)
        player.finished.connect(self.finished)
        player.start(*pcm_command(False, get_output_device()))
        if self.player is not player:
            return
        if player.write(speaker_pcm(pcm, volume)) != len(pcm):
            self.stop("Check your speaker in Audio Devices.")
        else:
            player.closeWriteChannel()

    def failed(self):
        if self.sender() is self.player:
            self.stop("Check your speaker in Audio Devices.")

    def finished(self, code, status):
        if self.sender() is self.player:
            self.stop("" if code == 0 else "Check your speaker in Audio Devices.")

    def stop(self, message=""):
        if self.panel is None:
            return
        panel, self.panel = self.panel, None
        self.guard.stop()
        if self.job:
            self.job.cancel()
            self.job = None
        if self.player:
            player, self.player = self.player, None
            bridge().retire(player)
        panel.preview_buttons[self.name].setText("▶  PREVIEW")
        panel.preview_buttons[self.name].setAccessibleName(f"Preview {self.name.title()} voice")
        panel.preview_status.setText(message or panel.preview_hint)
