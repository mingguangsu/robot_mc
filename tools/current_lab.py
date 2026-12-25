"""HqMc on-device current loop tests. All device I/O runs on LinkWorker."""
import cmath
import math
import statistics as stats
import struct
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import xlsxwriter
from bench_theme import (ACTIVE, BASELINE, BG, BLUE, GOLD, GRID, INK,
                         MUTED, PANEL, SELECTED, SUBTLE, TEAL)

MODES = {4:"零电流", 1:"阶跃响应", 2:"扫频分析", 5:"转速联测"}
REQUIRED = {"scope.read_index", "scope.wave", "scope.axis", "scope.decim", "scope.amp",
            "scope.bias", "scope.freq", "action.scope_start", "action.scope_stop",
            "telemetry.scope_state", "telemetry.scope_sample", "telemetry.scope_fs",
            "telemetry.scope_id", "telemetry.scope_v_scale", "telemetry.scope_error",
            "telemetry.velocity_motor", "config.i_bw", "config.i_max"}
EXTENDED = {"scope.read_index", "telemetry.scope_sample", "telemetry.scope_fs",
            "telemetry.scope_id", "telemetry.scope_v_scale", "telemetry.scope_error"}
BASE = REQUIRED - EXTENDED
# HPM board constants for firmware without telemetry.scope_fs / scope_v_scale.
HPM_FS = 20000
HPM_SCALE = math.sqrt(3)/1.8

def sample_rate(w):
    return int(w.read("telemetry.scope_fs")) if "telemetry.scope_fs" in w.device.by_name else HPM_FS


def uart_port(device):
    return getattr(getattr(getattr(device, "link", None), "io", None), "ser", None)


def dump_scope(device, port):
    # Read only after idle. No endpoint requests until END (same UART).
    device.call("action.scope_dump")
    deadline = time.monotonic()+max(3, 2*17000*10/port.baudrate)
    header, rows = None, []
    while time.monotonic() < deadline:
        line = port.readline().strip()
        if not line:
            continue
        if header is None:
            if not line.startswith(b"SCOPE "):
                continue
            header = list(map(int,line.split()[1:]))
            if len(header)!=4 or header[:2]!=[1024,4] or not 0<header[2]<1024 or header[3]<=0:
                raise ValueError("采集波形表头无效")
            continue
        if line==b"END":
            if len(rows)!=1024:
                break
            return header,rows
        if len(line)!=128 or len(rows)>=1024:
            break
        rows.extend(struct.iter_unpack(">hhhh",bytes.fromhex(line.decode("ascii"))))
    raise ValueError("UART 波形不完整")


def dump_step(device, port, scale):
    header, raw = dump_scope(device, port)
    if any(x in (-32768,32767) for row in raw for x in row):
        raise ValueError("阶跃数据超出量程")
    return header[3], [((i-header[2])*1000/header[3],a/1000,b/1000,c*scale/256,d/4096)
                       for i,(a,b,c,d) in enumerate(raw)]


def cutoff(angle,clip):
    reasons = []
    if clip:
        reasons.append("激励限幅")
    if angle>5:
        reasons.append(f"电角度行程 {angle:.2f}° 超过 5°")
    return "、".join(reasons)


COLUMNS = {
    4: ("时间 (ms)", "Id (A)", "Iq (A)", "Vd 指令 (V)", "Vq 指令 (V)"),
    1: ("相对阶跃 (ms)", "给定 (A)", "反馈 (A)", "电压指令 (V)", "电角度 (rad)"),
    5: ("时间 (ms)", "电机轴反馈 (RPM)", "Iq 给定 (A)", "Iq 反馈 (A)", "Id (A)"),
    2: ("实际频率 (Hz)", "闭环增益 (dB)", "闭环相位 (°)", "开环增益 (dB)",
        "开环相位 (°)", "残差 (A)", "电角度行程 (°)", "限幅", "给定 (A)", "反馈 (A)"),
}


