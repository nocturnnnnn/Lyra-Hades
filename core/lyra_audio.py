"""Short-lived duplex PCM metering. No storage, system audio capture or model."""
from collections import deque
from math import sqrt

import numpy as np


def rms(pcm):
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    return sqrt(float(np.dot(samples, samples)) / max(len(samples), 1)) / 32768


def display_level(level):
    # Leave quiet rooms dark, with some headroom for normal speech.
    return min(1., sqrt(max(0., level - .002) * 6.))


def speaker_pcm(pcm, percent, previous=None):
    """Attenuate a mono s16 block. A short ramp avoids clicks on slider moves."""
    if percent == 0:
        return bytes(len(pcm))
    if percent == 100 and previous in (None, 100):
        return pcm
    wave = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    n = min(120, len(wave)) if previous is not None and previous != percent else 0
    if n:
        wave[:n] *= np.linspace(previous / 100., percent / 100., n, dtype=np.float32)
    wave[n:] *= percent / 100.
    return np.rint(wave).astype("<i2").tobytes()


class Playout:
    """Pace 24 kHz mono s16 against Duplex's clock, not a count of Qt ticks.

    The caller checks the combined queue bound before offering each packet.
    Leave the bulk of long answers here, still interruptible and unscaled.
    """
    TICK_MS = 20
    LEAD_MS = 200
    START_MS = 120

    def __init__(self):
        self.pcm = bytearray()
        self.reserve_ms = self.START_MS
        self.first_write_ms = None
        self.gaps = self.max_gap_ms = self.max_feed_delay_ms = 0
        self.peak_bytes = self.written = 0
        self.reset()

    def reset(self):
        self.pcm.clear()
        self.arrival = None
        self.started = False
        self.final = True
        self.last_tick = None

    def offer(self, pcm, now, pending):
        if self.final and not self.pcm:
            self.arrival = now
            self.started = False
        self.final = False
        self.pcm.extend(pcm)
        self.peak_bytes = max(self.peak_bytes, len(self.pcm) + pending)

    def timer(self, now):
        if self.last_tick is not None:
            late = round((now - self.last_tick) * 1000) - self.TICK_MS
            self.max_feed_delay_ms = max(self.max_feed_delay_ms, late)
        self.last_tick = now

    def size(self, now, write_end):
        # Count samples, not floating-point byte fractions. A nominal 20 ms
        # refill must not slip an entire tick because of rounding.
        lead = max(0, round((write_end - now) * 24000))
        if (not self.started and not self.final and not lead
                and len(self.pcm) < self.reserve_ms * 48
                and now < self.arrival + self.reserve_ms / 1000):
            return 0
        count = min(len(self.pcm), max(0, self.LEAD_MS * 24 - lead) * 2)
        if count < self.TICK_MS * 48:
            # Batch fragments, but never strand the last partial frame.
            if count < len(self.pcm) or (not self.final and lead > self.TICK_MS * 24):
                return 0
        return count

    def accepted(self, count, now, write_end):
        """Called only after QProcess accepted the entire write."""
        if not self.started:
            if self.first_write_ms is None:
                self.first_write_ms = round((now - self.arrival) * 1000)
            self.started = True
            self.reserve_ms = max(self.START_MS, self.reserve_ms - self.TICK_MS)
        else:
            gap = round((now - write_end) * 1000)
            if gap > 0:
                self.gaps += 1
                self.max_gap_ms = max(self.max_gap_ms, gap)
                # Adapt the next small opening. Never force a second wait
                # mid-sentence, or hold a short reply past its turn boundary.
                self.reserve_ms = min(self.LEAD_MS, self.reserve_ms + gap)
        del self.pcm[:count]
        self.written += count

    def stats(self):
        """Local timing estimates only. No content or device identifiers.

        Gaps refer to an exhausted feed timeline within a reply, not measured
        hardware underruns. First write starts at the first received PCM.
        """
        return dict(first_write_ms=self.first_write_ms, gap_count=self.gaps,
                    max_gap_ms=self.max_gap_ms, max_feed_delay_ms=self.max_feed_delay_ms,
                    peak_buffer_ms=round(self.peak_bytes / 48), written_ms=round(self.written / 48))


