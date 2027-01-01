"""Explicit, visible PipeWire call. Audio stays in bounded in-memory queues."""
import asyncio
from collections import deque
import json
import os
from pathlib import Path
import socket
import subprocess
from threading import Event
from time import monotonic

from PyQt6.QtCore import QObject,QProcess,Qt,QTimer
from gui.lyra_workers import bridge, MAX_PACKET, MAX_BURST
from PyQt6.QtWidgets import QDialog,QComboBox,QFormLayout,QDialogButtonBox,QLabel
from core import lyra_transport as api
from core.lyra_audio import Duplex, Playout, speaker_pcm, rms
from core.lyra_voice_actions import MAX_AGE
from memory import config_manager as config


def devices():
    rows={"Audio/Source":{}, "Audio/Sink":{}}
    result=subprocess.run(["/usr/bin/pw-dump"],capture_output=True,timeout=2,check=True)
    for item in json.loads(result.stdout):
        props=item.get("info",{}).get("props",{})
        kind=props.get("media.class")
        name=props.get("node.name")
        if kind in rows and name and item.get("type")=="PipeWire:Interface:Node":
            rows[kind][name]=props.get("node.description") or name
    return rows


def validate_devices(targets):
    try:
        rows=devices()
    except Exception:
        raise api.Problem("Cannot query PipeWire. Check the desktop audio service.") from None
    for target,kind,label in zip(targets,("Audio/Source","Audio/Sink"),("Microphone","Speaker")):
        if not rows[kind] or (target and target not in rows[kind]):
            raise api.Problem(label+" unavailable. Choose a current device in Audio devices.")


def pcm_command(record,target):
    opts=["--raw","--format=s16","--channels=1","--rate="+("16000" if record else "24000")]
    opts.append("--latency=40ms")
    if target:
        # Never let a disconnected headset silently move to another device.
        opts.extend(["--target="+target,"--properties={ node.dont-fallback = true node.dont-reconnect = true }"])
    return ("/usr/bin/pw-record" if record else "/usr/bin/pw-play"),opts+["-"]


def audio_error(stderr):
    # Never put raw native diagnostics (paths, node names, arbitrary data) in the HUD.
    for token,message in ((b"filename or -","missing stream argument"),
            (b"permission denied","permission denied"),(b"not permitted","permission denied"),
            (b"no such file","device or service missing"),(b"no target","device disconnected"),
            (b"not found","device or service missing"),(b"busy","device busy"),
            (b"connection refused","PipeWire offline"),(b"broken pipe","stream disconnected"),
            (b"invalid argument","unsupported audio configuration"),
            (b"unknown option","unsupported PipeWire option")):
        if token in stderr.lower():
            return message
    return "stream closed unexpectedly"


def choose_devices(window):
    try:
        rows=devices()
    except Exception:
        window._log.append_log("SYS: PipeWire unavailable. Check the desktop audio service.")
        return
    dialog=QDialog(window)
    dialog.setWindowTitle("Audio devices")
    form=QFormLayout(dialog)
    form.addRow(QLabel("Local PipeWire devices · no recording during selection"))
    boxes=[]
    for label,kind,current in (("Microphone","Audio/Source",config.get_input_device()),
                               ("Speaker","Audio/Sink",config.get_output_device())):
        box=QComboBox()
        box.addItem("System default","")
        for name,description in rows[kind].items():
            box.addItem(description,name)
        if current and box.findData(current)<0:
            box.addItem("Unavailable · choose another device",current)
        box.setCurrentIndex(max(0,box.findData(current)))
        form.addRow(label,box)
        boxes.append(box)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec():
        config.update_config(input_device=boxes[0].currentData(),output_device=boxes[1].currentData())
        window._log.append_log("SYS: Audio devices saved for the next call.")


def allowed():
    return safety_reason() is None