@dataclass(frozen=True)
class Plan:
    wave: int
    axis: int = 1
    amp: float = 1
    bias: float = 0
    bw: float = 0
    start: float = 100
    end: float = 2500
    points: int = 24
    decim: int = 1
    source: str = "片上同步"

    def validate(self):
        if self.wave not in MODES or self.axis not in (0, 1) or self.decim not in (1, 2, 5, 10, 20):
            raise ValueError("测试类型、轴或采样间隔无效")
        if self.bw and not 100 <= self.bw <= 4000:
            raise ValueError("带宽范围为 100–4000 Hz，留空沿用板上设置")
        if self.wave in (1, 2) and not (0 < self.amp <= 5 and abs(self.bias)+self.amp <= 5):
            raise ValueError("幅值必须大于 0，偏置绝对值与幅值之和不得超过 5 A")
        if self.wave == 2 and not (1 <= self.start < self.end <= 5000 and 4 <= self.points <= 80):
            raise ValueError("需满足 1 ≤ 起点 < 终点 ≤ 5000 Hz，频点数 4–80")


def frequencies(p, fs):
    if p.end > fs/4:
        raise ValueError("终点超过固件支持的采样率 / 4")
    step = fs/2048
    first, last = math.ceil(p.start/step), math.floor(p.end/step)
    targets = (p.start*(p.end/p.start)**(i/(p.points-1)) for i in range(p.points))
    bins = sorted({max(first, min(last, round(f/step))) for f in targets})
    if len(bins) < 4:
        raise ValueError("量化后频点过少，请扩大扫频范围")
    return [k*step for k in bins]


def unpack(word, i, p, fs, scale):
    a,b,c,d = struct.unpack("<hhhh", struct.pack("<Q", word))
    if p.wave == 1:
        return ((i-64)*1000/fs, a/1000, b/1000, c*scale/256, d/4096)
    t = i*p.decim*1000/fs
    if p.wave == 4:
        return (t, a/1000, b/1000, c/256, d/256)
    return (t, a/4, b/1000, c/1000, d/1000)


def bode_row(read, rows):
    f,cmd,fb,phase,noise,motion,clip = (read("telemetry.scope_"+key) for key in
        ("freq","cmd_amp","fb_amp","phase","noise","motion","clip"))
    if not all(math.isfinite(x) for x in (f,cmd,fb,phase,noise,motion)) or min(f,cmd,fb)<=0:
        raise ValueError("扫频数据无效或响应幅值为零")
    t = cmath.rect(fb/cmd, math.radians(phase))
    if abs(1-t) < 1e-8:
        raise ValueError("闭环响应过于接近 1，无法估算开环，请提高起始频率")
    loop = t/(1-t)
    def unwrap(deg, col):
        if not rows:
            return deg
        last = rows[-1][col]
        return last + (deg-last+180)%360-180
    return (f,20*math.log10(abs(t)),unwrap(phase,2),20*math.log10(abs(loop)),
            unwrap(math.degrees(cmath.phase(loop)),4),noise,motion,int(clip),cmd,fb)


def margins(rows):
    fc = pm = gm = None
    for a,b in zip(rows,rows[1:]):
        if fc is None and a[3]>=0>=b[3] and a[3]>b[3]:
            k = a[3]/(a[3]-b[3])
            fc = a[0]*(b[0]/a[0])**k
            pm = 180+a[4]+k*(b[4]-a[4])
        if gm is None and a[4]>=-180>=b[4] and a[4]>b[4]:
            k = (a[4]+180)/(a[4]-b[4])
            gm = -(a[3]+k*(b[3]-a[3]))
    return fc,pm,gm


