"""Offline checks for HqMc encoder capture, analysis and export."""
import io
import math
import struct
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import encoder_lab as lab
from test_current_lab import mock_worker, Motion


def samples(turns=8):
    x = np.arange(1024)*2*np.pi*turns/1024
    angle = np.column_stack((x+.004*np.sin(x),x+.001*np.sin(2*x)))
    counts = np.round(angle*65536/(2*np.pi))
    return np.column_stack(((counts+32768)%65536-32768,np.full(1024,-500),np.full(1024,800))).astype(int)


def worker(serial=True):
    w=mock_worker()
    w.motion=Motion(1,1,ramp=1)
    w.owned_gate=True
    w.last_sent=time.monotonic()
    w.lease=.5
    b=w.device
    b.by_name=lab.BASE|({"action.scope_dump"} if serial else lab.INDEX)
    b.data.update({"command.mode":1,"scope.wave":2,"scope.decim":1,"telemetry.gate_drive":1,
                   "telemetry.velocity_motor":2*math.pi*4000/128})
    data=samples()
    if serial:
        stream=io.BytesIO(b"SCOPE 1024 4 64 4000\r\n"+b"".join(
            block.astype(">i2").tobytes().hex().encode()+b"\r\n" for block in np.split(data,128))+b"END\r\n")
        stream.baudrate=115200
        b.link=SimpleNamespace(io=SimpleNamespace(ser=stream))
    else:
        read=b.read
        def indexed(name):
            if name=="telemetry.scope_sample":
                return int.from_bytes(struct.pack("<hhhh",*data[b.data["scope.read_index"]]),"little")
            return read(name)
        b.read=indexed
    return w


class EncoderTests(unittest.TestCase):
    def test_wrap_and_orders(self):
        for turns in (8,-8,7.65):
            r=lab.analyze(samples(turns),4000,5)
            self.assertAlmostEqual(r.rpm,turns*4000*60/1024,delta=.2)
            self.assertAlmostEqual(r.orders[0,2],math.degrees(.004),delta=.002)
            self.assertAlmostEqual(r.orders[1,3],math.degrees(.001),delta=.002)
            self.assertLess(r.sigma[1],.3*r.sigma[0])
            self.assertAlmostEqual(r.trace[0,-1],.8)
            self.assertAlmostEqual(r.trace[0,-2],-30/math.pi)
        with self.assertRaises(ValueError):
            lab.analyze(samples(0),4000,5)

    def test_capture_and_export(self):
        for serial in (True,False):
            w=worker(serial)
            r=lab.capture_encoder(w,0,0)
            self.assertFalse(w.owned_gate)
            self.assertEqual(r.decim,5)
            self.assertEqual(w.device.data["scope.decim"],1)
            self.assertEqual(w.device.data["scope.wave"],2)
            self.assertNotIn("action.motor_mode",w.device.calls)
            if serial:
                self.assertLess(w.device.calls.index("action.idle_mode"),w.device.calls.index("action.scope_dump"))
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/"test.xlsx"
                lab.export_encoder(path,r)
                with zipfile.ZipFile(path) as book:
                    for i,n in enumerate((1024,32,513),2):
                        self.assertEqual(book.read(f"xl/worksheets/sheet{i}.xml").count(b"<row "),n+1)

    def test_cancel_and_unavailable(self):
        w=worker()
        call=w.device.call
        def cancel(key):
            call(key)
            if key=="action.scope_start":
                w.stop_motion()
        w.device.call=cancel
        with self.assertRaises(ValueError):
            lab.capture_encoder(w,5,0)
        self.assertFalse(w.owned_gate)
        self.assertNotIn("action.scope_dump",w.device.calls)
        w=worker(False)
        w.device.by_name=lab.BASE
        with self.assertRaises(ValueError):
            lab.capture_encoder(w,5,0)
        self.assertFalse(w.device.calls)


if __name__=="__main__":
    unittest.main()
