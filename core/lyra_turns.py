"""One utterance, at most one review. Nothing in here can run a tool."""
from time import monotonic

from core.lyra_voice_actions import InputTurn


class ActionTurns:
    """Coordinate input transcriptions with independent generation/playback events.

    Gemini's inputTranscription is distinct from interimInputTranscription. It
    may arrive in several parts, even after a response. Never read output as
    instructions. A proposal still needs fresh local speech and a human click.
    """

    SETTLE = .55
    LATE = 1.25

    def __init__(self, notify):
        self.notify = notify
        self.words = InputTurn()
        self.reset()

    def reset(self):
        self.words.reset()
        self.last_input = self.closed_at = None
        self.started = self.offered = self.changed = False
        self.previous = False

    def add(self, fragment):
        if self.previous:
            # An ASR suffix can cross a turn boundary. Withdraw the old
            # ticket without discarding fresh audio for the next request.
            self.previous = False
            self.notify("withdraw_action", None)
        if self.offered:
            # A late suffix must invalidate a still-visible approval, never
            # turn an amended transcript into a second action.
            if not self.changed:
                self.notify("action_changed", None)
                self.changed = True
            return
        self.words.add(fragment)
        self.last_input = monotonic()

    def poll(self, *, responding=False, generated=False):
        """Offer a complete match before the assistant finishes *playing*."""
        self.started |= responding or generated
        if self.offered or self.last_input is None:
            return
        now = monotonic()
        late = (not self.started and self.closed_at is not None
                and 0 <= self.last_input - self.closed_at <= self.LATE)
        if not self.started and not late:
            return
        if now - self.last_input < self.SETTLE and not generated:
            return
        request = self.words.peek()
        if request is None:
            return
        if late:
            # The provider already sent turnComplete for this utterance. Its
            # next input belongs to a new turn, not an amendment to wait for.
            # Still withdraw the preceding ticket on any new input.
            self.reset()
            self.previous = True
            self.notify("late_action", request)
            return
        self.offered = True
        self.words.reset()
        self.notify("action_ready", request)

    def close(self):
        """Complete a turn, allowing only a short, speech-bound late reply."""
        request = None
        missing = not self.offered and not self.words.has_input
        if missing:
            self.notify("await_input", None)
        elif not self.offered:
            request = self.words.peek()
            if request is None:
                self.notify("action_missed", self.words.issue)
        previous = self.offered or request is not None or self.previous
        self.reset()
        self.previous = previous
        if missing:
            self.closed_at = monotonic()
        return request