def summary(p, rows, metrics):
    def span(x):
        return max(x)-min(x)
    def fmt(x, unit):
        return "未测到" if x is None else f"{x:.2f} {unit}"
    if p.wave == 2:
        if any(r[7] or r[6]>5 for r in rows):
            r = rows[-1]
            return [], f"{r[0]:.2f} Hz 中止 · {cutoff(r[6],r[7])}，裕度无效。"
        fc,pm,gm = margins(rows)
        cards = [("穿越频率",fmt(fc,"Hz")),("相位裕度",fmt(pm,"°")),
                 ("增益裕度",fmt(gm,"dB")),("闭环峰值",fmt(max(r[1] for r in rows),"dB"))]
        if any(r[5]>=r[9] for r in rows):
            return cards, "部分频点残差超过基波，裕度估计不可靠。"
        if (pm is not None and pm<45) or (gm is not None and gm<6):
            return cards, "裕度偏小，请检查延迟与增益，暂勿提高带宽。"
        return cards, "裕度为开环估算，未测到表示扫频范围内没有对应穿越。"
    if p.wave == 1:
        peak,ov,t90,settle,angle,clip = metrics
        cards = [("峰值",fmt(peak,"A")),("超调",fmt(ov,"%")),
                 ("至 90%",fmt(t90*1000 if t90>=0 else None,"ms")),
                 ("稳定时间",fmt(settle*1000 if settle>=0 else None,"ms"))]
        if clip or angle>5:
            return cards, cutoff(angle,clip)+"，请勿据此整定。"
        if t90<0 or settle<0 or ov>20:
            return cards, "未满足响应判据或超调偏大，请检查噪声和持续振荡。"
        return cards, f"电角度行程 {angle:.2f}°，请检查反馈有无持续振铃。"
    polled = p.source=="轮询"
    _,a,b,c,d = zip(*rows)
    if p.wave == 4:
        return [(f"{axis} {key}", f"{fn(x):.3f} A") for axis,x in (("Id",a),("Iq",b))
                for key,fn in (("峰峰值",span),("标准差",stats.pstdev))], ("低速轮询，无法判断高频振荡。" if polled else "检查零给定时电流与电压是否持续周期振荡。")
    return [("平均转速",fmt(stats.mean(a),"RPM")),("转速峰峰值",fmt(span(a),"RPM")),
            ("Iq 峰峰值",f"{span(c):.3f} A"),
            (("非同步差值 RMS" if polled else "跟踪误差 RMS"),f"{math.sqrt(stats.mean((u-y)**2 for u,y in zip(b,c))):.3f} A")], ("低速分时读取，不能判断相位或瞬时跟踪误差。" if polled else "同拍记录速度环反馈与电流，相关性不能单独证明因果。")