class Duplex:
    """24 kHz playout timeline and conservative, playback-only 16 kHz echo gate.

    PipeWire stdin is a stream. A successful write (or a server turn boundary)
    need not coincide with the moment audio is heard. Keep a bounded reference
    to align levels and distinguish a delayed, attenuated copy from new speech.
    """
    LATENCY = .065
    TAIL = .115
    MAX_SECONDS = 10

    def __init__(self):
        self.frames = deque()
        self.echo_blocks = self.quiet_blocks = self.noise_blocks = 0
        self.background = .001
        self.reset()

    def reset(self):
        self.frames.clear()
        self.end = -100.
        self.near_speech = 0.
        self.input_level = 0.
        self.last_input = -100.
        self.last_voice = -100.
        self.last_speech = -100.
        self.voiced_span = 0.

    def _prune(self, now):
        while self.frames and self.frames[0][1] < now - .50:
            self.frames.popleft()

    def enqueue(self, pcm, now):
        start = max(now + self.LATENCY, self.end)
        if start + len(pcm)/48000 - now > self.MAX_SECONDS + self.LATENCY:
            return False
        self._prune(now)
        # A packet can hold many frames. Keep the reference bounded even with
        # pathological single-sample packets.
        if len(self.frames)+(len(pcm)+959)//960 > 1024:
            return False
        for i in range(0, len(pcm), 960):
            part = pcm[i:i+960]
            stop = start + len(part)/48000
            self.frames.append((start, stop, rms(part), part))
            start = stop
        self.end = start
        return True

    def playing(self, now):
        return now < self.end + self.TAIL

    def levels(self, now):
        self._prune(now)
        out = 0.
        for start,stop,level,_ in self.frames:
            if start > now:
                break
            if now < stop:
                out = level
                break
        mic = self.input_level if now-self.last_input < .15 else 0.
        return display_level(mic), display_level(out)

    def _without_echo(self, block, now):
        # Compare both streams at 8 kHz. Search the recent delay window instead
        # of assuming a fixed speaker-to-mic lag. Do not suppress double-talk
        # merely because both streams are loud.
        if len(block) < 128:
            return block
        reference = bytearray()
        for start,stop,_,part in self.frames:
            if start > now + .08:
                break
            if stop >= now - .42:
                reference.extend(part)
        ref = np.frombuffer(reference,dtype="<i2")[::3].astype(np.float32)
        mic = np.frombuffer(block,dtype="<i2")[::2].astype(np.float32)
        if len(ref)<len(mic):
            return block
        corr = np.correlate(ref,mic,mode="valid")
        energy = np.empty(len(ref)+1,dtype=np.float64)
        energy[0] = 0.
        np.cumsum(ref*ref,dtype=np.float64,out=energy[1:])
        window = energy[len(mic):]-energy[:-len(mic)]
        power = float(np.dot(mic,mic))
        # Sound-card gain and automatic gain control can make the return
        # louder than the reference. Require a tighter waveform match there
        # and on short packets, rather than assuming the level proves speech.
        scores = corr*corr / np.maximum(power*window, 1.)
        scores[window <= power*.04] = 0.
        lag = int(np.argmax(scores))
        threshold = .97 if len(block) < 320 else (.83 if window[lag] > power*1.1 else .92)
        if scores[lag] <= threshold**2:
            return block

        self.echo_blocks += 1
        # A quieter caller under a loud return can still match the speaker
        # almost perfectly. Remove the estimated echo, then preserve distinct
        # voiced energy instead of blanking the caller along with the echo.
        if len(block)>=320 and scores[lag] < .97:
            src = np.frombuffer(reference, dtype="<i2", offset=lag*6).astype(np.float32)
            signal = np.frombuffer(block, dtype="<i2").astype(np.float32)
            if len(src) >= (len(signal)*3+1)//2:
                aligned = np.empty_like(signal)
                aligned[::2] = src[::3][:len(signal[::2])]
                n = len(signal)//2
                aligned[1::2] = (src[1::3][:n]+src[2::3][:n])*.5
                residual = signal - aligned * (corr[lag]/window[lag])
                energy = float(np.dot(residual,residual))
                if (energy > len(signal)*(32768*.007)**2 and
                        np.dot(residual[1:],residual[:-1]) > energy*.55):
                    return np.clip(residual,-32768,32767).astype("<i2").tobytes()
        return bytes(len(block))

    @staticmethod
    def _noise(block, level):
        # Reject isolated taps and low, unvoiced broadband noise. Only apply
        # during playout and preserve consonants once speech has begun.
        if len(block) < 320:
            return False
        x = np.frombuffer(block, dtype="<i2").astype(np.float32)
        energy = float(np.dot(x, x))
        if float(np.max(np.abs(x)))**2 > .38 * energy:
            return True
        return level < .025 and abs(float(np.dot(x[1:], x[:-1]))) < .20 * energy

    def filter_input(self, block, now):
        level = rms(block)
        if now-self.last_input > .10:
            self.near_speech = self.voiced_span = 0.
        self.last_input = now
        # Keep time continuous for remote VAD. No hard gate during normal
        # listening, so the start of a quiet reply isn't thrown away.
        if now >= self.end + .24 and level < .012:
            # Learn steady, low room noise only between responses. A capped,
            # slow rise avoids learning a spoken phrase as the noise floor.
            rate = min(1., len(block)/32000 * (5 if level < self.background else .7))
            self.background += (level-self.background)*rate
        if now < self.end + .24:
            if level < min(.008, max(.003, self.background*1.6)):
                self.quiet_blocks += 1
                level = 0.
                block = bytes(len(block))
            else:
                filtered = self._without_echo(block,now)
                if filtered is not block:
                    block, level = filtered, rms(filtered)
                if level and now - self.last_voice > .14 and self._noise(block, level):
                    self.noise_blocks += 1
                    level = 0.
                    block = bytes(len(block))
        # Sustained quiet voiced input should still interrupt. Compare the
        # echo-filtered signal to the room floor, never to speaker loudness.
        self.input_level = level
        strong = level > max(.009, min(.014, self.background * 2.2))
        soft = level > max(.0035, min(.009, self.background * 1.8))
        if strong or (soft and not self._noise(block, level)):
            self.voiced_span += len(block)/32000
            if self.voiced_span >= .04:
                self.last_speech = now
        else:
            self.voiced_span = 0.
        if strong:
            self.near_speech += len(block)/32000
            self.last_voice = now
        else:
            self.near_speech = 0.
        return block
