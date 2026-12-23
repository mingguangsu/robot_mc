"""Run with python tools/test_current_lab.py. No device connection."""
import math
import io
from types import SimpleNamespace
import queue
import struct
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

import current_lab as lab
from rmc_gui import LinkWorker, Motion


class Board:
    by_name = lab.REQUIRED

    def __init__(self):
        self.data = {"config.pre_calibrated":1,"telemetry.fault":0,"telemetry.gate_drive":0,
                     "telemetry.scope_fs":20000,"telemetry.scope_v_scale":0.96,
                     "telemetry.velocity_motor":0,"config.i_max":3,"config.i_bw":500,
                     "telemetry.scope_state":0,"telemetry.scope_id":0,"command.mode":0}
        self.calls = []

    def read(self,key):
        if key=="telemetry.scope_sample":
            if self.data["scope.wave"] != 5:
                assert not self.data["telemetry.gate_drive"]
            return int.from_bytes(struct.pack("<hhhh",7200,1000,-500,25),"little")
        return self.data[key]

    def write(self,key,value,verify=False):
        self.data[key]=value
        return value

    def call(self,name):
        self.calls.append(name)
        d=self.data
        if name=="action.motor_mode":
            d["telemetry.gate_drive"]=1
        if name=="action.idle_mode":
            d["telemetry.gate_drive"]=0
        if name=="action.scope_stop":
            d["telemetry.scope_state"]=0
        if name=="action.scope_start":
            d["telemetry.scope_id"]+=1
            d["telemetry.scope_state"]=3
            for key,val in dict(peak=1.05,overshoot=5,t90=0.0006,settle=0.003,motion=1,clip=0).items():
                d["telemetry.scope_"+key]=val
            if d["scope.wave"]==2:
                f=d["scope.freq"]
                t=1/(1+1j*f/500)
                for key,val in dict(freq=f,cmd_amp=1,fb_amp=abs(t),phase=math.degrees(lab.cmath.phase(t)),noise=.01).items():
                    d["telemetry.scope_"+key]=val


def mock_worker():
    w=LinkWorker(queue.Queue())
    w.device=Board()
    return w


class FirmwareVersionTests(unittest.TestCase):
    def setUp(self):
        self.worker = LinkWorker(queue.Queue())
        self.values = {
            "system.fw_version_major": 1,
            "system.fw_version_minor": 1,
            "system.fw_version_revision": 5,
            "system.fw_version_unreleased": 1,
        }
        self.worker.device = SimpleNamespace(by_name=self.values, read=self.values.__getitem__)

    def test_release_and_development(self):
        self.assertTrue(self.worker.read_firmware_version().startswith("1.1.5 "))
        self.values["system.fw_version_unreleased"] = 0
        self.assertEqual(self.worker.read_firmware_version(), "1.1.5")

    def test_older_firmware_missing_fields(self):
        del self.values["system.fw_version_unreleased"]
        self.assertEqual(self.worker.read_firmware_version(), "1.1.5")
        del self.values["system.fw_version_revision"]
        self.assertIsNone(self.worker.read_firmware_version())

    def test_optional_read_failure(self):
        from rmc import EpError
        def fail(name):
            raise EpError("timeout")
        self.worker.device.read = fail
        self.assertIsNone(self.worker.read_firmware_version())