def run_lab(w, p, epoch):
    """Own the device on LinkWorker, maintaining the motion lease during reads."""
    p.validate()
    live = p.wave == 5
    if not w.device or not BASE.issubset(w.device.by_name):
        raise ValueError("请连接支持电流环测试的配套固件")
    extended = EXTENDED.issubset(w.device.by_name)
    polled = not extended and p.wave in (4,5)
    port = uart_port(w.device)
    if polled:
        needed = {"telemetry.i_d","telemetry.i_q","telemetry.i_q_des"}
        if not live:
            needed.update(("telemetry.v_d","telemetry.v_q","telemetry.i_d_des"))
        if not needed.issubset(w.device.by_name):
            raise ValueError("缺少电流遥测接口")
    if not extended:
        p = replace(p,source="轮询" if polled else ("片上锁相" if p.wave==2 else
                    ("UART 波形" if port is not None else "仅阶跃指标")))
    if w.tune_deadline is not None or w.zero_pending:
        raise ValueError("请等待整定或置零结束")
    if live:
        if not w.owned_gate or not w.motion or w.motion.mode != 1:
            raise ValueError("请在运动与监测启动速度环，稳定后再联测")
    elif w.motion or w.owned_gate or w.read("telemetry.gate_drive"):
        raise ValueError("静态测试需要先停机并关闭门极")
    w.cancel_bulk()
    rows, metrics = [], ()
    old_bw = None
    started = active = False
    last_check = 0

    def guard(check=False):
        nonlocal last_check
        if epoch != w.motion_epoch or w.stop_requested.is_set() or w.shutdown_requested.is_set():
            raise ValueError("已取消采集")
        now = time.monotonic()
        if live and w.motion and now >= w.next_send:
            w.refresh(now)
        if live and not w.motion:
            raise ValueError("速度环刷新超时，采集取消")
        if check or now-last_check > 0.1:
            last_check = now
            fault = w.read("telemetry.fault")
            if fault:
                raise ValueError(f"驱动故障 0x{fault:X}，停止测试")
            if (active or live) and not w.read("telemetry.gate_drive"):
                raise ValueError("门极已关闭，停止测试")
            if live and w.read("command.mode") != 1:
                raise ValueError("速度模式已退出，采集取消")

    def read(name):
        guard()
        return w.read(name)

    def set_value(name, value):
        guard()
        actual = w.write(name, value, verify=True)
        if actual is None or not math.isclose(actual, value, abs_tol=1e-6, rel_tol=1e-5):
            raise ValueError(f"{name} 未被接受，已取消")

    def progress(msg):
        w.emit("lab_progress", msg)

    try:
        guard(True)
        if read("telemetry.scope_state") in (1, 2):
            raise ValueError("设备正在采集，请稍后再试")
        fs = sample_rate(w)
        vscale = read("telemetry.scope_v_scale") if extended else HPM_SCALE
        bw = read("config.i_bw")
        freqs = frequencies(p, fs) if p.wave == 2 else [None]
        if not live:
            if "config.cogging_en" in w.device.by_name and read("config.cogging_en"):
                raise ValueError("请先关闭齿槽补偿，避免叠加转矩")
            if not abs(read("telemetry.velocity_motor")) <= 1:
                raise ValueError("电机尚未静止")
            if p.wave in (1, 2) and abs(p.bias)+p.amp > read("config.i_max"):
                raise ValueError("偏置与激励超过板上电流上限")
            if p.bw and p.bw != bw:
                old_bw = bw
                set_value("config.i_bw", p.bw)
                bw = p.bw
        if not polled:
            set_value("scope.wave", p.wave)
        if p.wave in (1, 2):
            set_value("scope.axis", p.axis)
            set_value("scope.bias", p.bias)
            set_value("scope.amp", p.amp)
        elif not polled:
            set_value("scope.decim", p.decim)
        if not live:
            guard(True)
            w.enable()
            active = True
            for name in ("kp", "kd", "v_des", "t_ff", "mode"):
                set_value("command."+name, 0)
            time.sleep(0.05)
            guard(True)
        if polled:
            progress("普通遥测 · 分时读取约 1 秒")
            t0 = time.monotonic()
            while time.monotonic()-t0 < 1:
                t = 1000*(time.monotonic()-t0)
                if live:
                    rows.append((t, read("telemetry.velocity_motor")*30/math.pi,
                                 read("telemetry.i_q_des"),read("telemetry.i_q"),read("telemetry.i_d")))
                else:
                    if abs(read("telemetry.i_d_des"))>0.001 or abs(read("telemetry.i_q_des"))>0.001:
                        raise ValueError("电流给定非零，停止测试")
                    rows.append((t,read("telemetry.i_d"),read("telemetry.i_q"),
                                 read("telemetry.v_d")*vscale,read("telemetry.v_q")*vscale))
                time.sleep(0.002)
            if len(rows)<2:
                raise ValueError("有效遥测点不足")
            freqs = []
        for j, freq in enumerate(freqs, 1):
            if freq is not None:
                set_value("scope.freq", freq)
                progress(f"扫频 {j}/{len(freqs)}   ·   {freq:.1f} Hz")
            else:
                progress("正在采集 1024 点…")
            before = read("telemetry.scope_id") if extended else None
            lost = read("telemetry.encoder_lost_frames") if "telemetry.encoder_lost_frames" in w.device.by_name else None
            guard(True)
            if freq is not None:
                # Allow residual motion to settle with zero torque between tones.
                until = time.monotonic()+0.3
                while not abs(read("telemetry.velocity_motor"))<=1:
                    if time.monotonic()>=until:
                        raise ValueError(f"{freq:.2f} Hz 前电机仍有转速，扫频已中止")
                    time.sleep(0.01)
                guard(True)
            started = True
            w.device.call("action.scope_start")
            deadline = time.monotonic()+3
            while True:
                state = read("telemetry.scope_state")
                if state == 3:
                    break
                if state == 4:
                    code = read("telemetry.scope_error") if extended else 0
                    raise ValueError({1:"参考非零或激励超限", 2:"门极关闭", 3:"采集停滞或超时"}.get(code, "设备中止"))
                if time.monotonic() > deadline:
                    raise ValueError("采集超时")
                time.sleep(0.005)
            guard(True)
            capture = read("telemetry.scope_id") if extended else None
            if lost is not None and read("telemetry.encoder_lost_frames") != lost:
                raise ValueError("主编码器出现丢帧，本次采集无效，请检查 SPI 时序")
            if extended and capture != (before+1) % (1<<32):
                raise ValueError("采集编号不匹配，请排查其他控制客户端")
            if p.wave == 2:
                try:
                    row = bode_row(read, rows)
                except ValueError as exc:
                    reason = cutoff(read("telemetry.scope_motion"),read("telemetry.scope_clip"))
                    raise ValueError(f"{freq:.2f} Hz 中止 · {reason or exc}") from exc
                rows.append(row)
                if row[7] or row[6] > 5:
                    break
        if not live:
            w.idle()
            active = False
        if p.wave == 1:
            metrics = tuple(read("telemetry.scope_"+key) for key in
                            ("peak", "overshoot", "t90", "settle", "motion", "clip"))
            if not extended and port is not None:
                progress("已停机 · UART 读取阶跃波形")
                try:
                    fs,rows = dump_step(w.device,port,vscale)
                except ValueError as exc:
                    p = replace(p,source=f"{exc}，仅阶跃指标")
        if p.wave != 2 and extended:
            for i in range(1024):
                if i % 32 == 0:
                    progress(f"读取片上波形   {i}/1024" + ("  ·  速度环运行中" if live else "  ·  门极已关闭"))
                set_value("scope.read_index", i)
                word = read("telemetry.scope_sample")
                if any(x in (-32768, 32767) for x in struct.unpack("<hhhh", struct.pack("<Q", word))):
                    raise ValueError("记录通道达到量程边界，数据已截断，请降低转速或电流")
                rows.append(unpack(word, i, p, fs, vscale))
            if read("telemetry.scope_id") != capture or read("telemetry.scope_state") != 3:
                raise ValueError("波形读取期间被覆盖，请重新采集")
        guard(True)
    finally:
        try:
            if started:
                w.device.call("action.scope_stop")
        finally:
            if not live and w.owned_gate:
                w.idle()
            if old_bw is not None:
                if w.read("telemetry.gate_drive"):
                    raise RuntimeError("门极未关闭，未能恢复带宽")
                if not math.isclose(w.write("config.i_bw", old_bw, verify=True), old_bw, rel_tol=1e-5):
                    raise RuntimeError("未能恢复原带宽")
    return p, fs, bw, rows, metrics


