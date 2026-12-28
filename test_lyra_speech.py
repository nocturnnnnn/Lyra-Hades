"""No network or audio devices. Synthetic returns, call interrupts and playback gain."""
import os
os.environ["QT_QPA_PLATFORM"]="offscreen"
from unittest import TestCase
from unittest.mock import patch
import numpy as np

from core.lyra_audio import Duplex, speaker_pcm
from core import lyra_transport as api
from core.personas import LYRA, HADES
from gui import lyra_call
from test_lyra import FakeProcess
import test_lyra_volume


def signal(rate, frequency, amplitude):
    t=np.arange(round(rate*.4))/rate
    phase=2*np.pi*frequency*t+38*t*t
    return (amplitude*(.75*np.sin(phase)+.25*np.sin(2*phase))).astype("<i2")


class AcousticTests(TestCase):
    def filtered(self, mic, n=320):
        d=Duplex()
        self.assertTrue(d.enqueue(signal(24000,224,4500).tobytes(),0))
        result=b"".join(d.filter_input(mic[i:i+n].tobytes(),.15+(i+n)/16000)
                        for i in range(0,len(mic),n))
        self.assertEqual(len(result),mic.nbytes)
        return result,d

    def test_strong_return_short_packets_clicks_and_fan(self):
        click=np.zeros(6400,dtype="<i2")
        click[30::320]=19000
        available=np.random.default_rng(21).integers(-990,990,6400,dtype=np.int16)
        for mic,n in ((signal(16000,224,6800),320),(signal(16000,224,1800),80),
                      (click,320),(available,320)):
            result,d=self.filtered(mic,n)
            self.assertFalse(any(result))
            self.assertEqual(d.near_speech,0)

    def test_soft_barge_in_under_louder_echo(self):
        voice=signal(16000,137,780)
        self.assertEqual(self.filtered(voice)[0],voice.tobytes())
        data,d=self.filtered(voice+signal(16000,224,2400))
        recovered=np.frombuffer(data,dtype="<i2")
        self.assertGreater(np.corrcoef(voice,recovered)[0,1],.90)
        self.assertGreater(d.near_speech,.30)

    def test_gain_endpoints_and_ramp(self):
        data=np.array([-32768,32767,0]*200,dtype="<i2").tobytes()
        self.assertEqual(speaker_pcm(data,100),data)
        self.assertEqual(speaker_pcm(data,0,100),bytes(len(data)))
        wave=np.frombuffer(speaker_pcm(data,55,100),dtype="<i2")
        self.assertEqual(wave[0],-32768)
        self.assertEqual(wave[-3],-18022)
        self.assertEqual(wave[-2],18022)

    def test_turn_configuration(self):
        for role in LYRA,HADES:
            setup=api.setup(role)["setup"]
            policy=setup["realtimeInputConfig"]
            self.assertEqual(policy["automaticActivityDetection"]["silenceDurationMs"],420)
            self.assertEqual(policy["activityHandling"],"START_OF_ACTIVITY_INTERRUPTS")
            self.assertIn(role.voice,str(setup["generationConfig"]))
            self.assertNotIn("outputAudioTranscription",setup)


class CallTests(TestCase):
    @classmethod
    def setUpClass(cls):
        test_lyra_volume.VoiceVolumeTests.setUpClass()

    def setUp(self):
        fixture=test_lyra_volume.VoiceVolumeTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.enterContext(patch.object(lyra_call,"allowed",return_value=True))
        self.enterContext(patch.object(lyra_call,"QProcess",FakeProcess))
        self.clock=self.enterContext(patch.object(lyra_call,"monotonic",return_value=1.))
        self.w=w=fixture.dashboard()
        grant=api.Grant(b"",api.LIVE,LYRA,300,False)
        self.call=w.call=c=lyra_call.Call(w,grant)
        c.handle("ready",None)
        c.rec.output=bytes(640)
        c.rec.readyReadStandardOutput.emit()

    def test_gain_during_buffered_playback_and_cancel(self):
        c=self.call
        audio=np.full(24000,10000,dtype="<i2").tobytes()
        c.handle("audio",audio)
        player=c.player
        self.assertTrue(c.feed.isActive() and c.output)
        self.assertEqual(np.frombuffer(player.writes,"<i2")[-1],5500)
        self.w._voice_control.slider.setValue(0)
        self.clock.return_value=1.19
        c._play()
        self.assertEqual(player.writes[-960:],bytes(960))
        self.assertTrue(c.capturing)
        self.w._voice_control.slider.setValue(30)
        self.clock.return_value=1.28
        c._play()
        self.assertEqual(np.frombuffer(player.writes,"<i2")[-1],3000)
        self.w._do_interrupt()
        self.assertTrue(player.stopped and c.capturing)
        self.assertFalse(c.feed.isActive() or c.output)
        c.handle("turn",None)
        c.handle("audio",audio)
        c.handle("interrupt",None)
        self.assertIsNone(c.player)
        self.assertFalse(c.output)
        c.end()
        self.assertFalse(c.input_tail or c.mic or c.feed.isActive())

    def test_fragmented_echo_and_quiet_interrupt(self):
        c=self.call
        c.handle("audio",signal(24000,224,4500).tobytes())
        c.handle("turn",None)
        c.mic.clear()
        echo=signal(16000,224,3500).tobytes()
        for i in range(32):
            self.clock.return_value=1.1+i*.0025
            c.samples(echo[80*i:80*(i+1)])
        self.assertTrue(c.speaking)
        self.assertFalse(any(b"".join(c.mic)))
        voice=signal(16000,137,780).tobytes()
        for i in range(4):
            self.clock.return_value=1.19+i*.02
            c.samples(voice[i*640:(i+1)*640])
        self.assertFalse(c.speaking)
        self.assertIsNone(c.player)
        self.assertTrue(c.capturing)
        self.assertTrue(b"".join(c.mic).endswith(voice[:2560]))
