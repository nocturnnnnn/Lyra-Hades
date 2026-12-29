"""Workers only see Python mailboxes. Qt ownership stays on the GUI thread."""
from collections import deque
from threading import Event, Lock, Thread
from time import monotonic

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QObject, QProcess, QTimer


# 24 kHz mono s16. Limit single events independently of a burst of valid PCM.
MAX_PACKET = 48000 * 10
MAX_BURST = 48000 * 30


class Mailbox:
    """A unique, non-reusable session token. Never stores a QObject or Qt slot."""
    def __init__(self, stop):
        self.stop = stop
        self._items = deque()
        self._lock = Lock()
        self._bytes = 0
        self._overflow = False

    def post(self, *event):
        with self._lock:
            if self.stop.is_set() or self._overflow:
                return
            size = len(event[-1]) if isinstance(event[-1], bytes) else 0
            self._bytes += size
            # Merge consecutive small PCM packets only. Never cross a turn,
            # interruption, caption or other control message.
            if (size and self._bytes <= MAX_BURST and len(event)==2 and event[0]=="audio"
                    and self._items and self._items[-1][0]=="audio"
                    and len(self._items[-1][-1])+size <= 24000):
                self._items[-1] = ("audio", self._items[-1][-1]+event[-1])
                return
            if len(self._items) >= 96 or size > MAX_PACKET or self._bytes > MAX_BURST:
                self._overflow = True
                self._items.clear()
                self._items.append(("end", "Audio delivery backlog. Session stopped."))
                return
            self._items.append(event)

    def take(self):
        with self._lock:
            if self.stop.is_set() or not self._items:
                return None
            event = self._items.popleft()
            if isinstance(event[-1], bytes):
                self._bytes -= len(event[-1])
            return event

    def cancel(self):
        with self._lock:
            self.stop.set()
            self._items.clear()
            self._bytes = 0


class Bridge(QObject):
    """App-owned delivery and child reaping. Idle when no work is outstanding."""
    def __init__(self, app):
        super().__init__(app)
        self.jobs = {}
        self.children_pending = {}
        self.timer = QTimer(self)
        self.timer.setInterval(12)
        self.timer.timeout.connect(self.poll)
        self.deadline = None
        app.aboutToQuit.connect(self.cancel_all)

    def submit(self, name, work, receiver, stop=None):
        # The worker target must close over plain data only. In particular,
        # do not pass a bound Qt signal, widget, or Bridge into the thread.
        box = Mailbox(stop if stop is not None else Event())
        thread = Thread(target=work, args=(box,), name="Lyra-"+name, daemon=True)
        self.jobs[box] = (thread, receiver)
        thread.start()
        if not self.timer.isActive():
            self.timer.start()
        return box

    def retire(self, process):
        # Remove ownership from the departing call before killing the child.
        process.setParent(self)
        if hasattr(process, "state") and process.state()==QProcess.ProcessState.NotRunning:
            process.deleteLater()
            return
        process.kill()
        if not hasattr(process, "state") or process.state()==QProcess.ProcessState.NotRunning:
            process.deleteLater()
            return
        self.children_pending[process] = monotonic()+.75
        if not self.timer.isActive():
            self.timer.start()

    def poll(self):
        now = monotonic()
        for p,deadline in list(self.children_pending.items()):
            if p.state()==QProcess.ProcessState.NotRunning:
                del self.children_pending[p]
                p.deleteLater()
            elif now>=deadline:
                # A slow kernel exit must not keep the high-frequency poll
                # alive. Retain the QObject until Qt has reaped the process.
                del self.children_pending[p]
                p.finished.connect(p.deleteLater)
                p.kill()
        for box,(thread,slot) in list(self.jobs.items()):
            if slot is not None and sip.isdeleted(slot.__self__):
                box.cancel()
            # Check thread state BEFORE draining: a worker can enqueue its
            # final reply in the gap between observing empty and exiting.
            finished = not thread.is_alive()
            for _ in range(24):
                item = box.take()
                if item is None:
                    if finished:
                        del self.jobs[box]
                    break
                slot(*item)
            if box.stop.is_set() and box in self.jobs:
                self.jobs[box] = (thread,None)
        idle = not self.jobs and not self.children_pending
        if idle:
            self.timer.stop()
        if self.deadline is not None and (idle or now>=self.deadline):
            QCoreApplication.quit()

    def cancel_all(self):
        for box in self.jobs:
            box.cancel()

    def quit_when_idle(self):
        self.cancel_all()
        # Never block on a stuck DNS lookup, credential prompt, or native
        # model loader. Such workers retain a cancelled Python mailbox only.
        self.deadline=monotonic()+1.5
        if not self.timer.isActive():
            self.timer.start()


def bridge():
    app = QCoreApplication.instance()
    if not hasattr(app,"_lyra_bridge"):
        app._lyra_bridge = Bridge(app)
    return app._lyra_bridge