def export(path, result):
    p, fs, bw, rows, metrics = result
    cards, note = summary(p, rows, metrics)
    info = [("测试", MODES[p.wave]), ("基础采样率 (Hz)",fs), ("电流环带宽设定 (Hz)",bw),
            ("采集方式",p.source), ("采样间隔 (周期)",p.decim if p.source!="轮询" else "分时读取，见时间列"), ("记录数",len(rows))]
    if p.wave in (1,2):
        info.extend([("测试轴","D" if p.axis else "Q"),("偏置 (A)",p.bias),("幅值 (A)",p.amp)])
    if p.wave==2:
        info.extend([("起点 (Hz)",p.start),("终点 (Hz)",p.end),("请求频点数",p.points)])
    if p.wave==5 and p.source=="轮询":
        info.append(("测速来源","velocity_motor，普通遥测"))
    elif p.wave==5:
        info.append(("测速来源","velocity_fast，电机轴反馈"))
    if metrics:
        if p.source!="片上同步":
            metrics = (*metrics[:-1],"原固件未检测")
        info.extend(zip(("峰值 (A)","超调 (%)","到 90% (s)","稳定时间 (s)","电角度行程 (°)","限幅"),metrics))
    with NamedTemporaryFile(dir=path.parent, suffix=".xlsx", delete=False) as f:
        tmp = Path(f.name)
    try:
        with xlsxwriter.Workbook(tmp) as book:
            header = book.add_format({"bold":True,"font_color":"white","bg_color":"#23324A"})
            sheet = book.add_worksheet("测量数据")
            sheet.freeze_panes(1,1)
            sheet.set_column(0,len(COLUMNS[p.wave])-1,23)
            sheet.write_row(0,0,COLUMNS[p.wave],header)
            for i,row in enumerate(rows,1):
                sheet.write_row(i,0,row)
                if p.wave==5 and p.source!="轮询":
                    sheet.write_number(i,5,row[2]-row[3])
            if p.wave==5 and p.source!="轮询":
                sheet.set_column(5,5,23)
                sheet.write(0,5,"Iq 跟踪误差 (A)",header)
            report = book.add_worksheet("测试结果")
            report.set_column(0,0,28)
            report.set_column(1,1,85)
            report.write_row(0,0,("项目","结果"),header)
            for i,pair in enumerate(info+cards+[("说明",note)],1):
                report.write_row(i,0,pair)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


