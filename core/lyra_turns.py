"""Coordinate unordered Live input, app requests and response boundaries."""
from time import monotonic

from core.lyra_voice_actions import InputTurn


class ActionTurns:
    """Only a strict match from inputTranscription can request hands-free launch.

    A function call is an untrusted suggestion, never evidence of what the user
    actually said. Tool output, model speech and interim ASR are not input.
    """

    SETTLE = .55
    LATE = 1.25

    def __init__(self, notify, hands_free=False):
        self.notify = notify
        self.hands_free = hands_free is True
        self.words = InputTurn()
        self.reset()

    def reset(self):
        self.words.reset()
        self.last_input = self.closed_at = None
        self.started = self.offered = self.changed = False
        self.previous = self.generated = False
        self.suggestion = self.proposed = self.late_hint = None

    def cancel(self):
        self.words.reset()
        self.late_hint = None
        self.offered = self.changed = True
        self.notify("action_cancelled", None)

    def suggest(self, request):
        if self.changed:
            return
        if self.suggestion or self.offered:
            if not self._agrees(request, self.suggestion or self.proposed):
                self.cancel()
            return
        self.suggestion = request
        self.started = True
        self.poll()

    def add(self, fragment):
        if self.previous:
            self.previous = False
            self.notify("withdraw_action", None)
        if self.offered:
            if not self.changed:
                self.notify("action_changed", None)
                self.changed = True
            return
        self.words.add(fragment)
        self.last_input = monotonic()

    @staticmethod
    def _agrees(hint, request):
        # Workspace numbers are resolved from user input alone. A matching
        # launch hint never changes a move into an open or erases the target.
        return (hint == request or request is not None and
                (request.kind in ("move", "place") and hint.kind=="launch"
                 and hint.app is request.app))

    def _check(self, request):
        if self.suggestion and not self._agrees(self.suggestion, request):
            self.cancel()
            return False
        return True

    def _automatic(self, request):
        return self.hands_free and request and request.kind in ("launch", "launches", "move", "place", "undo_move")

    def poll(self, *, responding=False, generated=False):
        """Offer an early match without waiting for audio playback to finish."""
        self.generated |= generated
        self.started |= responding or generated
        now = monotonic()
        if self.late_hint and self.last_input is None and not self.started and now-self.closed_at >= self.LATE:
            # Wait for unordered transcription before offering a review-only
            # tool suggestion. Never promote a suggestion into input text.
            self.notify("late_suggestion", self.late_hint)
            self.late_hint = self.closed_at = None
            self.previous = True
        if self.offered or self.last_input is None:
            return
        late = (not self.started and self.closed_at is not None
                and 0 <= self.last_input - self.closed_at <= self.LATE)
        if not self.started and not late:
            return
        if now - self.last_input < self.SETTLE and not generated:
            return
        request = self.words.peek()
        if request is None or not self._check(request):
            return
        if late:
            if self.late_hint and not self._agrees(self.late_hint, request):
                self.cancel()
                return
            # A transcript trailing a completed response has ambiguous turn
            # ownership. Qt checks the prior turn's separate speech evidence.
            self.reset()
            self.previous = True
            self.notify("late_action", request)
            return
        direct = self._automatic(request)
        if (direct or request.kind=="end_live") and not self.generated:
            return
        self.offered = True
        self.proposed = request
        self.words.reset()
        self.notify("direct_launch" if direct else "action_ready", request)

    def close(self):
        """Finish at most one action, with fresh speech checked again in Qt."""
        request = None
        missing = not self.offered and not self.words.has_input
        hint = self.suggestion if missing else None
        if missing:
            self.notify("await_input", None)
        elif not self.offered:
            request = self.words.peek()
            if request is None:
                self.notify("action_missed", self.words.issue)
            elif not self._check(request):
                request = None
            elif self._automatic(request):
                self.notify("direct_launch", request)
                self.offered = True
                request = None
        previous = self.offered or request is not None or self.previous
        self.reset()
        self.previous = previous
        if missing:
            self.closed_at = monotonic()
            self.late_hint = hint
        return request
