"""Passive encoder comparison on the existing four-channel scope."""
import math
import struct
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import ttk, filedialog

import numpy as np
import xlsxwriter

from bench_theme import PANEL, BG, TEAL, BLUE, GOLD, INK, MUTED, GRID, SUBTLE
from current_lab import FONT, uart_port, dump_scope, sample_rate

BASE = {"scope.wave", "scope.decim", "action.scope_start", "action.scope_stop",
        "telemetry.scope_state", "telemetry.velocity_motor"}
INDEX = {"scope.read_index", "telemetry.scope_sample", "telemetry.scope_id"}
N = 1024


@dataclass
class Capture:
    fs: float
    decim: int
    rpm: float
    turns: float
    sigma: np.ndarray
    pp: np.ndarray
    trace: np.ndarray
    orders: np.ndarray
    spectrum: np.ndarray
    warning: str


def analyze(samples, fs, decim):
    data = np.asarray(samples, dtype=float)
    if data.shape != (N, 4) or not fs > 0:
        raise ValueError("采样长度或频率异常")
    # Both channels are signed 16-bit differences from independent start values.
    # -32768 is a valid wrap, not clipping.
    diff = (np.diff(data[:, :2], axis=0)+32768) % 65536-32768
    if np.max(np.abs(diff)) >= 16384:
        raise ValueError("角度跳变过大，请减小抽取倍数并检查编码器")
    angle = np.vstack((np.zeros(2), np.cumsum(diff, axis=0))) * (360/65536)
    t = np.arange(N)/fs
    x = t-t.mean()
    slope = (x @ angle)/(x @ x)
    resid = angle-angle.mean(axis=0)-x[:, None]*slope
    rev_hz = abs(slope[0])/360
    turns = rev_hz*t[-1]
    if turns < 2:
        raise ValueError(f"仅覆盖 {turns:.2f} 圈，至少需要 2 圈，请选自动抽取或增大倍数")
    w = np.hanning(N)
    windowed = w[:, None]*resid
    # Evaluate exact multiples of the fitted motor frequency, not rounded FFT bins.
    k = np.arange(1, min(32, int(fs/(2*rev_hz)-1e-8))+1)
    amps = np.abs(np.exp(-2j*np.pi*(k*rev_hz)[:, None]*t) @ windowed)*2/w.sum()
    hz = np.fft.rfftfreq(N, 1/fs)
    fft = np.abs(np.fft.rfft(windowed, axis=0))*2/w.sum()
    fft[[0,-1]] *= .5
    warnings = []
    if turns < 4:
        warnings.append("不足 4 圈，阶次分辨率有限")
    if abs(angle[-1,0]-2*angle[N//2,0]) > .02*abs(angle[-1,0]):
        warnings.append("前后半段速度有变化，请在匀速段复测")
    if np.any(np.abs(data[:,2:])>=32000):
        warnings.append("转速或 Iq 给定通道达到量程边界")
    return Capture(fs, decim, slope[0]/6, turns, resid.std(axis=0), np.ptp(resid,axis=0),
                   np.column_stack((t*1000, data[:,:2], angle, resid, data[:,2]*60/(500*2*np.pi), data[:,3]/1000)),
                   np.column_stack((k, k*rev_hz, amps)), np.column_stack((hz,hz/rev_hz,fft)),
                   " · ".join(warnings))


def capture_encoder(w, requested, epoch):
    device = w.device
    if not device or not BASE.issubset(device.by_name):
        raise ValueError("请连接支持 PASSIVE 的固件")
    port = uart_port(device)
    indexed = INDEX.issubset(device.by_name)
    if port is not None and "action.scope_dump" not in device.by_name:
        port = None
    if port is None and not indexed:
        raise ValueError("原固件需通过 UART 读取波形")
    if w.tune_deadline is not None or w.zero_pending or not w.owned_gate or not w.motion or w.motion.mode!=1:
        raise ValueError("请先在运动与监测启动速度环，待转速稳定后采集")

    def cancel():
        if epoch!=w.motion_epoch or w.stop_requested.is_set() or w.shutdown_requested.is_set():
            raise ValueError("采集已取消")

    def check():
        cancel()
        now = time.monotonic()
        if w.motion and now>=w.next_send:
            w.refresh(now)
        if not w.motion:
            raise ValueError("速度刷新超时")
        if w.read("telemetry.fault") or not w.read("telemetry.gate_drive") or w.read("command.mode")!=1:
            raise ValueError("驱动故障或速度模式已退出")

    w.cancel_bulk()
    check()
    if w.read("telemetry.scope_state") in (1,2):
        raise ValueError("已有采集任务，未启动")
    base = sample_rate(w)
    speed = abs(w.read("telemetry.velocity_motor"))/(2*math.pi)
    if not math.isfinite(speed) or speed<=0:
        raise ValueError("未检测到电机转动")
    decim = requested or max(1,min(100,round(8*base/(N*speed))))
    fs = base/decim
    if speed*N/fs < 2.1 or speed*8>=fs:
        raise ValueError("采样圈数或每圈点数不足，请调整抽取倍数")
    old_wave, old_dec = w.read("scope.wave"), w.read("scope.decim")
    lost_key = "telemetry.encoder_lost_frames"
    lost = w.read(lost_key) if lost_key in device.by_name else None
    before = w.read("telemetry.scope_id") if indexed else None
    started = False
    try:
        try:
            check()
            for name,value in (("scope.decim",decim),("scope.wave",3)):
                if w.write(name,value,verify=True)!=value:
                    raise ValueError(f"设备未接受 {name}")
            check()
            started = True
            device.call("action.scope_start")
            w.emit("encoder_progress",f"正在采集 · {fs:g} Hz · 预计 {N/fs:.2f} 秒")
            deadline = time.monotonic()+N/fs+1
            while True:
                check()
                state = w.read("telemetry.scope_state")
                if state==3:
                    break
                if state not in (1,2) or time.monotonic()>deadline:
                    raise ValueError("采集中止或超时")
                time.sleep(.006)
            if lost is not None and w.read(lost_key)!=lost:
                raise ValueError("采集期间编码器丢帧，结果已丢弃")
        finally:
            # UART dump blocks the main loop. Never issue it with the bridge enabled.
            w.idle()
        cancel()
        if w.read("telemetry.gate_drive") or w.read("telemetry.scope_state")!=3:
            raise ValueError("未确认停机或数据无效")
        if indexed and w.read("telemetry.scope_id")!=(before+1)%(1<<32):
            raise ValueError("采集编号已变化")
        w.emit("encoder_progress","门极已关闭 · 正在读取 1024 点")
        if port is not None:
            header,rows = dump_scope(device,port)
            if abs(header[3]-fs)>=1:
                raise ValueError("波形采样率不符，请核对 PWM 频率")
        else:
            rows = []
            for i in range(N):
                cancel()
                w.write("scope.read_index",i)
                word = w.read("telemetry.scope_sample")
                rows.append(struct.unpack("<hhhh",struct.pack("<Q",word)))
            if w.read("telemetry.scope_id")!=(before+1)%(1<<32) or w.read("telemetry.scope_state")!=3:
                raise ValueError("波形已覆盖")
        cancel()
    finally:
        if started:
            device.call("action.scope_stop")
        w.write("scope.wave",old_wave)
        w.write("scope.decim",old_dec)
    return analyze(rows,fs,decim)


def export_encoder(path,r):
    with NamedTemporaryFile(dir=path.parent,suffix=".xlsx",delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with xlsxwriter.Workbook(temp) as book:
            title = book.add_format({"bold":True,"font_color":"white","bg_color":"#23324A"})
            for name,headers,rows in (
                ("概览",["项目","结果"],[("电机轴拟合转速 (RPM)",r.rpm),("采样率 (Hz)",r.fs),
                  ("抽取倍数",r.decim),("机械圈数",r.turns),("原始残差 σ (°)",r.sigma[0]),
                  ("补偿残差 σ (°)",r.sigma[1]),("原始峰峰值 (°)",r.pp[0]),("补偿峰峰值 (°)",r.pp[1]),
                  ("提示",r.warning or "角度残差包含真实速度变化，不能单独判定测角误差。")]),
                ("同步采样",["时间 (ms)","原始相对计数","补偿相对计数","原始展开角 (°)","补偿展开角 (°)",
                    "原始残差 (°)","补偿残差 (°)","输出轴 RPM","Iq 给定 (A)"],r.trace),
                ("机械阶次",["阶次","频率 (Hz)","原始幅值 (°)","补偿幅值 (°)"],r.orders),
                ("频谱",["频率 (Hz)","阶次","原始幅值 (°)","补偿幅值 (°)"],r.spectrum)):
                sheet=book.add_worksheet(name)
                sheet.freeze_panes(1,1)
                sheet.set_column(0,len(headers)-1,23)
                if name=="概览":
                    sheet.set_column(1,1,80)
                sheet.write_row(0,0,headers,title)
                for i,row in enumerate(rows,1):
                    sheet.write_row(i,0,row)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)

class EncoderPage:
    def __init__(self,frame,app):
        self.app=app
        self.busy=self.enabled=False
        self.result=None
        self.status=tk.StringVar(value="请连接设备")
        self.decim=tk.StringVar(value="自动")
        self.note=tk.StringVar(value="残差为角度减去匀速拟合线，包含真实转速变化和测量误差。")
        side=tk.Frame(frame,bg=PANEL,width=244)
        side.pack(side="left",fill="y",padx=(0,10))
        side.pack_propagate(False)
        def line(text,color=MUTED,size=9,bold=False):
            tk.Label(side,text=text,bg=PANEL,fg=color,font=(FONT,size,"bold" if bold else "normal"),
                     anchor="w",justify="left",wraplength=214).pack(fill="x",padx=14,pady=1)
        line("编码器线性化对比",INK,12,True)
        line("01   在运动与监测启动速度环，等转速稳定后再采集。")
        line("02   同步记录 1024 点，采完自动关闭门极，再读取波形。",GOLD)
        line("每 N 拍采一点",INK,10,True)
        self.select=ttk.Combobox(side,textvariable=self.decim,state="readonly",
                                 values=("自动","1","2","5","10","20","40","50","100"))
        self.select.pack(fill="x",padx=14,pady=1)
        line("自动采约 8 圈，不注入信号，不修改校准表。")
        self.run=ttk.Button(side,text="采集并停机",style="Run.TButton",command=self.start)
        self.run.pack(fill="x",padx=14,pady=5)
        self.stop=ttk.Button(side,text="中止并停机",style="Stop.TButton",command=app.worker.stop_motion)
        self.stop.pack(fill="x",padx=14)
        line("主要阶次   ·   幅值 (°)",INK,10,True)
        self.legend=tk.Label(side,text="等待采集",bg=PANEL,fg=MUTED,justify="left",font=("Consolas",10))
        self.legend.pack(anchor="w",padx=14)
        body=tk.Frame(frame,bg=PANEL)
        body.pack(side="left",fill="both",expand=True)
        bar=tk.Frame(body,bg=PANEL)
        bar.pack(fill="x",padx=12,pady=7)
        self.save=ttk.Button(bar,text="导出 Excel",command=self.save_file,style="Compact.TButton")
        self.save.pack(side="right")
        self.fft=tk.BooleanVar(value=False)
        ttk.Checkbutton(bar,text="频谱 (Hz)",variable=self.fft,command=self.draw).pack(side="right",padx=5)
        tk.Label(bar,textvariable=self.status,bg=PANEL,fg=TEAL,font=(FONT,9),wraplength=290,
                 justify="left").pack(side="left")
        cards=tk.Frame(body,bg=PANEL)
        cards.pack(fill="x",padx=10)
        self.cards=[]
        for i in range(4):
            cards.columnconfigure(i,weight=1,uniform="metric")
            tile=tk.Label(cards,bg=BG,fg=INK,font=(FONT,10,"bold"),pady=5,height=2)
            tile.grid(row=0,column=i,sticky="ew",padx=2)
            self.cards.append(tile)
        self.metrics(["—"]*4)
        tk.Label(body,textvariable=self.note,wraplength=520,bg=PANEL,fg=MUTED,justify="left",
                 font=(FONT,9)).pack(side="bottom",anchor="w",padx=12,pady=6)
        self.canvas=tk.Canvas(body,bg=SUBTLE,highlightthickness=0)
        self.canvas.pack(fill="both",expand=True,padx=12,pady=(7,0))
        self.canvas.bind("<Configure>",lambda e:self.draw())
        self.controls()

    def metrics(self,values):
        for tile,title,value in zip(self.cards,("电机轴 RPM","原始 σ (°)","补偿 σ (°)","残差变化"),values):
            tile.configure(text=title+"\n"+value)

    def connection(self,eps):
        names={ep["name"] for ep in eps or []}
        self.enabled=False
        if not eps:
            msg="未连接"
        elif not BASE.issubset(names):
            msg="缺少 PASSIVE 采集接口"
        elif (self.app.transport.get()=="UART" and "action.scope_dump" in names) or INDEX.issubset(names):
            self.enabled=True
            msg="已就绪 · 请在速度环匀速运行时采集"
        else:
            msg="当前固件需要 UART 读取波形，请切换接口"
        if self.result:
            msg+=" · 图表保留上次结果"
        self.status.set(msg)
        self.controls()

    def controls(self):
        self.run.configure(state="normal" if self.enabled and not self.busy else "disabled")
        self.stop.configure(state="normal" if self.app.connected else "disabled")
        self.save.configure(state="normal" if self.result and not self.busy else "disabled")
        self.select.configure(state="disabled" if self.busy else "readonly")

    def start(self):
        if self.busy or not self.enabled:
            return
        self.busy=True
        self.controls()
        self.app.lab_lock(True,2)
        self.status.set("检查速度模式与采样条件…")
        self.app.worker.post("encoder",0 if self.decim.get()=="自动" else int(self.decim.get()))

    def event(self,kind,value):
        if kind=="encoder_done":
            self.busy=False
            self.app.lab_lock(False,2)
            self.controls()
        elif kind=="encoder_error":
            self.status.set(value+(" · 图表保留上次结果" if self.result else ""))
            self.app.status.set(value)
        elif kind=="encoder_progress":
            self.status.set(value)
        elif kind=="encoder_result":
            r=self.result=value
            a,b=r.sigma
            self.metrics([f"{r.rpm:+.1f}",f"{a:.4f}",f"{b:.4f}",f"{(b/a-1)*100:+.1f}%" if a>1e-8 else "—"])
            self.status.set(f"已停机 · {r.fs:.1f} Hz · 每 {r.decim} 拍 · {r.turns:.2f} 圈")
            self.legend.configure(text="   ×     Raw      LUT\n"+"\n".join(
                f"{int(k):4d} {u:8.4f} {v:8.4f}" for k,hz,u,v in r.orders[:4]))
            self.note.set(r.warning or f"峰峰值  {r.pp[0]:.4f}° → {r.pp[1]:.4f}°    ·    负百分比表示残差减小。真实转速变化也会进入残差。")
            self.draw()

    def save_file(self):
        name=f"HqMc_编码器_{datetime.now():%Y%m%d_%H%M%S_%f}.xlsx"
        folder=self.app.export_directory
        dest=folder/name if folder and folder.is_dir() else filedialog.asksaveasfilename(
            parent=self.app.root,initialfile=name,defaultextension=".xlsx",filetypes=[("Excel","*.xlsx")])
        if dest:
            try:
                export_encoder(Path(dest),self.result)
                self.app.status.set(f"已导出 {dest}")
            except Exception as exc:
                self.app.status.set(f"导出失败 · {exc}")

    def draw(self):
        c=self.canvas
        c.delete("all")
        width,height=c.winfo_width(),c.winfo_height()
        if width<250 or height<195:
            return
        def label(x,y,text,color=MUTED,anchor="w"):
            c.create_text(x,y,text=text,fill=color,font=(FONT,9),anchor=anchor)
        r=self.result
        spectrum=self.fft.get()
        title2="频率 (Hz)   /   幅值 (°)" if spectrum else "每转阶次   /   幅值 (°)"
        for panel,title in enumerate(("角度残差 (°)   /   时间 (ms)",title2)):
            top=height*panel/2+30
            bottom=height*(panel+1)/2-23
            left,right=62,width-20
            label(9,top-16,title,INK)
            label(right-92,top-16,"━ 原始",TEAL,"e")
            label(right,top-16,"━ LUT 补偿",BLUE,"e")
            if not r:
                label(width/2,(top+bottom)/2,"等待采集",anchor="center")
                continue
            bars=panel and not spectrum
            data=(r.orders if bars else r.spectrum)[:,2:] if panel else r.trace[:,5:7]
            axis=r.spectrum[:,0] if panel else r.trace[:,0]
            high=max(float(np.max(np.abs(data)))*1.08,.001)
            low=0 if panel else -high
            def y(v):
                return bottom-(v-low)/(high-low)*(bottom-top)
            for v in (low,(low+high)/2,high):
                c.create_line(left,y(v),right,y(v),fill=GRID)
                label(left-5,y(v),f"{v:.3f}",anchor="e")
            if bars:
                step=(right-left)/len(data)
                for i,(u,v) in enumerate(data):
                    x=left+(i+.5)*step
                    for shift,val,color in ((-.4,u,TEAL),(.01,v,BLUE)):
                        c.create_rectangle(x+shift*step,y(val),x+(shift+.38)*step,bottom,fill=color,width=0)
                    if i<2 or (i+1)%4==0:
                        label(x,bottom+11,str(i+1),anchor="center")
            else:
                for j in range(5):
                    x=left+(right-left)*j/4
                    c.create_line(x,top,x,bottom,fill=GRID)
                    label(x,bottom+11,f"{axis[-1]*j/4:.1f}",anchor="center")
                for col,color in enumerate((TEAL,BLUE)):
                    c.create_line(*[(left+(right-left)*i/(len(data)-1),y(v)) for i,v in enumerate(data[:,col])],
                                  fill=color,width=1.4,dash=(5,2) if col else ())