FONT = "Microsoft YaHei UI"
HELP = {
    4:"停机后测试。保持 Id、Iq 给定为零，记录电流反馈与电压指令。先观察噪声，再做阶跃。",
    1:"停机后测试。先用 D 轴，小幅阶跃观察超调和振铃。Q 轴会产生转矩，必须机械锁轴。",
    2:"停机后扫频。Q 轴必须锁轴。限幅或转子明显移动会中止。",
    5:"先在运动与监测启动速度环。这里只记录当前工况，不注入信号。采完继续运转，点停机结束。",
}
PLOTS = {4:((1,2),(3,4)),1:((1,2),(3,)),2:((1,3),(2,4)),5:((1,),(2,3,4))}


class LabPage:
    def __init__(self, frame, app):
        self.app = app
        self.result = None
        self.supported = self.busy = False
        self.extended = True
        self.fs = 0
        self.mode = tk.IntVar(value=4)
        self.inputs = {}
        self.info = tk.StringVar(value="连接设备后读取采样率与带宽")
        self.status = tk.StringVar(value="请选择测试项目")
        top = tk.Frame(frame,bg=BG)
        top.pack(fill="x",pady=(0,8))
        self.selector = []
        for i,(key,name) in enumerate(MODES.items(),1):
            btn = tk.Radiobutton(top,text=f"0{i}   {name}",value=key,variable=self.mode,
                    command=self.change,indicatoron=False,bg=PANEL,fg=INK,selectcolor=SELECTED,
                    activebackground=ACTIVE,activeforeground=TEAL,bd=0,pady=7,font=(FONT,10,"bold"))
            btn.pack(side="left",fill="x",expand=True,padx=(0,4))
            self.selector.append(btn)
        side = tk.Frame(frame,bg=PANEL,width=278)
        side.pack(side="left",fill="y",padx=(0,10))
        side.pack_propagate(False)
        ttk.Label(side,text="测试设置",font=(FONT,12,"bold")).pack(anchor="w",padx=14,pady=(6,1))
        ttk.Label(side,textvariable=self.info,foreground=TEAL,wraplength=245).pack(anchor="w",padx=14)
        self.fields = tk.Frame(side,bg=PANEL)
        self.fields.pack(fill="x",padx=14,pady=3)
        self.help = ttk.Label(side,wraplength=246,foreground=MUTED,justify="left",font=(FONT,9))
        self.help.pack(anchor="w",padx=14,pady=2)
        self.run = ttk.Button(side,text="开始测试",style="Run.TButton",command=self.start)
        self.run.pack(fill="x",padx=14,pady=(4,3))
        self.stop = ttk.Button(side,text="中止并停机",style="Stop.TButton",command=app.worker.stop_motion)
        self.stop.pack(fill="x",padx=14)
        body = tk.Frame(frame,bg=PANEL)
        body.pack(side="left",fill="both",expand=True)
        bar = tk.Frame(body,bg=PANEL)
        bar.pack(fill="x",padx=12,pady=8)
        self.save = ttk.Button(bar,text="导出 Excel",style="Compact.TButton",command=self.save_file)
        self.save.pack(side="right")
        ttk.Label(bar,textvariable=self.status,foreground=TEAL,wraplength=380).pack(side="left")
        self.cards = tk.Frame(body,bg=PANEL)
        self.cards.pack(fill="x",padx=10)
        self.tiles = []
        for i in range(4):
            self.cards.columnconfigure(i,weight=1,uniform="card")
            tile = tk.Label(self.cards,text="—",font=(FONT,10,"bold"),bg=SUBTLE,fg=INK,pady=6,height=2)
            tile.grid(row=0,column=i,sticky="ew",padx=2)
            self.tiles.append(tile)
        self.note = ttk.Label(body,foreground=MUTED,wraplength=500,font=(FONT,9))
        self.note.pack(side="bottom",fill="x",padx=14,pady=7)
        self.canvas = tk.Canvas(body,bg=SUBTLE,highlightthickness=0)
        self.canvas.pack(fill="both",expand=True,padx=12,pady=(8,0))
        self.canvas.bind("<Configure>",lambda e:self.plot())
        self.change()

    def connection(self,eps):
        names = {ep["name"] for ep in eps or []}
        self.supported = BASE.issubset(names)
        extended = not self.supported or EXTENDED.issubset(names)
        if self.extended != extended:
            self.extended = extended
            self.change()
        self.info.set("未连接" if not eps else ("正在读取板上设置…" if self.supported else "请升级配套固件后重新连接"))
        if self.supported:
            self.app.worker.post("lab_info")
        self.controls()

    def controls(self):
        self.run.configure(state="normal" if self.supported and not self.busy else "disabled")
        self.stop.configure(state="normal" if self.app.connected else "disabled")
        self.save.configure(state="normal" if self.result and not self.busy else "disabled")
        for btn in self.selector:
            btn.configure(state="disabled" if self.busy else "normal")
        for _,widget in self.inputs.values():
            widget.configure(state="disabled" if self.busy else
                             ("readonly" if isinstance(widget,ttk.Combobox) else "normal"))

    def change(self):
        mode = self.mode.get()
        for child in self.fields.winfo_children():
            child.destroy()
        self.inputs.clear()
        def add(key,label,default,choices=None):
            row = tk.Frame(self.fields,bg=PANEL)
            row.pack(fill="x",pady=1)
            ttk.Label(row,text=label).pack(side="left")
            v = tk.StringVar(value=default)
            field = (ttk.Combobox(row,textvariable=v,values=choices,width=10) if choices else
                     ttk.Entry(row,textvariable=v,width=12,style="Compact.TEntry"))
            field.pack(side="right")
            self.inputs[key] = v,field
        if mode in (1,2):
            add("axis","测试轴","D",("D","Q"))
            add("amp","幅值 (A)","1" if mode==1 else "0.5")
            add("bias","偏置 (A)","0")
        if mode==2:
            add("start","起点 (Hz)","100")
            add("end","终点 (Hz)","2500")
            add("points","频点数","24")
        if mode==5 and self.extended:
            add("decim","每 N 拍采一点","5",("1","2","5","10","20"))
        elif mode!=5:
            add("bw","临时带宽 (Hz)","")
        hint = HELP[mode]
        if not self.extended and mode in (4,5):
            hint += " 原固件仅低速轮询约 1 秒，各通道不同步。"
        elif not self.extended and mode==1:
            hint += " 原固件 UART 可读波形，PCAN 仅返回指标。"
        elif mode!=5:
            hint += " 留空沿用原带宽，测试后恢复。"
        self.help.configure(text=hint)
        self.clear()
        self.status.set(MODES[mode]+"   ·   等待采集")
        self.controls()

    def clear(self):
        self.result = None
        self.note.configure(text="")
        for tile in self.tiles:
            tile.configure(text="—")
        self.plot()

    def start(self):
        if self.busy or not self.supported:
            return
        try:
            values = {}
            for key,(var,_) in self.inputs.items():
                value = var.get().strip()
                if key=="axis":
                    values[key] = int(value=="D")
                elif key in ("decim","points"):
                    values[key] = int(value)
                elif value or key!="bw":
                    values[key] = float(value)
                    if key=="bw" and not values[key]:
                        raise ValueError("带宽必须大于零")
            p = Plan(self.mode.get(),**values)
            p.validate()
        except ValueError as exc:
            self.status.set(f"请检查输入 · {exc}")
            return
        if p.wave!=5:
            msg = "将使能驱动，结束后自动关门极。请确认电机静止、台架固定、限流及急停可用。"
            if p.wave in (1,2):
                msg += f"\n{'D' if p.axis else 'Q'} 轴 · 偏置 {p.bias:g} A · 幅值 {p.amp:g} A"
                if not p.axis:
                    msg += "\nQ 轴会产生转矩。未机械锁轴请取消。"
            if p.bw:
                msg += f"\n测试带宽 {p.bw:g} Hz，测试后恢复。"
            if not messagebox.askokcancel(MODES[p.wave], msg, parent=self.app.root,default="cancel"):
                return
        self.clear()
        self.busy = True
        self.controls()
        self.app.lab_lock(True)
        self.status.set("检查驱动状态…")
        self.app.worker.post("lab",p)

    def event(self,kind,value):
        if kind=="lab_info":
            self.fs,bw = value
            source = "采样" if self.extended else "原固件预设"
            self.info.set(f"{self.fs/1000:g} kHz {source} · 带宽 {bw:g} Hz")
        elif kind=="lab_progress":
            self.status.set(value)
        elif kind=="lab_error":
            if self.mode.get()==5:
                value += " · 请确认速度环运行状态"
            self.status.set(value)
            self.app.status.set(value)
        elif kind=="lab_done":
            self.busy = False
            self.app.lab_lock(False)
            self.controls()
        elif kind=="lab_result":
            self.result = value
            p,fs,bw,rows,metrics = value
            cards,note = summary(p,rows,metrics)
            for tile,(key,val) in zip(self.tiles,cards):
                tile.configure(text=f"{key}\n{val}")
            if p.wave==1 and p.source!="片上同步":
                note += " 原固件未检测阶跃限幅。"
            self.note.configure(text=note)
            label = f"{len(rows)} 个频点" if p.wave==2 else f"{fs/p.decim:g} Hz · 1024 点"
            if p.source=="轮询":
                label = f"轮询 {len(rows)} 点 · {rows[-1][0]:.0f} ms"
            elif not rows:
                label = p.source
            elif p.wave==2 and not cards:
                label += " · 扫频中止"
            self.status.set(f"{label} · 带宽 {bw:g} Hz · "+("仍在运行" if p.wave==5 else "已停机"))
            self.plot()

    def save_file(self):
        name = f"HqMc_{MODES[self.mode.get()]}_{datetime.now():%Y%m%d_%H%M%S_%f}.xlsx"
        folder = self.app.export_directory
        if folder and folder.is_dir():
            path = folder/name
        else:
            dest = filedialog.asksaveasfilename(parent=self.app.root,initialfile=name,
                defaultextension=".xlsx",filetypes=[("Excel","*.xlsx")])
            if not dest:
                return
            path = Path(dest)
        try:
            export(path,self.result)
            self.app.status.set(f"已导出 {path}")
        except Exception as exc:
            self.app.status.set(f"导出失败 · {exc}")

    def plot(self):
        c = self.canvas
        c.delete("all")
        w,h = c.winfo_width(),c.winfo_height()
        if w<150 or h<120:
            return
        def label(x,y,s,col=MUTED,anchor="w"):
            c.create_text(x,y,text=s,fill=col,font=(FONT,9),anchor=anchor)
        wave = self.mode.get()
        rows = self.result[3] if self.result else []
        for panel,cols in enumerate(PLOTS[wave]):
            top = panel*h/2+32
            bottom = (panel+1)*h/2-25
            left,right = 63,w-22
            x = 15
            for j,col in enumerate(cols):
                color = (TEAL,BLUE,GOLD)[j]
                c.create_line(x,top-16,x+14,top-16,fill=color,width=2)
                item = c.create_text(x+20,top-16,text=COLUMNS[wave][col],anchor="w",fill=color,font=(FONT,9))
                x = c.bbox(item)[2]+16
            label(right,top-16,"Hz" if wave==2 else "ms",anchor="e")
            for k in range(5):
                xx = left+(right-left)*k/4
                c.create_line(xx,top,xx,bottom,fill=GRID)
            for k in range(3):
                yy = top+(bottom-top)*k/2
                c.create_line(left,yy,right,yy,fill=GRID)
            if not rows:
                label((left+right)/2,(top+bottom)/2,"未返回波形" if self.result else "等待采集",anchor="center")
                continue
            vals = [r[i] for r in rows for i in cols]
            lo,hi = min(vals),max(vals)
            pad = max((hi-lo)*0.09,0.001)
            lo,hi = lo-pad,hi+pad
            def scale(v):
                return math.log10(v) if wave==2 else v
            x0,x1 = scale(rows[0][0]),scale(rows[-1][0])
            if x1==x0:
                x0,x1 = x0-0.1,x1+0.1
            def px(v):
                return left+(scale(v)-x0)*(right-left)/(x1-x0)
            def py(v):
                return bottom-(v-lo)*(bottom-top)/(hi-lo)
            for k in range(5):
                v = x0+(x1-x0)*k/4
                label(left+(right-left)*k/4,bottom+12,f"{10**v if wave==2 else v:.4g}",anchor="center")
            for k in range(3):
                v = lo+(hi-lo)*k/2
                label(left-6,py(v),f"{v:.4g}",anchor="e")
            base = -180 if wave==2 and panel else 0
            if lo<base<hi:
                c.create_line(left,py(base),right,py(base),fill=BASELINE,dash=(3,3))
            for j,col in enumerate(cols):
                pts = [(px(r[0]),py(r[col])) for r in rows]
                color = (TEAL,BLUE,GOLD)[j]
                if len(pts)>1:
                    c.create_line(*pts,fill=color,width=1.5)
                if wave==2:
                    for x,y in pts:
                        c.create_oval(x-2,y-2,x+2,y+2,fill=color,outline="")