class LabTests(unittest.TestCase):
    def test_all_modes(self):
        for mode in lab.MODES:
            w=mock_worker()
            if mode==5:
                w.owned_gate=True
                w.motion=Motion(1,0,ramp=1)
                w.device.data.update({"command.mode":1,"telemetry.gate_drive":1})
                w.lease=.5
                w.last_sent=time.monotonic()
            result=lab.run_lab(w,lab.Plan(mode,bw=0 if mode==5 else 200,decim=5 if mode==5 else 1),0)
            p,fs,bw,rows,m=result
            self.assertEqual(w.device.data["config.i_bw"],500)
            self.assertEqual(w.owned_gate,mode==5)
            if mode==2:
                fc,pm,gm=lab.margins(rows)
                self.assertAlmostEqual(fc,500,places=3)
                self.assertAlmostEqual(pm,90)
                self.assertIsNone(gm)
            else:
                self.assertEqual(len(rows),1024)
                if mode==4:
                    self.assertEqual(rows[1],(.05,7.2,1,-500/256,25/256))
                if mode==1:
                    self.assertEqual(rows[64][0],0)
                if mode==5:
                    self.assertEqual(rows[1],(.25,1800,1,-.5,.025))
                    self.assertNotIn("action.motor_mode",w.device.calls)
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/"result.xlsx"
                lab.export(path,result)
                with zipfile.ZipFile(path) as book:
                    self.assertIn(b'sheetData',book.read("xl/worksheets/sheet1.xml"))
                    self.assertEqual(book.read("xl/worksheets/sheet1.xml").count(b'<row '),len(rows)+1)

    def test_abort(self):
        for reason in ("cancel","timeout","fault","collision"):
            w=mock_worker()
            orig=w.device.call
            def call(key):
                orig(key)
                if key=="action.scope_start":
                    if reason=="cancel":
                        w.stop_motion()
                    elif reason=="timeout":
                        raise TimeoutError("mock")
                    elif reason=="fault":
                        w.device.data["telemetry.fault"]=1
                    else:
                        w.device.data["telemetry.scope_id"]+=1
            w.device.call=call
            with self.assertRaises((ValueError,TimeoutError)):
                lab.run_lab(w,lab.Plan(1,bw=300),0)
            self.assertFalse(w.owned_gate)
            self.assertEqual(w.device.data["config.i_bw"],500)
            self.assertIn("action.scope_stop",w.device.calls)

    def test_original_firmware(self):
        w=mock_worker()
        w.device.by_name=lab.BASE
        for key in lab.EXTENDED:
            w.device.data.pop(key,None)
        w.device.data["telemetry.scope_id"]=0  # simulated internally, never exposed
        original=w.device.read
        def read(name):
            self.assertNotIn(name,lab.EXTENDED)
            return original(name)
        w.device.read=read
        result=lab.run_lab(w,lab.Plan(2,amp=.5),0)
        self.assertTrue(all(100<=r[0]<=2500 for r in result[3]))
        self.assertGreater(len(result[3]),4)
        result=lab.run_lab(w,lab.Plan(1),0)
        self.assertEqual(result[3],[])
        self.assertEqual(result[4][0],1.05)
        line=struct.pack(">hhhh",1000,-240,256,-4096).hex().upper().encode()*8+b"\r\n"
        port=io.BytesIO(b"\r\nSCOPE 1024 4 64 20000\r\n"+line*128+b"END\r\n")
        port.baudrate=115200
        w.device.link=SimpleNamespace(io=SimpleNamespace(ser=port))
        result=lab.run_lab(w,lab.Plan(1),0)
        self.assertEqual(result[3][64],(0,1,-.24,lab.HPM_SCALE,-1))
        self.assertEqual(len(result[3]),1024)
        self.assertIn("action.scope_dump",w.device.calls)
        self.assertFalse(w.owned_gate)

    def test_poll(self):
        for wave in (4,5):
            w=mock_worker()
            names={"telemetry."+k for k in ("i_d","i_q","i_q_des","i_d_des","v_d","v_q")}
            w.device.by_name=lab.BASE|names
            w.device.data.update(dict.fromkeys(names,0))
            if wave==5:
                w.motion=Motion(1,0,ramp=1)
                w.owned_gate=True
                w.lease=.5
                w.last_sent=time.monotonic()
                w.device.data.update({"command.mode":1,"telemetry.gate_drive":1})
            p,fs,bw,rows,m=lab.run_lab(w,lab.Plan(wave),0)
            self.assertEqual(p.source,"轮询")
            self.assertGreater(len(rows),2)
            self.assertNotIn("action.scope_start",w.device.calls)
            self.assertEqual(w.owned_gate,wave==5)
            self.assertTrue(lab.summary(p,rows,m)[0])

    def test_sweep_stop(self):
        for key,value,reason in (("motion",7.2,"7.20°"),("clip",1,"限幅")):
            w=mock_worker()
            orig=w.device.call
            def call(name):
                orig(name)
                if name=="action.scope_start":
                    w.device.data["telemetry.scope_"+key]=value
            w.device.call=call
            p,fs,bw,rows,m=lab.run_lab(w,lab.Plan(2),0)
            self.assertEqual(len(rows),1)
            cards,msg=lab.summary(p,rows,m)
            self.assertFalse(cards)
            self.assertIn(reason,msg)
            self.assertIn("107.42 Hz",msg)
            self.assertFalse(w.owned_gate)

    def test_guards(self):
        w=mock_worker()
        for p in (lab.Plan(1,amp=4),lab.Plan(2,start=4000),lab.Plan(5),lab.Plan(4,bw=float("nan"))):
            with self.assertRaises(ValueError):
                lab.run_lab(w,p,0)
        w.device.by_name={}
        with self.assertRaises(ValueError):
            lab.run_lab(w,lab.Plan(4),0)
        self.assertFalse(w.device.calls)


if __name__=="__main__":
    unittest.main()