def safety_reason():
    try:
        path=Path(os.environ["XDG_RUNTIME_DIR"])/"hypr"/os.environ["HYPRLAND_INSTANCE_SIGNATURE"]/".socket.sock"
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(.05)
            s.connect(str(path))
            s.sendall(b"j/locked")
            if json.loads(s.recv(512)).get("locked") is not False:
                return "Screen locked or lock status unavailable."
    except (OSError,KeyError,ValueError,AttributeError):
        return "Cannot verify the Hyprland lock state."
    try:
        for sensor in Path("/sys/class/hwmon").glob("hwmon*"):
            if (sensor/"name").read_text().strip()=="k10temp":
                value=int((sensor/"temp1_input").read_text())
                if value>=88000:
                    return f"CPU {value/1000:.1f} °C · Live limit 88 °C. Let it cool before restarting."
                if value>0:
                    return None
    except (OSError,KeyError,ValueError,AttributeError):
        pass
    return "CPU temperature sensor unavailable."


async def _cancellable_stream(grant,mic,box):
    # Even setup and websocket connect can be awaiting I/O when the user
    # hangs up. Cancel from inside the worker loop; Qt never touches asyncio.
    task=asyncio.create_task(api.stream(grant,mic,box.post,box.stop))
    try:
        while not task.done() and not box.stop.is_set():
            await asyncio.wait((task,),timeout=.04)
        if task.done():
            await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)


class Call(QObject):

    def __init__(self,window,grant):
        super().__init__(window)
        self.window=window
        self.grant=grant
        self.expires=grant.expires if grant else monotonic()+900
        self.done=Event()
        self.duplex=Duplex()
        self.speaking=False
        self.reconnected=False
        self.manual=True
        self.started=monotonic()
        self.notice=False
        self.remote_interrupts=0
        self.unmatched=0
        self.preserved=0
        self.playing_since=None
        self.draining=False
        self.last_barge=-100.
        self.transport_closed=Event()
        self.review=None
        self.speech_at=self.late_speech=None
        self.proposals=self.approved=self.missed=0
        self.input_pending=self.late_matches=0
        self.direct_count=self.tool_count=0
        self.launch_history=deque(maxlen=8)
        self.queued_launch=None
        self.launch_delay=QTimer(self)
        self.launch_delay.setSingleShot(True)
        self.launch_delay.timeout.connect(self._run_direct)
        self.meter=QTimer(self)
        self.meter.timeout.connect(self.tick)
        self.mic=deque(maxlen=20)
        self.rec=self.player=None
        self.skip=False
        self.reply_open=False
        self.caption=""
        self.targets=(config.get_input_device(),config.get_output_device())
        self.partial=b""
        self.input_tail=b""
        self.playout=Playout()
        self.output=self.playout.pcm
        self.gain=None
        self.feed=QTimer(self)
        self.feed.setTimerType(Qt.TimerType.PreciseTimer)
        self.feed.setInterval(self.playout.TICK_MS)
        self.feed.timeout.connect(self._feed)
        self.capturing=False
        self.warmup=QTimer(self)
        self.warmup.setSingleShot(True)
        self.warmup.timeout.connect(self.no_input)
        self.guard=QTimer(self)
        self.guard.timeout.connect(self.check)
        self.job=None
        self.phase="idle"

    def current(self):
        return not self.done.is_set() and self.window.call is self

    def begin(self):
        if self.phase!="idle" or not self.current():
            return False
        self.phase="connecting"
        self.check()
        return self.current()

    def check(self):
        if not self.current():
            return
        if monotonic()>=self.expires:
            self.end("Session expired at the 15-minute limit. Press F4 for a new call.")
            return
        if (not self.window.isVisible() or self.window.isMinimized()) and not self.background_active():
            self.end("Call stopped · no visible dashboard or tray indicator.")
        elif not allowed():
            self.end("Safety stop · "+(safety_reason() or "Safety check interrupted."))

    def background_active(self):
        tray=getattr(self.window,"background",None)
        return bool(tray and tray.active(self))

    def start(self):
        if not self.begin():
            return
        if not self.grant:
            self.end("No Live session authorized.")
            return
        self.guard.start(180)
        self.window._log.append_log("SYS: Connecting · microphone off · F4 cancels")
        grant,targets,mic,closed=self.grant,self.targets,self.mic,self.transport_closed
        def run(box):
            reason=api.live_failure(1000)
            try:
                validate_devices(targets)
                if not box.stop.is_set():
                    asyncio.run(_cancellable_stream(grant,mic,box))
            except api.LiveProblem as e:
                reason=api.LiveProblem(e.kind,str(e))
            except api.Problem as e:
                reason=str(e)
            except Exception:
                reason="Unexpected Live error. Check Gemini setup."
            finally:
                closed.set()
                if monotonic()>=grant.expires:
                    reason="Session expired at the 15-minute limit. Press F4 for a new call."
                box.post("end",reason)
        self.job=bridge().submit("Live",run,self.handle,self.done)

    def device(self,record):
        p=QProcess(self)
        p.diagnostic=b""
        command,opts=pcm_command(record,self.targets[0 if record else 1])
        p.connections=[]
        def bind(signal,slot):
            p.connections.append((signal,signal.connect(slot)))
        bind(p.readyReadStandardError,lambda: self.diagnostic(p))
        bind(p.errorOccurred,lambda error: self.process_error(p,error))
        bind(p.finished,lambda code,status: self.failed(p,code))
        if record:
            self.rec=p
            self.warmup.start(4000)
            self.window._file_hint.setText("Opening microphone · F4 cancels")
            self.phase="opening"
            bind(p.readyReadStandardOutput,self.capture)
        else:
            self.player=p
        p.start(command,opts)
        return p

    def diagnostic(self,p):
        if p is self.rec or p is self.player:
            tail=bytes(p.readAllStandardError())[-1024:]
            p.diagnostic=(p.diagnostic+tail)[-1024:]

    def no_input(self):
        if not self.capturing and not self.done.is_set():
            self.end("No microphone samples received. Check Audio devices and PipeWire routing.")

    def process_error(self,p,error):
        if error==QProcess.ProcessError.FailedToStart:
            self.failed(p,None)
        elif error in (QProcess.ProcessError.ReadError,QProcess.ProcessError.WriteError):
            self.failed(p,None,"stream I/O error")
        # A crashed child also emits finished, with its exit code.

    def failed(self,p,code,detail="could not start PipeWire client"):
        if self.done.is_set() or (p is not self.rec and p is not self.player):
            return
        self.diagnostic(p)
        which="Microphone" if p is self.rec else "Speaker"
        if code is not None:
            detail=f"{audio_error(p.diagnostic)} (exit {code})"
        self.end(f"{which} · {detail}. Check Audio devices.")

    def capture(self):
        if not self.rec or not self.current():
            return
        data=self.partial+bytes(self.rec.readAllStandardOutput())
        size=len(data) & ~1
        self.partial=data[size:]
        if not size:
            return
        if not self.capturing:
            self.check()
            if self.done.is_set():
                return
            self.phase="active"
            self.capturing=True
            self.warmup.stop()
            self.meter.start(33)
            self.on_listening()
        self.samples(data[:size])

    def on_listening(self):
        self.window._set_muted(False)
        if hasattr(self.window,"background"):
            self.window.background.start(self)
        extra=" · reply excerpts on" if self.grant.voice_notes else ""
        if self.grant.voice_actions:
            extra+=" · hands-free apps" if self.grant.hands_free else " · voice actions by approval"
        else:
            extra+=" · voice actions off"
        state="Live · mic stays on in tray" if self.background_active() else api.LIVE+" · mic on"
        self.window._file_hint.setText(state+extra+" · F4 ends call")
        self.window._mute_btn.set_look("mic","END CALL","RED")

    def can_review(self):
        return (self.current() and self.grant is not None and self.grant.voice_actions is True
                and self.grant.confirmed_free is True and self.grant.model==api.LIVE
                and self.grant.digest and self.grant.digest==self.window.digest
                and not self.reconnected and not self.transport_closed.is_set()
                and self.grant.role.name==self.window._assistant_name and not self.notice
                and self.phase=="active" and self.capturing and self.rec is not None
                and not self.window._muted
                and ((self.window.isVisible() and not self.window.isMinimized()) or self.background_active())
                and monotonic()<self.expires)

    def _cancel_launch(self):
        self.launch_delay.stop()
        self.queued_launch=None

    def cancel_review(self):
        self._cancel_launch()
        self.speech_at=self.late_speech=None
        if self.review is not None:
            self.review.dismiss("cancelled")

    def _direct_allowed(self):
        return (self.can_review() and self.grant.hands_free is True
                and self.window._direct_apps and not self.window.pending
                and not self.skip and self.review is None
                and api.hands_free_saved(self.grant.digest))

    def _action_access(self,request):
        if request.kind=="undo_move":
            return self.window.spaces.windows.undo_token
        if request.kind=="move" and request.app is None:
            return self.window._recent_app
        return None

    def _queue_direct(self,request):
        from core.lyra_voice_actions import Request
        from gui.lyra_action_review import describe
        if (type(request) is not Request or request.kind not in ("launch","launches","move","place","undo_move")
                or not request.valid() or self.queued_launch or not self.can_review()):
            return
        now=monotonic()
        if self.speech_at is None or not 0<=now-self.speech_at<=MAX_AGE:
            self.window.local_actions.update_state("No recent speech match. Please repeat the app name.")
            return
        if (not self._direct_allowed() or
                (len(self.launch_history)==self.launch_history.maxlen and now-self.launch_history[0][0]<60)):
            self.finish_request(request)
            return
        at,self.speech_at=self.speech_at,None
        if any(req==request and now-t<2 for t,req in self.launch_history):
            self.window.local_actions.update_state("Repeated launch skipped.")
            return
        try:
            recent=self._action_access(request)
            target=describe(request,recent)
        except (api.Problem,OSError,ValueError,RuntimeError):
            self.window.local_actions.update_state("No verified move to undo." if request.kind=="undo_move"
                                                   else "Cannot verify the app. Try naming it explicitly.")
            return
        self.queued_launch=(request,at,target,recent)
        # Let a trailing correction, cancellation, mute or Esc withdraw the
        # request before starting a process. No sleeps on the GUI thread.
        self.launch_delay.start(400)

    def _run_direct(self):
        from gui.lyra_action_review import describe
        entry=self.queued_launch
        self._cancel_launch()
        if not entry or not self.current():
            return
        request,at,target,recent=entry
        self.check()
        if not self._direct_allowed() or not 0<=monotonic()-at<=MAX_AGE:
            return
        try:
            current=self._action_access(request)
            if request.kind=="move" and request.app is None and recent:
                recent=recent.confirmed(current)
            if describe(request,recent)!=target or recent is not current:
                raise api.Problem("Target changed.")
        except (api.Problem,OSError,ValueError,RuntimeError):
            self.window.local_actions.update_state("App changed or unavailable. Nothing opened.")
            return
        self.launch_history.append((monotonic(),request))
        self.direct_count+=1
        self.window._log.append_log("SYS: Hands-free · direct app request matched.")
        if request.kind in ("place","move","undo_move"):
            self.window._place(request,recent,self)
        else:
            self.window._launch_apps(request.apps or (request.app,))

    def finish_request(self,request):
        # Consume the speech evidence even on ordinary or rejected turns.
        at,self.speech_at=self.speech_at,None
        if (request is None or at is None or self.skip or self.review is not None
                or not self.can_review()):
            return
        if not 0<=monotonic()-at<=MAX_AGE:
            self.window.local_actions.update_state("Voice command expired. Please repeat it.")
            return
        if getattr(request,"kind",None)=="end_live" and request.valid():
            self.end("You ended the call by voice.")
            return
        from gui.lyra_action_review import ActionReview,describe
        if not self.window.isVisible() or self.window.isMinimized():
            self.window.local_actions.update_state("Return to the dashboard and repeat to review.")
            return
        access=self._action_access(request)
        if getattr(request, "kind", None) in ("project", "draft"):
            from core.hades_workspace import stored
            if self.grant.role.name!="HADES" or not (access:=stored()):
                hint="End Live, then choose a project in Hades."
                self.window.local_actions.update_state(hint)
                self.window._log.append_log("SYS: "+hint)
                return
            if request.kind=="draft" and self.window._input.text():
                self.window._log.append_log("SYS: Keep your current draft or clear it before requesting a new one.")
                return
        try:
            description=describe(request,access)
        except (api.Problem,OSError,ValueError,RuntimeError):
            self.window.local_actions.update_state("Voice target unavailable. Check Apps or the linked project.")
            self.window._log.append_log("SYS: Voice action unsupported or app unavailable.")
            return
        self.proposals+=1
        self.window.local_actions.update_state("Review the exact action in Command.")
        self.review=ActionReview(self,request,description,access)
        self.review.show()

    def samples(self,data):
        now=monotonic()
        # PipeWire can split one sound into arbitrarily small packets. Keep
        # a fixed 20 ms analysis window around playback and its acoustic tail.
        # Outside playback retain the direct path, including the first sample.
        filtering=bool(self.output) or now < self.duplex.end + .24
        data=self.input_tail+data
        self.input_tail=b""
        step=640 if filtering else 1280
        data=data[-step*self.mic.maxlen:]
        end=len(data)
        if filtering:
            end-=end%step
            self.input_tail=data[end:]
        for i in range(0,end,step):
            part=data[i:i+step]
            at=now-(len(data)-i-len(part))/32000
            self.mic.append(self.duplex.filter_input(part,at))
            if (self.grant.voice_actions and self.duplex.last_speech==at
                    and self.duplex.voiced_span>=.08):
                if self.review is not None or self.queued_launch:
                    self.cancel_review()
                self.late_speech=None
                self.speech_at=at
            # Do not wait for a round trip, even during an open server turn.
            if ((self.speaking or self.output)
                    and (self.duplex.near_speech>=.08 or self.duplex.voiced_span>=.10)):
                self.last_barge=at
                self.interrupt()
                # Interrupting playback drops the previous approval. The
                # newly detected speaker still needs to be able to ask for one.
                if self.grant.voice_actions:
                    self.speech_at=at

    def _feed(self):
        self.playout.timer(monotonic())
        self._play()

    def _drain(self):
        self.playout.final=True
        if self.output:
            self._play()

    def _play(self):
        if not self.current() or not self.player or not self.output:
            self.feed.stop()
            return
        now=monotonic()
        write_end=self.duplex.end-self.duplex.LATENCY
        size=self.playout.size(now,write_end)
        if size:
            volume=getattr(self.window,"voice_volume",55)
            if type(volume) is not int or not 0<=volume<=100:
                volume=55
            data=speaker_pcm(bytes(self.output[:size]),volume,self.gain)
            if self.player.write(data)!=len(data):
                self.end("Speaker write failed. Check Audio devices.")
                return
            if not self.current():
                return
            now=monotonic()
            self.playout.accepted(size,now,write_end)
            self.gain=volume
            # Meter and echo reference start at the accepted write. Audio
            # still in pre-roll cannot be the source of a microphone echo.
            if not self.duplex.enqueue(data,now):
                self.end("Playback backlog. Call stopped.")
                return
            if not self.speaking:
                self.speaking=True
                self.playing_since=now
            # Queued digital silence (or zero gain) is not audible speech.
            if not self.window.hud.speaking and rms(data) > .002:
                self.window._apply_state("SPEAKING")
        if not self.output:
            self.feed.stop()
        elif not self.feed.isActive():
            self.playout.last_tick=now
            self.feed.start()

    def _levels(self,mic,out):
        self.window.hud.set_audio_levels(mic,out)

    def tick(self):
        if not self.current():
            return
        now=monotonic()
        self._levels(*self.duplex.levels(now))
        if self.speaking and not self.duplex.playing(now):
            if self.output or (self.player and self.player.bytesToWrite()):
                return
            # Keep the speaking state through short gaps between audio packets.
            if self.reply_open and now < self.duplex.end+.38:
                return
            self.speaking=False
            self.playing_since=None
            self.draining=False
            if self.capturing:
                self.window._apply_state("LISTENING")

    def interrupt(self):
        if not self.current():
            return
        self.cancel_review()
        if hasattr(self.window, '_cancel_placement'):
            self.window._cancel_placement(self)
        if self.phase=="connecting":
            self.end("Connection cancelled.")
            return
        # A completed turn can still have buffered playback. Dropping that
        # audio must not discard the first response to the next question.
        self.skip=self.reply_open
        self.caption=""
        self.draining=False
        self.playing_since=None
        self.kill("player")
        self.speaking=False
        self.duplex.reset()
        self._levels(0.,0.)
        self.window._apply_state("LISTENING" if self.capturing else "MUTED")

    def handle(self,kind,data):
        if not self.current():
            return
        if kind=="ready":
            self.check()
            if self.current() and not self.rec:
                self.device(True)
        elif kind=="app_request":
            self.tool_count+=1
        elif kind=="direct_launch":
            self._queue_direct(data)
        elif kind=="action_cancelled":
            self.cancel_review()
            self.window.local_actions.update_state("App request cancelled or inconsistent. Nothing opened.")
        elif kind=="action_ready":
            self.finish_request(data)
        elif kind=="withdraw_action":
            self._cancel_launch()
            if self.review is not None:
                self.review.dismiss("input changed")
        elif kind=="action_changed":
            self.cancel_review()
            self.window.local_actions.update_state("Request changed. Please repeat the command.")
        elif kind=="action_missed" and self.can_review() and self.speech_at is not None:
            self.missed+=1
            if data=="expired":
                self.window.local_actions.update_state("Voice command expired. Please repeat it.")
        elif kind=="await_input":
            # ASR can trail turnComplete. Do not let it consume a new utterance.
            self.late_speech=None
            if self.can_review() and self.speech_at is not None and not self.skip:
                self.late_speech=(self.speech_at,monotonic())
                self.input_pending+=1
        elif kind in ("late_action","late_suggestion"):
            late,self.late_speech=self.late_speech,None
            if late and self.speech_at is None and 0<=monotonic()-late[1]<=2.1:
                self.speech_at=late[0]
                if kind=="late_action":
                    self.late_matches+=1
                if (kind=="late_action" and self.grant.hands_free and
                        getattr(data,"kind","") in ("launch","launches","move","place","undo_move")):
                    self._queue_direct(data)
                else:
                    self.finish_request(data)
            elif self.can_review():
                self.window.local_actions.update_state("Could not match the turn. Please repeat the command.")
        elif kind=="caption" and self.grant.voice_notes and not self.skip:
            self.reply_open=True
            self.caption=(self.caption+data)[:1200]
        elif kind=="audio" and not self.skip:
            if self.draining:
                # A subsequent response must never play behind an old tail.
                self.interrupt()
                self.skip=False
            self.reply_open=True
            if not self.player:
                self.device(False)
            if not self.current():
                return
            now=monotonic()
            ahead=max(0.,self.duplex.end-now-self.duplex.LATENCY)
            pending=max(self.player.bytesToWrite(),int(ahead*48000))
            if not data or len(data)>MAX_PACKET or len(data)%2:
                self.end("Invalid audio packet or playback backlog. Call stopped.")
                return
            if pending+len(self.output)+len(data)>MAX_BURST:
                self.interrupt()
                self.window._log.append_log("SYS: Playback queue full. Reply skipped. Live is still connected.")
                return
            if not self.speaking and not self.output:
                self.duplex.near_speech=self.duplex.voiced_span=0.
            self.playout.offer(data,now,pending)
            self._play()
        elif kind=="notice":
            self.cancel_review()
            self.notice=True
            self.window._file_hint.setText("Gemini is closing this connection soon · F4 ends call")
            self.window._log.append_log("SYS: Gemini sent a connection expiry notice.")
        elif kind=="interrupt":
            # A server acknowledgement of a recent *local* barge-in can
            # trail its last syllable. Preserve only that new evidence.
            barge=self.speech_at
            self.cancel_review()
            self.remote_interrupts+=1
            now=monotonic()
            since=self.playing_since
            if since is None and self.output:
                since=self.playout.arrival
            heard=max(self.duplex.last_speech,self.last_barge)
            recent=now-heard<=.55 and (since is None or heard>=since)
            if not recent:
                self.unmatched+=1
            # The server has stopped generating either way. Preserve only
            # already delivered audio when current mic samples show silence.
            if (not recent and self.capturing and since is not None
                    and self.duplex.last_input>=since+self.duplex.LATENCY
                    and now-self.duplex.last_input<=.15 and not self.skip):
                self.draining=True
                self.preserved+=1
                self._drain()
            elif self.phase!="connecting":
                self.interrupt()
            if (barge is not None and self.last_barge<=barge<=now
                    and now-self.last_barge<=.55 and self.can_review()):
                self.speech_at=barge
            self.caption=""
            self.reply_open=False
            self.skip=False
        elif kind=="turn":
            self._drain()
            if not self.current():
                return
            self.finish_request(data)
            if not self.current():
                return
            self.reply_open=False
            if self.grant.voice_notes and self.caption.strip() and not self.skip:
                self.window.recent.add(self.grant.role,self.caption.strip())
            self.caption=""
            self.skip=False
            if self.capturing and not self.speaking:
                self.window._apply_state("LISTENING")
        elif kind=="end":
            self.end(data)

    def kill(self,attr):
        if attr=="player":
            self.feed.stop()
            self.playout.reset()
            self.gain=None
        p=getattr(self,attr)
        setattr(self,attr,None)
        if p:
            for signal,connection in p.connections:
                signal.disconnect(connection)
            p.connections.clear()
            bridge().retire(p)

    def end(self,reason="Call ended."):
        failure=reason if isinstance(reason,api.LiveProblem) else None
        reason=str(reason)
        # Transport cancellation can precede local cleanup on application quit.
        if self.phase=="ended":
            return
        active=self.window.call is self
        self.phase="ended"
        self.cancel_review()
        if self.job:
            self.job.cancel()
        self.done.set()
        self.caption=""
        self.guard.stop()
        self.meter.stop()
        self.duplex.reset()
        self.warmup.stop()
        self.capturing=False
        self.speaking=False
        self.partial=b""
        self.input_tail=b""
        self.kill("rec")
        self.kill("player")
        self.mic.clear()
        self.deleteLater()
        if not active:
            return
        self.window.call=None
        if hasattr(self.window,"background"):
            self.window.background.finish(self)
            self.window._cancel_placement(self)
        self.window._cancel_project()
        self.window._voice_control.end_call()
        self.window._set_muted(True)
        self._levels(0.,0.)
        elapsed=max(0,int(monotonic()-self.started))
        if self.grant and hasattr(self.window,"local_actions"):
            self.window.local_actions.call_summary(self,elapsed)
        self.window._log.append_log(f"SYS: {reason} Mic off. {elapsed//60}:{elapsed%60:02d} elapsed.")
        if self.remote_interrupts or self.duplex.echo_blocks or self.duplex.noise_blocks:
            self.window._log.append_log(
                f"SYS: Reply interruptions {self.remote_interrupts} (not disconnects), "
                f"without recent speech {self.unmatched}, buffered tails kept {self.preserved}, "
                f"likely echo blocks filtered {self.duplex.echo_blocks}, noise blocks {self.duplex.noise_blocks}.")
        self.window.ready_hint()
        if self.grant and failure:
            self.window.live_failure(failure,self)
        elif self.grant and reason!="Call ended.":
            self.window._file_hint.setText(reason+" Mic off.")
