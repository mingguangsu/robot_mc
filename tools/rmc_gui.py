"""Standalone Windows bench GUI backed by the installed robotmc package."""

import argparse
import ctypes
import json
import math
import os
import queue
import threading
import time
import tkinter as tk
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from tkinter import filedialog, messagebox, ttk

import xlsxwriter
from encoder_lab import EncoderPage, capture_encoder
from current_lab import LabPage, run_lab, sample_rate
from serial.tools import list_ports

from rmc import EpError, TransportError, connect


RAD_PER_RPM = 2 * math.pi / 60
POSITION_GAIN = "config.pos_gain"
OUTER_GAINS = ("config.vel_gain", "config.vel_integrator_gain", POSITION_GAIN)
OUTER_TUNE_INPUTS = ("config.kt", "config.gr", "config.omega_c", "config.tune_margin")
OUTER_TUNE_ENDPOINTS = {
    "action.measure_inertia", "action.tune_gains", "system.inertia_status", "telemetry.mode",
    "config.pre_calibrated", "config.inertia", *OUTER_GAINS, *OUTER_TUNE_INPUTS,
}
INERTIA_ERRORS = {
    3: "测量开始时轴仍在移动", 4: "突破电流超时", 5: "采样不足或测量超时",
    6: "激励不足，惯量结果不可信", 7: "无法进入电机模式",
}
FAULT_LIGHTS = (
    (1 << 0, "母线过压"), (1 << 4, "母线欠压"),
    (1 << 1, "相过流"), (1 << 3, "跟随误差"),
    (1 << 5, "MOS 过温"), (1 << 6, "电机过温"),
    (1 << 2, "CAN 急停"), (0, "其他故障"),
)
KNOWN_FAULT_MASK = sum(mask for mask, _ in FAULT_LIGHTS)
RECORD_LIMIT = 100_000
EXPORT_PATH_SETTING = Path(os.environ.get("APPDATA") or Path.home()) / "RobotMC" / "export_directory.txt"
EXPORT_COLUMNS = (
    ("控制模式", "command.mode", 1.0),
    ("门极使能", "telemetry.gate_drive", 1.0),
    ("输出轴位置 (°)", "telemetry.position", 180 / math.pi),
    ("目标位置 (°)", "command.p_des", 180 / math.pi),
    ("输出轴速度 (RPM)", "telemetry.velocity", 1 / RAD_PER_RPM),
    ("内部速度给定 (RPM)", "telemetry.v_setpoint", 1 / RAD_PER_RPM),
    ("Iq (A)", "telemetry.i_q", 1.0),
    ("Id (A)", "telemetry.i_d", 1.0),
    ("母线电压 (V)", "telemetry.v_bus", 1.0),
    ("估算输出转矩 (N·m)", "telemetry.torque", 1.0),
    ("前馈转矩 (N·m)", "command.t_ff", 1.0),
    ("故障位", "telemetry.fault", 1.0),
    ("控制板温度 (°C)", "telemetry.mos_temp", 1.0),
    ("电机温度 (°C)", "telemetry.mot_temp", 1.0),
    ("电机轴转速 (RPM)", "telemetry.velocity_motor", 1 / RAD_PER_RPM),
)
FEEDBACK = (
    "telemetry.velocity", "telemetry.velocity_motor", "telemetry.v_setpoint", "telemetry.i_q", "telemetry.i_q_des",
    "telemetry.i_d", "telemetry.v_bus", "telemetry.fault",
    "telemetry.gate_drive", "telemetry.position", "command.mode",
    "command.p_des", "telemetry.torque", "command.t_ff",
    "telemetry.mos_temp", "telemetry.mot_temp", "system.save_status",
)
TEMPERATURE_METRICS = (
    ("telemetry.mos_temp", "板温"),
    ("telemetry.mot_temp", "电机温度"),
)
CONFIG_SUMMARIES = {
    "i_bw": "电流环带宽",
    "dt_comp": "死区补偿强度",
    "dt_comp_tol": "死区补偿过零宽度",
    "i_max": "峰值电流给定上限",
    "i_fw_max": "弱磁电流上限",
    "i_max_cont": "连续电流上限",
    "i_cal": "电机标定电流",
    "theta_min": "机械角下限",
    "theta_max": "机械角上限",
    "p_max": "输出轴位置上限",
    "p_min": "输出轴位置下限",
    "v_max": "输出轴速度上限",
    "v_min": "输出轴速度下限",
    "kp_max": "MIT 刚性增益上限",
    "kd_max": "MIT 阻尼增益上限",
    "pos_gain": "位置环 P 增益",
    "vel_gain": "速度环 P 增益",
    "vel_integrator_gain": "速度环 I 增益",
    "pos_ff_gain": "位置环速度前馈系数",
    "accel_limit": "速度斜坡加速上限",
    "decel_limit": "速度斜坡减速上限",
    "vel_ramp_rate": "速度斜坡加减速率",
    "trap_vel_limit": "T 曲线巡航速度上限",
    "trap_accel_limit": "T 曲线加速度上限",
    "trap_decel_limit": "T 曲线减速度上限",
    "input_mode": "选择给定整形方式",
    "input_bw": "位置跟踪滤波带宽",
    "torque_ramp_rate": "前馈转矩变化率上限",
    "enable_vel_limit": "启用速度给定限幅",
    "enable_torque_vel_lim": "启用转矩模式限速",
    "enable_mtpa": "启用最大转矩电流比控制",
    "mtpa_id_frac": "MTPA 的 Id 上限比例",
    "pos_error_fault": "位置跟随误差保护阈值",
    "pll_bandwidth": "编码器测速 PLL 带宽",
    "inertia": "输出轴等效转动惯量",
    "omega_c": "自动整定目标带宽",
    "tune_margin": "自动整定增益系数",
    "vel_loop_prescaler": "速度环执行分频",
    "pos_loop_prescaler": "位置环执行分频",
    "gr": "电机到输出轴的减速比",
    "kt": "电机转矩常数",
    "ppairs": "电机极对数",
    "r_phase": "电机相电阻",
    "l_d": "d 轴电感",
    "l_q": "q 轴电感",
    "r_nominal": "标称电机电阻",
    "r_th": "热阻",
    "c_th": "热容",
    "temp_max": "旧版温度阈值（未使用）",
    "phase_order": "电机相序",
    "can_id": "CAN 设备节点地址",
    "can_master": "CAN 主站地址",
    "can_timeout": "运动命令刷新超时",
    "can_prot": "选择 CAN 应用协议",
    "can_baud": "CAN 通信速率",
    "can_hb_ms": "CAN 心跳发送周期",
    "can_tdc": "CAN FD 发送延迟补偿",
    "usb_proto": "选择 USB 通信协议",
    "m_zero": "机械零位编码器计数",
    "e_zero": "电角度零位编码器计数",
    "vbus_ov_trip": "母线过压保护阈值",
    "vbus_uv_trip": "母线欠压保护阈值",
    "i_dc_max": "母线电流软限幅",
    "torque_lim": "输出轴转矩上限",
    "mit_tau_max": "MIT 转矩编码满量程",
    "fet_temp_en": "启用控制板过温保护",
    "fet_temp_lo": "控制板开始降流的温度",
    "fet_temp_hi": "控制板降至零电流的温度",
    "mot_temp_en": "启用电机过温保护",
    "mot_temp_lo": "电机开始降流的温度",
    "mot_temp_hi": "电机降至零电流的温度",
    "pre_calibrated": "电机标定完成标记",
    "gear_teeth_first": "主编码器侧齿轮齿数",
    "gear_teeth_sec": "副编码器侧齿轮齿数",
    "gear_sec_reversed": "反转副编码器读数方向",
    "gear_zero_phase": "双编码器零位相位参考",
    "gear_zero_count": "双编码器零位计数参考",
    "gear_ref_valid": "允许用副编码器恢复圈数",
    "cogging_en": "启用齿槽转矩补偿",
    "cogging_valid": "齿槽补偿表有效标记",
    "cogging_gain": "齿槽补偿强度",
    "cogging_max": "齿槽补偿电流上限",
    "cogging_pos_thr": "齿槽标定到位误差阈值",
    "fric_coulomb": "库仑摩擦补偿电流",
    "fric_viscous": "黏滞摩擦补偿系数",
    "fric_eps": "摩擦补偿过零速度区间",
    "vel_est_noise": "遥测速度的噪声目标",
    "vel_ctrl_noise": "速度环反馈的噪声目标",
    "dither_amp": "低速抖振电流幅值",
    "dither_freq": "低速抖振频率",
    "dither_v_max": "低速抖振的速度上限",
    "vel_sched_en": "启用速度环增益调度",
    "cogging_settle_ms": "齿槽标定到位等待时间",
    "cogging_avg": "齿槽标定平均采样数",
    "cogging_detrend": "齿槽标定去趋势阶数",
    "cogging_method": "选择齿槽标定方式",
    "cogging_sweep_ms": "齿槽标定单圈扫描时间",
    "cogging_index": "齿槽补偿表读取索引",
}
TRANSPORTS = ("UART", "PCAN", "CANoe (Vector)")
IQ_MODE = 3  # GUI selection. The firmware uses impedance mode with zero stiffness and damping.
MODES = ("速度环", "位置环", "MIT", "电流环")
PLOT_MODES = {0: MODES[2], 1: MODES[0], 2: MODES[1]}
MOTION_PLOTS = {
    MODES[0]: ("输出轴速度（RPM）", "telemetry.velocity", "telemetry.v_setpoint",
               1 / RAD_PER_RPM, "实测", "给定"),
    MODES[1]: ("输出轴多圈位置（°）", "telemetry.position", "command.p_des",
               180 / math.pi, "实测", "目标"),
    MODES[2]: ("MIT 输出轴转矩（N·m）", "telemetry.torque", "command.t_ff",
               1.0, "估算", "前馈"),
    MODES[3]: ("q 轴电流（A）", "telemetry.i_q", "telemetry.i_q_des",
               1.0, "实测", "给定"),
}


def write_telemetry_xlsx(path, rows):
    with NamedTemporaryFile(dir=path.parent, suffix=".xlsx", delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        with xlsxwriter.Workbook(temp_path, {"constant_memory": True}) as workbook:
            sheet = workbook.add_worksheet("遥测数据")
            sheet.freeze_panes(1, 0)
            header = workbook.add_format({"bold": True, "bg_color": "#23324A", "font_color": "#FFFFFF"})
            seconds = workbook.add_format({"num_format": "0.000"})
            start = rows[0][0]
            headings = ("相对时间 (s)", *(name for name, _, _ in EXPORT_COLUMNS))
            sheet.write_row(0, 0, headings, header)
            sheet.autofilter(0, 0, len(rows), len(headings) - 1)
            for index, title in enumerate(headings):
                sheet.set_column(index, index, max(14, len(title) * 2 + 2))
            for index, (timestamp, *values) in enumerate(rows, start=1):
                sheet.write_number(index, 0, timestamp - start, seconds)
                sheet.write_row(index, 1, values)
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def load_parameter_briefs():
    # PyInstaller places the parameter definitions beside the bundled entry point.
    folder = Path(__file__).resolve().parent
    source = folder / "params.json"
    if not source.is_file():
        source = folder.parent / "params.json"
    try:
        endpoints = json.loads(source.read_text(encoding="utf-8"))["endpoints"]
    except (OSError, UnicodeError, ValueError, KeyError):
        return {}
    return {ep["name"]: ep["brief"] for ep in endpoints if ep.get("brief")}


@dataclass
class Motion:
    mode: int
    target: float
    capture_position: bool = False
    ramp: float = 0.0
    kp: float = 0.0
    kd: float = 0.0
    torque: float = 0.0
    torque_per_amp: float = 0.0
    iq_limit: float = 0.0

    @property
    def wire_mode(self):
        return 0 if self.mode == IQ_MODE else self.mode

    @property
    def refresh_path(self):
        if self.mode == IQ_MODE:
            return "command.t_ff"
        return "command.p_des" if self.mode == 2 else "command.v_des"


class LinkWorker(threading.Thread):
    """Own the transport on one thread. Tk never waits for serial or CAN I/O."""

    def __init__(self, events, opener=connect):
        super().__init__(daemon=True)
        self.events = events
        self.opener = opener
        self.requests = queue.Queue()
        self.stop_requested = threading.Event()
        self.shutdown_requested = threading.Event()
        self.motion_epoch = 0
        self.device = None
        self.owned_gate = False
        self.original_timeout = None
        self.lease = 0.0
        self.motion = None
        self.speed_sent = 0.0
        self.last_sent = self.next_send = self.next_read = 0.0
        self.poll_index = 0
        self.samples = {}
        self.bulk_names = deque()
        self.bulk_total = 0
        self.bulk_failed = 0
        self.next_bulk_read = 0.0
        self.zero_pending = None
        self.tune_deadline = None
        self.inertia_running = False
        self.next_tune_poll = 0.0

    def post(self, action, value=None):
        if action == "disconnect":
            self.motion_epoch += 1
            self.stop_requested.set()
        self.requests.put((action, value, self.motion_epoch))

    def stop_motion(self):
        self.motion_epoch += 1
        self.stop_requested.set()

    def emit(self, kind, value):
        self.events.put((kind, value))

    def read(self, name):
        return self.device.read(name)

    def write(self, name, value, verify=False):
        return self.device.write(name, value, verify=verify)

    def set_motion(self, motion):
        # Windows execution state belongs to the calling thread. Only LinkWorker
        # changes it, on motion transitions, never on each command refresh.
        was_running = self.motion is not None
        self.motion = motion
        running = motion is not None
        if os.name == "nt" and running != was_running:
            es_continuous = 0x80000000
            es_system_required = 0x00000001  # Leave display sleep enabled.
            flags = es_continuous | (es_system_required if running else 0)
            if not ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint32(flags)):
                self.emit("message", "Windows 防休眠请求失败，请检查电脑电源设置")

    def idle(self, force=False):
        self.set_motion(None)
        if not self.device or (not force and not self.owned_gate and self.original_timeout is None):
            return
        if force or self.read("telemetry.gate_drive"):
            self.device.call("action.idle_mode")
        for _ in range(3):
            if not self.read("telemetry.gate_drive"):
                break
            time.sleep(0.005)
        else:
            raise RuntimeError("驱动未确认门极关断")
        self.owned_gate = False
        if self.original_timeout is not None:
            self.write("config.can_timeout", self.original_timeout, verify=True)
            self.original_timeout = None
        self.emit("message", "已停机，门极关闭")

    def disconnect(self):
        self.cancel_bulk()
        self.finish_outer_tune()
        self.zero_pending = None
        if self.device:
            try:
                self.idle()
            except Exception as exc:
                self.emit("message", f"停机未收到确认：{exc}。请确认驱动状态。")
            finally:
                try:
                    self.device.close()
                except Exception as exc:
                    self.emit("message", f"关闭连接失败：{exc}")
        self.device = None
        self.set_motion(None)
        self.owned_gate = False
        self.original_timeout = None
        self.samples.clear()
        self.emit("connection", None)

    def read_firmware_version(self):
        """Read optional version endpoints once on each connection."""
        values = []
        for suffix in ("major", "minor", "revision"):
            name = "system.fw_version_" + suffix
            if name not in self.device.by_name:
                return None
            try:
                values.append(int(self.read(name)))
            except (EpError, TransportError, OSError, TypeError, ValueError):
                return None
        version = ".".join(map(str, values))
        name = "system.fw_version_unreleased"
        if name in self.device.by_name:
            try:
                if int(self.read(name)):
                    version += " (开发版)"
            except (EpError, TransportError, OSError, TypeError, ValueError):
                pass
        return version

    def attach(self, kwargs):
        if kwargs.get("interface") == "vector":
            import can
            # Select the global XL hardware channel index for this connection.
            previous = can.rc.copy()
            try:
                can.rc.update(app_name=None, serial=None)
                self.device = self.opener(timeout=0.25, **kwargs)
            finally:
                can.rc.clear()
                can.rc.update(previous)
        else:
            self.device = self.opener(timeout=0.25, **kwargs)
        required = ("telemetry.gate_drive", "telemetry.fault", "telemetry.velocity",
                    "command.mode", "command.v_des", "config.can_timeout",
                    "action.motor_mode", "action.idle_mode")
        missing = [name for name in required if name not in self.device.by_name]
        if missing:
            raise RuntimeError("设备缺少端点：" + ", ".join(missing))
        self.poll_index = 0
        self.next_read = 0.0
        version = self.read_firmware_version()
        self.emit("connection", list(self.device.by_name.values()))
        self.emit("firmware_version", version)
        self.emit("message", "已连接，等待状态更新")

    def enable(self):
        if self.read("telemetry.fault"):
            raise ValueError("驱动有故障，请先查看并清除")
        if self.read("telemetry.gate_drive"):
            if self.owned_gate:
                return
            raise ValueError("驱动已在运行，请停机后由本程序重新使能")
        if not self.read("config.pre_calibrated"):
            raise ValueError("请先完成电机标定")
        self.owned_gate = True
        self.device.call("action.motor_mode")
        for _ in range(3):
            if self.read("telemetry.gate_drive"):
                self.emit("message", "门极已使能，等待下发给定")
                return
            time.sleep(0.005)
        raise ValueError("驱动未确认使能，请检查状态")

    def start_motion(self, motion):
        if not self.owned_gate or not self.read("telemetry.gate_drive"):
            raise ValueError("请先点击使能")
        if self.read("telemetry.fault"):
            raise ValueError("故障已锁存")
        if self.motion and (self.motion.mode != motion.mode or motion.mode == 0):
            raise ValueError("请先停机，再切换控制模式或重设 MIT 参数")
        if motion.mode == IQ_MODE:
            self.prepare_iq_motion(motion)
        if self.motion:
            if motion.capture_position:
                motion.target = self.read("telemetry.position")
            self.set_motion(motion)
            self.next_send = 0.0
            return

        if motion.capture_position:
            motion.target = self.read("telemetry.position")
        old_timeout = int(self.read("config.can_timeout"))
        lease_ms = 500
        if old_timeout != lease_ms:
            self.original_timeout = old_timeout
            lease_ms = int(self.write("config.can_timeout", lease_ms, verify=True))
        if lease_ms <= 0:
            raise RuntimeError("驱动未接受测试超时")
        self.lease = lease_ms / 1000
        if motion.mode == 1:
            self.speed_sent = self.read("telemetry.velocity")
            self.write("command.v_des", self.speed_sent)
        elif motion.mode == 2:
            self.write("command.p_des", motion.target)
        elif motion.mode == IQ_MODE:
            self.write("command.kp", 0.0)
            self.write("command.kd", 0.0)
            self.write("command.v_des", 0.0)
            self.write("command.t_ff", motion.target * motion.torque_per_amp)
        else:
            self.write("command.p_des", motion.target)
            self.write("command.v_des", 0.0)
            self.write("command.t_ff", motion.torque)
            self.write("command.kd", motion.kd)
            self.write("command.kp", motion.kp)
        self.write("command.mode", motion.wire_mode)
        self.last_sent = self.next_send = time.monotonic()
        self.emit("message", f"给定已下发，驱动超时 {lease_ms} ms")
        self.set_motion(motion)

    def prepare_iq_motion(self, motion):
        if self.motion:
            motion.iq_limit = self.motion.iq_limit
            motion.torque_per_amp = self.motion.torque_per_amp
        else:
            paths = ("config.enable_mtpa", "config.i_fw_max", "config.kt", "config.gr",
                     "config.i_max", "command.kp", "command.kd", "command.t_ff", "telemetry.i_q_des")
            if any(path not in self.device.by_name for path in paths):
                raise ValueError("当前固件缺少 Iq 模式所需端点")
            if self.read("config.enable_mtpa") or self.read("config.i_fw_max") != 0:
                raise ValueError("Iq 模式要求关闭 MTPA，并将 config.i_fw_max 设为 0")
            kt = self.read("config.kt")
            gear_ratio = self.read("config.gr")
            motion.iq_limit = self.read("config.i_max")
            motion.torque_per_amp = kt * gear_ratio
            if not all(math.isfinite(value) and value > 0 for value in (kt, gear_ratio, motion.iq_limit)):
                raise ValueError("请先确认 Kt、减速比和电流上限有效")
        if not math.isfinite(motion.target) or abs(motion.target) > motion.iq_limit:
            raise ValueError(f"Iq 给定必须在 ±{motion.iq_limit:g} A 以内")

    def refresh(self, now):
        motion = self.motion
        if now - self.last_sent >= self.lease:
            self.idle()
            self.emit("message", "通信刷新超过驱动超时，已结束本次运动")
            return
        value = motion.target
        if motion.mode == 1:
            step = motion.ramp * max(now - self.last_sent, 0.0)
            delta = max(-step, min(step, value - self.speed_sent))
            self.speed_sent += delta
            value = self.speed_sent
        elif motion.mode == 0:
            value = 0.0  # MIT refreshes the lease without reapplying stiffness or torque.
        elif motion.mode == IQ_MODE:
            value *= motion.torque_per_amp
        self.write(motion.refresh_path, value)
        self.last_sent = now
        self.next_send = now + min(0.020, self.lease / 3)

    def cancel_bulk(self):
        if self.bulk_names:
            self.bulk_names.clear()
            self.emit("bulk", "批量读取已取消")

    def read_bulk_parameter(self):
        name = self.bulk_names.popleft()
        try:
            self.emit("parameter", (name, self.read(name)))
        except TransportError:
            self.emit("bulk", "通信中断，批量读取未完成")
            raise
        except EpError as exc:
            self.bulk_failed += 1
            self.emit("parameter", (name, "读取失败"))
            self.emit("message", f"{name} 读取失败：{exc}")
        done = self.bulk_total - len(self.bulk_names)
        suffix = f"，失败 {self.bulk_failed} 项" if self.bulk_failed else ""
        self.emit("bulk", f"已读取 {done}/{self.bulk_total} 项{suffix}")
        self.next_bulk_read = time.monotonic() + 0.005

    def check_zero(self, now, status):
        check_at, deadline = self.zero_pending
        if now < check_at:
            return
        position = self.samples.get("telemetry.position")
        if status == 3:
            message = "机械零点写入 Flash 失败"
        elif status == 1 and position is not None and abs(position) < math.radians(0.5):
            message = "当前位置已设为机械零点并保存到 Flash"
        elif now >= deadline:
            message = "未确认机械零点已保存，请检查当前位置和设备状态"
        else:
            return
        self.zero_pending = None
        self.emit("message", message)

    def start_outer_tune(self):
        if not OUTER_TUNE_ENDPOINTS.issubset(self.device.by_name):
            raise ValueError("当前固件缺少惯量标定或外环整定端点")
        if self.motion or self.read("telemetry.gate_drive") or self.read("telemetry.mode") != 0:
            raise ValueError("请停机并回到菜单后再整定外环")
        if self.read("telemetry.fault") or not self.read("config.pre_calibrated"):
            raise ValueError("请先清故障并完成电机校准")
        if self.read("system.inertia_status") == 1:
            raise ValueError("设备已经在测量惯量")
        if self.stop_requested.is_set() or self.shutdown_requested.is_set():
            return
        self.cancel_bulk()
        self.owned_gate = True
        self.tune_deadline = time.monotonic() + 15.0
        self.inertia_running = False
        self.next_tune_poll = 0.0
        self.device.call("action.measure_inertia")
        self.emit("tuning", True)
        self.emit("message", "正在测量惯量，点击「停机」可中止")

    def finish_outer_tune(self, message=None):
        if self.tune_deadline is not None:
            self.tune_deadline = None
            self.emit("tuning", False)
            if message:
                self.emit("message", message)

    def poll_outer_tune(self, now):
        self.next_tune_poll = now + 0.15
        if self.read("telemetry.fault"):
            self.idle()
            self.finish_outer_tune("设备报故障，外环整定已中止")
            return
        if now >= self.tune_deadline:
            self.idle()
            self.finish_outer_tune("惯量测量未在时限内完成，未计算增益")
            return
        status = self.read("system.inertia_status")
        if status == 1:
            self.inertia_running = True
            return
        if not self.inertia_running:
            return
        if status in INERTIA_ERRORS:
            self.idle()
            self.finish_outer_tune(f"惯量测量失败：{INERTIA_ERRORS[status]}")
            return
        if status != 2 or self.read("telemetry.gate_drive") or self.read("telemetry.mode") != 0:
            return

        inertia = self.read("config.inertia")
        kt, gr, omega, margin = (self.read(path) for path in OUTER_TUNE_INPUTS)
        if not all(math.isfinite(v) and v > 0 for v in (inertia, kt, gr, omega)):
            self.idle()
            self.finish_outer_tune("惯量或整定输入无效，未计算增益")
            return
        if self.stop_requested.is_set() or self.shutdown_requested.is_set():
            return
        self.owned_gate = False
        self.device.call("action.tune_gains")
        actual = tuple(self.read(path) for path in OUTER_GAINS)
        self.emit("parameter", ("config.inertia", inertia))
        for path, gain in zip(OUTER_GAINS, actual):
            self.emit("parameter", (path, gain))
        # CAN action acknowledgements do not report whether the handler accepted the request.
        proportional = (margin if margin > 0 else 1.0) * inertia * omega / (kt * gr)
        expected = (min(proportional, 2000.0),
                    min(proportional * max(5.0, min(30.0, omega / 25.0)), 200000.0),
                    min(omega / 30.0, 1000.0))
        if all(math.isclose(a, b, rel_tol=1e-4, abs_tol=1e-6) for a, b in zip(actual, expected)):
            vp, vi, pp = actual
            self.finish_outer_tune(f"已整定到 RAM · J {inertia:.6g} · 速度 P {vp:.5g} / I {vi:.5g} · 位置 P {pp:.5g}")
        else:
            self.finish_outer_tune("已回读增益，但与当前固件整定公式不符，请检查参数表")

    def poll(self, now):
        name = FEEDBACK[self.poll_index]
        self.poll_index = (self.poll_index + 1) % len(FEEDBACK)
        self.next_read = now + 0.004
        source = name
        if name == "telemetry.mos_temp" and name not in self.device.by_name:
            source = "telemetry.temperature"
        if source not in self.device.by_name:
            return
        value = self.read(source)
        self.samples[name] = value
        if self.zero_pending and name == "system.save_status":
            self.check_zero(now, value)
        if self.motion and (
            (name == "telemetry.fault" and value)
            or (name == "telemetry.gate_drive" and not value)
            or (name == "command.mode" and value != self.motion.wire_mode)
        ):
            # Fault protection in the firmware already shuts off the gate.
            # Keep latched faults visible until the user explicitly clears them.
            self.set_motion(None)
            if name == "command.mode" or (name == "telemetry.gate_drive"
                                            and not self.samples.get("telemetry.fault")):
                if not self.read("telemetry.fault"):
                    self.idle(force=True)
            self.emit("message", "运动已中止，请检查模式和故障状态")
        if self.poll_index == 0 or name in ("telemetry.fault", "telemetry.gate_drive"):
            self.emit("sample", {**self.samples, "local_motion_mode": self.motion.mode if self.motion else None})

    def dispatch(self, action, value, epoch):
        if action == "connect":
            if self.device:
                self.disconnect()
            self.attach(value)
        elif action == "disconnect":
            self.disconnect()
        elif action == "encoder":
            try:
                self.emit("encoder_result", capture_encoder(self, value, epoch))
            except ValueError as exc:
                self.emit("encoder_error", str(exc)+(" · 速度环仍在运行" if self.motion else ""))
            except Exception as exc:
                self.emit("encoder_error", f"通讯或采集失败 · {exc}")
                raise
            finally:
                self.emit("encoder_done", None)
        elif not self.device:
            if action == "lab":
                self.emit("lab_error", "请先连接设备")
                self.emit("lab_done", None)
                return
            raise ValueError("请先连接设备")
        elif action in ("enable", "motion", "outer_tune") and epoch != self.motion_epoch:
            return
        elif self.tune_deadline is not None and action in ("enable", "motion", "write", "action", "outer_tune", "read_all"):
            raise ValueError("外环整定正在运行")
        elif self.zero_pending and action in ("enable", "motion", "write", "action", "outer_tune"):
            raise ValueError("请等待机械零点设置完成")
        elif action == "lab_info":
            self.emit("lab_info", (sample_rate(self), self.read("config.i_bw")))
        elif action == "lab":
            try:
                self.emit("lab_result", run_lab(self, value, epoch))
            except ValueError as exc:
                self.emit("lab_error", str(exc))
            except Exception as exc:
                self.emit("lab_error", f"测试中断 · {exc}。请核对门极和带宽")
                raise
            finally:
                self.emit("lab_done", None)
        elif action == "outer_tune":
            self.start_outer_tune()
        elif action == "enable":
            self.cancel_bulk()
            self.enable()
        elif action == "motion":
            self.cancel_bulk()
            self.start_motion(value)
        elif action == "read":
            self.emit("parameter", (value, self.read(value)))
        elif action == "read_all":
            if self.motion:
                raise ValueError("请停机后再批量读取参数")
            self.bulk_names = deque(value)
            self.bulk_total = len(self.bulk_names)
            self.bulk_failed = 0
            self.next_bulk_read = 0.0
            self.emit("bulk", f"已读取 0/{self.bulk_total} 项")
        elif action == "write":
            if self.motion:
                raise ValueError("请停机后再调整配置")
            path, data = value
            if path == POSITION_GAIN and self.read("telemetry.gate_drive"):
                raise ValueError("请停机并关闭门极后再调整位置环 P")
            self.emit("parameter", (path, self.write(path, data, verify=True)))
            self.emit("message", "参数已写入 RAM")
        elif action == "action":
            if self.motion:
                raise ValueError("请先停机")
            if self.read("telemetry.gate_drive"):
                raise ValueError("请关闭门极后再执行")
            if value == "action.calibrate":
                self.cancel_bulk()
                self.owned_gate = True
            try:
                self.device.call(value)
            except TransportError:
                raise
            except EpError as exc:
                raise ValueError(str(exc)) from exc
            if value == "action.zero":
                if all(name in self.device.by_name for name in ("telemetry.position", "system.save_status")):
                    now = time.monotonic()
                    self.zero_pending = (now + 0.1, now + 3.0)
                    self.emit("message", "已发送机械零点设置，等待设备确认保存")
                else:
                    self.emit("message", "已发送机械零点设置，当前固件无法回读保存结果")
                return
            self.emit("message", f"已发送：{value}")

    def run(self):
        try:
            while not self.shutdown_requested.is_set():
                try:
                    if self.stop_requested.is_set():
                        self.stop_requested.clear()
                        self.cancel_bulk()
                        self.finish_outer_tune()
                        self.idle(force=True)
                    now = time.monotonic()
                    if self.motion and now >= self.next_send:
                        self.refresh(now)
                    try:
                        request = self.requests.get_nowait()
                    except queue.Empty:
                        request = None
                    if request:
                        self.dispatch(*request)
                    elif self.tune_deadline is not None and now >= self.next_tune_poll:
                        self.poll_outer_tune(now)
                    elif self.bulk_names and now >= self.next_bulk_read:
                        self.read_bulk_parameter()
                    elif self.device and now >= self.next_read:
                        self.poll(now)
                    else:
                        self.shutdown_requested.wait(0.003)
                except ValueError as exc:
                    self.emit("message", str(exc))
                except Exception as exc:
                    self.emit("message", f"连接或操作失败：{exc}")
                    self.disconnect()
        finally:
            self.disconnect()


BG, PANEL, INK, MUTED = "#0d131d", "#161f2d", "#edf3ff", "#a9b8ce"
NAV, CYAN, BLUE, RED = "#121a27", "#5ce5c1", "#9fb5ff", "#ff879a"
BORDER, SUBTLE = "#303e53", "#101824"
ACTIVE, SELECTED, ACTION_INK = "#25354c", "#334974", "#101827"
GRID, BASELINE, TRACE_FILL = "#243247", "#4b617b", "#163730"
UI_FONT = "Microsoft YaHei UI"


class BenchApp:
    def __init__(self, root, port):
        self.root = root
        self.events = queue.Queue()
        self.worker = LinkWorker(self.events)
        self.worker.start()
        self.closing = False
        self.entries = {}
        self.parameter_briefs = load_parameter_briefs()
        self.history = deque(maxlen=420)
        self.recent_samples = deque()
        self.recorded_samples = []
        self.recording = False
        self.last_record_sample = 0.0
        self.export_directory = None
        try:
            directory = EXPORT_PATH_SETTING.read_text(encoding="utf-8")
            if directory:
                self.export_directory = Path(directory)
        except (OSError, UnicodeError):
            pass
        self.plot_mode = MODES[0]
        self.latest = {}
        self.last_plot = 0.0
        self.connected = False
        self.tune_supported = False
        self.buttons = []
        self.root.title("旗新动力 电机台架")
        self.root.geometry("1180x790")
        self.root.minsize(840, 700)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.style()
        self.build(port)
        self.root.after(35, self.update)

    def style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=(UI_FONT, 10), foreground=INK, background=PANEL,
                        bordercolor=BORDER, lightcolor=PANEL, darkcolor=PANEL)
        style.configure("TButton", padding=(13, 7), background=SUBTLE)
        style.configure("Compact.TButton", padding=(8, 3))
        style.map("TButton", background=[("disabled", BG), ("active", ACTIVE)],
                  foreground=[("disabled", MUTED)])
        for name, color, hover in (("Stop", RED, "#ffabba"), ("Run", BLUE, "#bec7ff")):
            style.configure(f"{name}.TButton", background=color, foreground=ACTION_INK,
                            bordercolor=color, lightcolor=color, darkcolor=color)
            style.map(f"{name}.TButton",
                      background=[("disabled", BG), ("pressed", hover), ("active", hover)],
                      bordercolor=[("disabled", BORDER)],
                      foreground=[("disabled", MUTED)])
        style.configure("Compact.Run.TButton", padding=(8, 3))
        for field_style in ("TEntry", "TCombobox"):
            style.configure(field_style, padding=(7, 6), fieldbackground=SUBTLE, insertcolor=INK,
                            selectbackground=SELECTED, selectforeground=INK)
            style.map(field_style, fieldbackground=[("disabled", PANEL), ("!disabled", SUBTLE)],
                      bordercolor=[("focus", BLUE)], foreground=[("disabled", MUTED)],
                      selectbackground=[("readonly", SUBTLE), ("!readonly", SELECTED)],
                      selectforeground=[("!disabled", INK)])
        style.configure("Compact.TEntry", padding=(6, 2))
        style.configure("TCombobox", arrowsize=13, arrowcolor=MUTED)
        style.map("TCombobox", background=[("pressed", SELECTED), ("active", ACTIVE)])
        style.configure("TCheckbutton", indicatorbackground=SUBTLE, indicatorforeground=INK)
        style.map("TCheckbutton", background=[("active", PANEL)],
                  indicatorbackground=[("selected", SELECTED), ("active", ACTIVE)])
        style.configure("Vertical.TScrollbar", background=ACTIVE, troughcolor=SUBTLE,
                        arrowcolor=MUTED)
        style.map("Vertical.TScrollbar", background=[("active", SELECTED)])
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", INK)
        self.root.option_add("*TCombobox*Listbox.selectBackground", SELECTED)
        self.root.option_add("*TCombobox*Listbox.selectForeground", INK)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Treeview", rowheight=31, foreground=INK, background=PANEL,
                        fieldbackground=PANEL)
        style.configure("Treeview.Heading", background=ACTIVE, relief="flat",
                        font=(UI_FONT, 10, "bold"),
                        padding=(8, 7))
        style.map("Treeview.Heading", background=[("active", SELECTED)])
        style.map("Treeview", background=[("selected", SELECTED)],
                  foreground=[("selected", INK)])
        style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 9))
        style.configure("TNotebook.Tab", padding=(18, 8), background=NAV, foreground=MUTED)
        style.map("TNotebook.Tab", background=[("selected", SELECTED), ("active", ACTIVE)],
                  foreground=[("selected", INK)])

    @staticmethod
    def card(parent, **kwargs):
        return tk.Frame(parent, bg=PANEL, highlightthickness=1,
                        highlightbackground=BORDER, **kwargs)

    def set_state(self, text, tone="idle"):
        self.state_text.set(text)
        bg, fg = {"idle": (ACTIVE, "#d0dbed"), "ready": ("#173a38", CYAN),
                  "fault": ("#462637", RED)}[tone]
        self.state_label.configure(bg=bg, fg=fg)

    def build(self, port):
        head = tk.Frame(self.root, bg=NAV, padx=22, pady=16)
        head.pack(fill="x")
        branding = tk.Frame(head, bg=NAV)
        branding.pack(side="left")
        tk.Label(branding, text="旗新动力", bg=NAV, fg=BLUE, padx=0, pady=0,
                 font=(UI_FONT, 9, "bold")).pack(anchor="w")
        tk.Label(branding, text="电机台架", bg=NAV, fg=INK, padx=0, pady=0,
                 font=(UI_FONT, 19, "bold")).pack(anchor="w")
        self.state_text = tk.StringVar(value="未连接")
        self.state_label = tk.Label(head, textvariable=self.state_text, padx=11, pady=5,
                                    font=(UI_FONT, 10, "bold"))
        self.state_label.pack(side="right")
        self.firmware_version = tk.StringVar(value="固件版本 —")
        tk.Label(head, textvariable=self.firmware_version, bg=NAV, fg=MUTED,
                 font=(UI_FONT, 10), padx=12).pack(side="right")
        self.set_state("未连接")

        links = self.card(self.root, padx=12, pady=9)
        links.pack(fill="x", padx=18, pady=12)
        self.transport = tk.StringVar(value=TRANSPORTS[0])
        self.channel = tk.StringVar(value=port)
        self.uart_port = port
        self.rate = tk.StringVar(value="115200")
        self.node = tk.StringVar(value="1")
        backend = tk.Frame(links, bg=PANEL)
        backend.pack(side="left", padx=(0, 8))
        ttk.Label(backend, text="通信接口", style="Muted.TLabel").pack(anchor="w")
        selector = ttk.Combobox(backend, textvariable=self.transport, values=TRANSPORTS,
                                state="readonly", width=16)
        selector.pack(pady=(3, 0))
        selector.bind("<<ComboboxSelected>>", self.transport_changed)
        channel_field = tk.Frame(links, bg=PANEL)
        channel_field.pack(side="left", padx=(0, 6))
        ttk.Label(channel_field, text="端口 / 通道", style="Muted.TLabel").pack(anchor="w")
        self.channel_box = ttk.Combobox(channel_field, textvariable=self.channel, width=13,
                                        postcommand=self.refresh_channels)
        self.channel_box.pack(pady=(3, 0))
        self.refresh_ports_button = ttk.Button(links, text="刷新串口", style="Compact.TButton",
                                               command=lambda: self.refresh_channels(report=True))
        self.refresh_ports_button.pack(side="left", anchor="s", padx=(0, 8))
        for label, var, width in (("波特率", self.rate, 10), ("CAN 节点", self.node, 4)):
            field = tk.Frame(links, bg=PANEL)
            field.pack(side="left", padx=(0, 8))
            ttk.Label(field, text=label, style="Muted.TLabel").pack(anchor="w")
            entry = ttk.Entry(field, textvariable=var, width=width)
            entry.pack(pady=(3, 0))
            if var is self.node:
                self.node_entry = entry
                entry.state(("disabled",))
        self.connect_button = ttk.Button(links, text="连接", command=self.toggle_connection,
                                         style="Run.TButton")
        self.connect_button.pack(side="left", anchor="s")
        self.stop_button = ttk.Button(links, text="停机", style="Stop.TButton",
                                      command=self.worker.stop_motion)
        self.stop_button.pack(side="right", anchor="s")
        self.buttons.append(self.stop_button)

        self.tabs = tabs = ttk.Notebook(self.root)
        tabs.pack(fill="both", expand=True, padx=18, pady=(0, 4))
        control = tk.Frame(tabs, bg=BG)
        params = tk.Frame(tabs, bg=BG)
        tabs.add(control, text="运动与监测")
        lab = tk.Frame(tabs, bg=BG)
        tabs.add(lab, text="电流环调试")
        encoder = tk.Frame(tabs, bg=BG)
        tabs.add(encoder, text="编码器分析")
        tabs.add(params, text="参数与标定")
        self.encoder = EncoderPage(encoder, self)
        self.lab = LabPage(lab, self)
        self.build_control(control)
        self.build_parameters(params)

        self.status = tk.StringVar(value="连接到已标定的控制器后可使能运动。")
        self.refresh_uart_ports()
        footer = tk.Frame(self.root, bg=NAV)
        footer.pack(fill="x")
        ttk.Separator(footer).pack(fill="x")
        tk.Label(footer, textvariable=self.status, anchor="w", padx=20, pady=7,
                 bg=NAV, fg=MUTED, font=(UI_FONT, 9)).pack(fill="x")
        self.set_buttons(False)

    def add_button(self, parent, text, command, side="left", style=None):
        kwargs = {"style": style} if style else {}
        button = ttk.Button(parent, text=text, command=command, **kwargs)
        button.pack(side=side, padx=4)
        self.buttons.append(button)
        return button

    def build_control(self, parent):
        tiles = tk.Frame(parent, bg=BG)
        tiles.pack(fill="x", pady=(0, 12))
        self.metrics = {}
        readouts = (
            ("speed", "输出轴 RPM", CYAN), ("motor_speed", "电机轴 RPM", CYAN), ("position", "当前位置 °", CYAN),
            ("torque", "估算转矩 N·m", INK), ("iq", "Iq / A", CYAN),
            ("id", "Id / A", BLUE), ("bus", "母线电压 V", INK),
            *((path, f"{title} °C", INK) for path, title in TEMPERATURE_METRICS),
            ("fault", "故障位", INK),
        )
        for col, (key, label, color) in enumerate(readouts):
            tiles.columnconfigure(col, weight=1, minsize=116 if key == "position" else 0)
            cell = self.card(tiles, padx=5, pady=7)
            cell.grid(row=0, column=col, sticky="nsew", padx=(0, 4 if col < len(readouts) - 1 else 0))
            tk.Label(cell, text=label, bg=PANEL, fg=MUTED, font=(UI_FONT, 8),
                     padx=0, pady=0).pack(anchor="w")
            variable = tk.StringVar(value="—")
            readout = tk.Label(cell, textvariable=variable, bg=PANEL, fg=color,
                               font=("Consolas", 14, "bold"), padx=0, pady=0)
            readout.pack(anchor="w", pady=(3, 0))
            if key == "fault":
                self.fault_readout = readout
            self.metrics[key] = variable

        sidebar = self.card(parent, padx=12, pady=5)
        sidebar.pack(side="left", fill="y", padx=(0, 12))
        tk.Label(sidebar, text="运动控制", bg=PANEL, fg=INK,
                 font=(UI_FONT, 12, "bold")).pack(anchor="w", pady=(0, 4))
        self.mode = tk.StringVar(value=MODES[0])
        mode_box = ttk.Combobox(sidebar, textvariable=self.mode, values=MODES,
                                state="readonly", width=17)
        mode_box.pack(fill="x", pady=(0, 3))
        mode_box.bind("<<ComboboxSelected>>", self.show_mode)
        self.mode_fields = tk.Frame(sidebar, bg=PANEL)
        self.mode_fields.pack(fill="x")
        self.fields = {key: tk.StringVar(value=value) for key, value in (
            ("rpm", "0"), ("ramp", "10"), ("position", "0"),
            ("kp", "2.0"), ("kd", "0.10"), ("torque", "0"), ("iq", "0"),
        )}
        self.capture_position = tk.BooleanVar(value=True)
        actions = tk.Frame(sidebar, bg=PANEL)
        actions.pack(fill="x", pady=(3, 2))
        self.add_button(actions, "使能", lambda: self.worker.post("enable"), style="Compact.TButton")
        self.add_button(actions, "下发给定", self.send_target, style="Compact.Run.TButton")

        self.position_tuning = tk.Frame(sidebar, bg=PANEL)
        self.position_gain_readout = tk.StringVar(value="位置环 P · 当前 —")
        ttk.Label(self.position_tuning, textvariable=self.position_gain_readout,
                  style="Muted.TLabel").pack(anchor="w")
        self.position_gain_input = tk.StringVar()
        tuning_actions = tk.Frame(self.position_tuning, bg=PANEL)
        tuning_actions.pack(fill="x", pady=(3, 0))
        ttk.Entry(tuning_actions, textvariable=self.position_gain_input, width=6,
                  style="Compact.TEntry").pack(side="left")
        self.read_position_gain = self.add_button(
            tuning_actions, "读取", lambda: self.worker.post("read", POSITION_GAIN), style="Compact.TButton")
        self.write_position_gain = self.add_button(
            tuning_actions, "写入 RAM", self.apply_position_gain, style="Compact.TButton")

        self.fault_panel = tk.Frame(sidebar, bg=PANEL)
        self.fault_panel.pack(fill="x", pady=(4, 0))
        ttk.Separator(self.fault_panel).pack(fill="x")
        fault_title = tk.Frame(self.fault_panel, bg=PANEL)
        fault_title.pack(fill="x", pady=(4, 2))
        tk.Label(fault_title, text="故障指示", bg=PANEL, fg=INK,
                 font=(UI_FONT, 11, "bold"), padx=0, pady=0).pack(side="left")
        self.fault_panel_status = tk.StringVar()
        ttk.Label(fault_title, textvariable=self.fault_panel_status,
                  style="Muted.TLabel").pack(side="right")
        lights = tk.Frame(self.fault_panel, bg=PANEL)
        lights.pack(fill="x")
        for column in range(2):
            lights.columnconfigure(column, weight=1, uniform="fault")
        self.fault_lights = {}
        for index, (mask, title) in enumerate(FAULT_LIGHTS):
            row, column = divmod(index, 2)
            cell = tk.Frame(lights, bg=PANEL)
            cell.grid(row=row, column=column, sticky="ew")
            lamp = tk.Canvas(cell, width=16, height=16, bg=PANEL, highlightthickness=0)
            lamp.pack(side="left", padx=(0, 6))
            dot = lamp.create_oval(3, 3, 13, 13, width=1)
            label = tk.Label(cell, text=title, bg=PANEL, font=(UI_FONT, 10), padx=0, pady=0)
            label.pack(side="left")
            self.fault_lights[mask] = (lamp, dot, label)
        self.update_fault_lights(None)

        panel = self.card(parent, padx=10, pady=8)
        panel.pack(side="left", fill="both", expand=True)
        capture = tk.Frame(panel, bg=PANEL)
        capture.pack(fill="x", pady=(0, 4))
        self.record_button = self.add_button(capture, "开始记录", self.toggle_recording)
        self.export_button = ttk.Button(capture, text="导出 Excel", command=self.export_telemetry)
        self.export_button.pack(side="left", padx=4)
        ttk.Button(capture, text="导出路径", command=self.choose_export_directory).pack(side="left", padx=4)
        self.chart = tk.Canvas(panel, bg=PANEL, highlightthickness=0)
        self.chart.pack(fill="both", expand=True)
        self.chart.bind("<Configure>", lambda _: self.draw_chart())
        self.show_mode()

    def toggle_recording(self):
        self.recording = self.connected and not self.recording
        self.record_button.configure(text="结束记录" if self.recording else "开始记录")
        if self.recording:
            self.recorded_samples.clear()
            self.status.set("正在记录遥测数据")
        else:
            self.status.set(f"记录已结束，共 {len(self.recorded_samples)} 条")

    def record_sample(self, now, data):
        if now - self.last_record_sample < 0.045:
            return
        values = []
        for _, path, multiplier in EXPORT_COLUMNS:
            value = data.get(path)
            values.append(value * multiplier if value is not None and math.isfinite(value) else None)
        row = (now, *values)
        self.last_record_sample = now
        self.recent_samples.append(row)
        while now - self.recent_samples[0][0] > 8:
            self.recent_samples.popleft()
        if self.recording:
            self.recorded_samples.append(row)
            if len(self.recorded_samples) >= RECORD_LIMIT:
                self.toggle_recording()
                self.status.set(f"已达到 {RECORD_LIMIT} 条记录，请导出 Excel")

    def choose_export_directory(self):
        current = self.export_directory
        destination = filedialog.askdirectory(
            parent=self.root, title="设置 Excel 导出路径", mustexist=True,
            initialdir=str(current) if current and current.is_dir() else str(Path.home()),
        )
        if not destination:
            return
        self.export_directory = Path(destination)
        try:
            EXPORT_PATH_SETTING.parent.mkdir(parents=True, exist_ok=True)
            EXPORT_PATH_SETTING.write_text(destination, encoding="utf-8")
        except OSError as exc:
            self.status.set(f"导出路径本次有效，保存设置失败：{exc}")
        else:
            self.status.set(f"Excel 导出路径：{destination}")

    def export_telemetry(self):
        rows = tuple(self.recorded_samples or self.recent_samples)
        if not rows:
            self.status.set("暂无可导出的遥测数据")
            return
        stamp = datetime.now().strftime("RobotMC_%Y%m%d_%H%M%S_%f.xlsx")
        if self.export_directory is not None:
            if not self.export_directory.is_dir():
                self.status.set("原导出目录不可用，请重新设置导出路径")
                return
            path = self.export_directory / stamp
        else:
            destination = filedialog.asksaveasfilename(
                parent=self.root, title="导出遥测数据", defaultextension=".xlsx",
                filetypes=(("Excel 工作簿", "*.xlsx"),), initialfile=stamp,
            )
            if not destination:
                return
            path = Path(destination)
        self.export_button.configure(state="disabled")
        self.status.set(f"正在导出 {len(rows)} 条遥测数据")

        def save():
            try:
                write_telemetry_xlsx(path, rows)
            except Exception as exc:
                self.events.put(("export", f"Excel 导出失败：{exc}"))
            else:
                self.events.put(("export", f"已导出 {len(rows)} 条遥测数据到 {path}"))

        threading.Thread(target=save).start()

    def show_mode(self, _=None):
        for widget in self.mode_fields.winfo_children():
            widget.destroy()
        mode = self.mode.get()
        fields = [("rpm", "输出轴目标 RPM"), ("ramp", "斜坡 RPM/s")] if mode == MODES[0] else [
            ("position", "输出轴位置 °"),
        ]
        if mode == MODES[2]:
            fields += [("kp", "Kp  N·m/rad"), ("kd", "Kd  N·m/(rad/s)"), ("torque", "前馈 N·m")]
        elif mode == MODES[3]:
            fields = [("iq", "电机侧 Iq 给定 (A)")]
        for index, (key, label) in enumerate(fields):
            row, col = (2 * (index // 2), index % 2) if mode == MODES[2] else (index, 0)
            caption = tk.Label(self.mode_fields, text=label, bg=PANEL, fg=MUTED, anchor="w")
            entry = ttk.Entry(self.mode_fields, textvariable=self.fields[key], width=9,
                              style="Compact.TEntry")
            caption.grid(row=row, column=col, sticky="w", padx=(0, 6))
            if mode == MODES[2]:
                entry.grid(row=row + 1, column=col, sticky="w", pady=(0, 2))
            else:
                entry.grid(row=row, column=1, sticky="w", pady=1)
        if mode in (MODES[1], MODES[2]):
            ttk.Checkbutton(self.mode_fields, text="以当前位置为目标",
                            variable=self.capture_position).grid(columnspan=2, sticky="w", pady=2)
        elif mode == MODES[3]:
            tk.Label(self.mode_fields, text="持续给 Iq 会使电机转动", bg=PANEL, fg=MUTED).grid(
                columnspan=2, sticky="w", pady=2)
        if mode == MODES[1]:
            self.position_tuning.pack(fill="x", pady=(3, 0), before=self.fault_panel)
        else:
            self.position_tuning.pack_forget()
        self.update_plot_mode(self.latest)

    def update_fault_lights(self, fault):
        if fault is None:
            self.fault_panel_status.set("等待读取" if self.connected else "未连接")
        else:
            self.fault_panel_status.set("已锁存" if fault else "无故障")
        for mask, (lamp, dot, label) in self.fault_lights.items():
            lit = fault is not None and bool(fault & (mask or ~KNOWN_FAULT_MASK))
            lamp.itemconfigure(dot, fill=RED if lit else SUBTLE, outline=RED if lit else "#64748e")
            label.configure(fg=RED if lit else MUTED)

    def apply_position_gain(self):
        ep = self.entries.get(POSITION_GAIN)
        if not ep or "w" not in ep.get("access", ""):
            return
        try:
            gain = self.number(self.position_gain_input.get())
            lower, upper = ep.get("min", 0), ep.get("max", 1000)
            if not lower <= gain <= upper:
                raise ValueError(f"位置环 P 的范围为 {lower:g}～{upper:g}")
            self.worker.post("write", (POSITION_GAIN, gain))
        except ValueError as exc:
            self.status.set(str(exc))

    def update_plot_mode(self, data):
        actual = PLOT_MODES.get(data.get("command.mode")) if data.get("telemetry.gate_drive") else None
        local_mode = data.get("local_motion_mode")
        if local_mode == IQ_MODE and actual == MODES[2]:
            mode = MODES[3]
        elif local_mode is None and actual == MODES[2] and self.mode.get() == MODES[3]:
            mode = MODES[3]  # Gate is enabled before the first setpoint is sent.
        else:
            mode = actual or self.mode.get()
        if mode != self.plot_mode:
            self.plot_mode = mode
            self.history.clear()
            self.last_plot = 0.0
            self.draw_chart()

    def build_parameters(self, parent):
        actions = self.card(parent, padx=7, pady=7)
        actions.pack(fill="x", pady=(0, 10))
        for label, path in (("开始标定", "action.calibrate"), ("清故障", "action.clear_fault"),
                            ("保存到 Flash", "action.save")):
            self.add_button(actions, label, lambda p=path: self.worker.post("action", p))
        self.zero_button = self.add_button(actions, "设当前位置为机械零点", self.set_zero)
        self.tune_button = self.add_button(actions, "一键整定外环", self.confirm_outer_tune,
                                           style="Run.TButton")
        self.position_text = tk.StringVar(value="当前位置 —")
        ttk.Label(actions, textvariable=self.position_text, style="Muted.TLabel").pack(side="right", padx=8)
        table = self.card(parent)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("parameter", "value", "description", "unit", "range", "access"),
                                 show="headings", selectmode="browse")
        for key, label, width in (("parameter", "配置参数", 205), ("value", "当前值", 90),
                                  ("description", "参数说明", 285), ("unit", "单位", 56),
                                  ("range", "范围", 102), ("access", "权限", 47)):
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, anchor="w", stretch=key in ("parameter", "description"))
        details = tk.Frame(table, bg=PANEL)
        details.pack(side="bottom", fill="x")
        self.parameter_description = tk.StringVar()
        description = ttk.Label(details, textvariable=self.parameter_description, style="Muted.TLabel",
                                padding=(8, 5))
        description.pack(fill="x")
        details.bind("<Configure>", lambda event: description.configure(wraplength=max(1, event.width - 16)))
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.tag_configure("alternate", background=SUBTLE)
        self.tree.bind("<<TreeviewSelect>>", self.show_parameter_description)
        self.tree.bind("<Double-1>", lambda _: self.parameter_action("read"))
        editor = self.card(parent, padx=7, pady=7)
        editor.pack(side="bottom", fill="x", pady=(10, 0), before=table)
        self.param_value = tk.StringVar()
        ttk.Entry(editor, textvariable=self.param_value, width=19).pack(side="left", padx=4)
        self.add_button(editor, "读取选中参数", lambda: self.parameter_action("read"))
        self.add_button(editor, "写入 RAM", lambda: self.parameter_action("write"))
        self.read_all_button = self.add_button(editor, "一键读取全部参数",
                                               self.read_all_parameters, style="Run.TButton")
        self.bulk_status = tk.StringVar()
        ttk.Label(editor, textvariable=self.bulk_status, style="Muted.TLabel").pack(side="right", padx=8)

    def parameter_brief(self, ep):
        short = CONFIG_SUMMARIES.get(ep["name"].removeprefix("config."))
        if short:
            return short
        brief = ep.get("brief") or self.parameter_briefs.get(ep["name"], "")
        summary = " ".join(brief.replace("**", "").split())
        for separator in "。；：;:":
            summary = summary.split(separator, 1)[0]
        if len(summary) > 22:
            summary = summary[:21].rstrip() + "…"
        return summary

    def show_parameter_description(self, _=None):
        selection = self.tree.selection()
        self.parameter_description.set(self.tree.set(selection[0], "description") if selection else "")

    def set_zero(self):
        if self.latest.get("telemetry.gate_drive"):
            self.status.set("请先停机并关闭门极")
            return
        if messagebox.askyesno("设置机械零点",
                               "请确认输出轴已静止并处于所需零位。\n"
                               "确认后，当前位置将设为 0°，固件会将当前配置保存到 Flash。",
                               parent=self.root, default="no"):
            self.worker.post("action", "action.zero")

    def confirm_outer_tune(self):
        if messagebox.askyesno(
            "一键整定外环",
            "测量惯量时电机会自动转动。请确认轴已静止，并有足够的活动行程。\n"
            "测量成功后会重新计算速度环 P、I 和位置环 P，结果写入 RAM。",
            parent=self.root, default="no",
        ):
            self.worker.post("outer_tune")

    def read_all_parameters(self):
        names = tuple(name for name, ep in self.entries.items() if "r" in ep.get("access", ""))
        if names:
            self.worker.post("read_all", names)

    def lab_lock(self, busy, active=1):
        for tab in self.tabs.tabs():
            if self.tabs.index(tab)==active:
                continue
            self.tabs.tab(tab, state="disabled" if busy else "normal")

    def set_buttons(self, connected):
        for button in self.buttons:
            button.configure(state="normal" if connected else "disabled")

    def refresh_uart_ports(self, report=False):
        if self.transport.get() != "UART":
            return
        try:
            ports = tuple(info.device for info in sorted(list_ports.comports()))
        except OSError as exc:
            self.status.set(f"扫描串口失败：{exc}")
            return
        self.channel_box.configure(values=ports)
        current = self.channel.get().strip().upper()
        if not self.connected and ports and current not in {port.upper() for port in ports}:
            self.channel.set(ports[0])
        if report:
            self.status.set(f"找到 {len(ports)} 个串口" if ports else "未检测到串口，可手动输入 COM 口")

    def refresh_channels(self, report=False):
        mode = self.transport.get()
        if mode == "UART":
            self.refresh_uart_ports(report)
        elif mode == "CANoe (Vector)":
            try:
                import can
                configs = can.detect_available_configs(interfaces=["vector"])
                physical = [c for c in configs if c.get("serial")]
                channels = physical or configs
                indices = tuple(str(c["channel_index"]) for c in channels)
                self.channel_box.configure(values=indices)
                if not self.connected and indices and self.channel.get() not in indices:
                    self.channel.set(indices[0])
                if report:
                    if physical:
                        desc = " / ".join(f'{c["channel_index"]}: SN {c["serial"]}' for c in physical)
                        self.status.set("Vector 通道 " + desc)
                    elif configs:
                        self.status.set("仅检测到 Vector 虚拟通道，请连接实体 CAN 接口")
                    else:
                        self.status.set("未检测到 Vector 通道，请检查 XL Driver 和设备")
            except Exception as exc:
                self.channel_box.configure(values=())
                self.status.set(f"Vector 通道扫描失败：{exc}")

    def transport_changed(self, _):
        mode = self.transport.get()
        self.node_entry.state(("disabled",) if mode == "UART" else ("!disabled",))
        if mode != "UART" and self.refresh_ports_button.cget("text") == "刷新串口":
            self.uart_port = self.channel.get()
        self.rate.set("115200" if mode == "UART" else "1000000")
        if mode == "UART":
            self.channel.set(self.uart_port)
            self.refresh_ports_button.configure(state="normal", text="刷新串口")
            self.refresh_uart_ports()
        elif mode == "CANoe (Vector)":
            self.refresh_ports_button.configure(state="normal", text="刷新通道")
            self.channel.set("0")
            self.refresh_channels(report=True)
        else:
            self.channel_box.configure(values=())
            self.refresh_ports_button.configure(state="disabled", text="刷新通道")
            self.channel.set("PCAN_USBBUS1")

    def toggle_connection(self):
        if self.connected:
            self.worker.post("disconnect")
            return
        try:
            channel = self.channel.get().strip()
            rate = int(self.rate.get())
            if not channel or rate <= 0:
                raise ValueError("请输入端口和有效波特率")
            mode = self.transport.get()
            if mode == "UART":
                kwargs = {"port": channel, "baud": rate}
            elif mode in ("PCAN", "CANoe (Vector)"):
                node = int(self.node.get())
                if not 1 <= node <= 127:
                    raise ValueError("CAN 节点号范围为 1–127")
                interface = "pcan" if mode == "PCAN" else "vector"
                if interface == "vector":
                    try:
                        channel_index = int(channel)
                    except ValueError:
                        raise ValueError("Vector 通道请输入非负整数索引")
                    if channel_index < 0:
                        raise ValueError("Vector 通道请输入非负整数索引")
                    # rmc treats a falsy channel as unspecified. Keep index 0 as "0".
                    channel = str(channel_index)
                kwargs = {"interface": interface, "channel": channel, "bitrate": rate, "node_id": node}
            else:
                raise ValueError("请选择有效的通信接口")
            self.connect_button.configure(state="disabled")
            self.status.set("正在连接并读取设备描述符…")
            self.worker.post("connect", kwargs)
        except ValueError as exc:
            self.status.set(str(exc))

    @staticmethod
    def number(text):
        value = float(text)
        if not math.isfinite(value):
            raise ValueError("给定必须是有限数值")
        return value

    def send_target(self):
        try:
            mode = self.mode.get()
            if mode == MODES[0]:
                rpm, ramp = (self.number(self.fields[key].get()) for key in ("rpm", "ramp"))
                if ramp <= 0:
                    raise ValueError("斜坡必须大于 0 RPM/s")
                motion = Motion(1, rpm * RAD_PER_RPM, ramp=ramp * RAD_PER_RPM)
            elif mode == MODES[3]:
                motion = Motion(IQ_MODE, self.number(self.fields["iq"].get()))
            else:
                use_position = self.capture_position.get()
                pos = 0.0 if use_position else math.radians(self.number(self.fields["position"].get()))
                if mode == MODES[1]:
                    motion = Motion(2, pos, use_position)
                else:
                    kp, kd, torque = (self.number(self.fields[key].get()) for key in ("kp", "kd", "torque"))
                    if kp < 0 or kd < 0:
                        raise ValueError("MIT 增益必须大于或等于 0")
                    motion = Motion(0, pos, use_position, kp=kp, kd=kd, torque=torque)
            self.worker.post("motion", motion)
        except ValueError as exc:
            self.status.set(str(exc))

    def parameter_action(self, action):
        selection = self.tree.selection()
        if not selection:
            self.status.set("请先选中一个参数")
            return
        name = selection[0]
        if action == "read":
            self.worker.post("read", name)
            return
        ep = self.entries[name]
        if "w" not in ep.get("access", ""):
            self.status.set("此参数只读")
            return
        raw = self.param_value.get().strip()
        try:
            if ep["type"] == "float":
                value = self.number(raw)
            elif ep["type"] == "bool":
                if raw.lower() not in ("true", "false", "1", "0"):
                    raise ValueError("布尔值请输入 true / false 或 1 / 0")
                value = raw.lower() in ("true", "1")
            else:
                value = int(raw, 0)
            self.worker.post("write", (name, value))
        except ValueError as exc:
            self.status.set(str(exc))

    def apply_connection(self, eps):
        self.connected = eps is not None
        self.firmware_version.set("固件版本 读取中…" if self.connected else "固件版本 —")
        if not self.connected and self.lab.busy:
            self.lab.event("lab_done", None)
        self.lab.connection(eps)
        self.encoder.connection(eps)
        self.connect_button.configure(text="断开" if self.connected else "连接", state="normal")
        self.set_buttons(self.connected)
        self.tune_supported = OUTER_TUNE_ENDPOINTS.issubset(ep["name"] for ep in eps or ())
        self.tune_button.configure(state="normal" if self.tune_supported else "disabled")
        if self.tree.get_children():
            self.tree.delete(*self.tree.get_children())
        self.entries.clear()
        self.parameter_description.set("")
        self.history.clear()
        if self.recording:
            self.toggle_recording()
        self.recent_samples.clear()
        self.last_record_sample = 0.0
        self.latest.clear()
        self.update_plot_mode(self.latest)
        self.position_text.set("当前位置 —")
        self.position_gain_readout.set("位置环 P · 当前 —")
        self.position_gain_input.set("")
        self.bulk_status.set("")
        for metric in self.metrics.values():
            metric.set("—")
        self.fault_readout.configure(fg=INK)
        self.update_fault_lights(None)
        self.set_state("已连接" if self.connected else "未连接",
                       "ready" if self.connected else "idle")
        for ep in eps or ():
            name = ep["name"]
            if not name.startswith("config.") or ep.get("type") not in (
                "bool", "float", "int8", "uint8", "int16", "uint16", "int32", "uint32",
            ):
                continue
            self.entries[name] = ep
            interval = f"{ep.get('min', '—')} ～ {ep.get('max', '—')}"
            tags = ("alternate",) if len(self.entries) % 2 == 0 else ()
            self.tree.insert("", "end", iid=name, tags=tags,
                             values=(name, "", self.parameter_brief(ep), ep.get("unit", ""),
                                     interval, ep.get("access", "")))
        if not any(ep["name"] == "action.zero" for ep in eps or ()):
            self.zero_button.configure(state="disabled")
        if not any("r" in ep.get("access", "") for ep in self.entries.values()):
            self.read_all_button.configure(state="disabled")
        gain_access = self.entries.get(POSITION_GAIN, {}).get("access", "")
        self.read_position_gain.configure(state="normal" if "r" in gain_access else "disabled")
        self.write_position_gain.configure(state="normal" if "w" in gain_access else "disabled")
        self.draw_chart()

    def apply_sample(self, data):
        self.latest = data
        position = data.get("telemetry.position")
        angle = f"{math.degrees(position):+.2f}" if position is not None and math.isfinite(position) else "—"
        self.position_text.set(f"当前位置 {angle}°" if angle != "—" else "当前位置 —")
        self.metrics["position"].set(angle)
        torque = data.get("telemetry.torque")
        self.metrics["torque"].set(f"{torque:+.2f}" if torque is not None and math.isfinite(torque) else "—")
        speed = data.get("telemetry.velocity")
        motor_speed = data.get("telemetry.velocity_motor")
        motor_rpm = None
        if motor_speed is not None and math.isfinite(motor_speed):
            motor_rpm = motor_speed / RAD_PER_RPM
        self.metrics["motor_speed"].set(f"{motor_rpm:+.1f}" if motor_rpm is not None else "—")
        iq = data.get("telemetry.i_q")
        id_current = data.get("telemetry.i_d")
        for key, value, fmt in (("speed", None if speed is None else speed / RAD_PER_RPM, "{:+.1f}"),
                                ("iq", iq, "{:+.2f}"), ("id", id_current, "{:+.2f}"),
                                ("bus", data.get("telemetry.v_bus"), "{:.1f}"),
                                ("fault", data.get("telemetry.fault"), "0x{:X}")):
            if value is not None:
                self.metrics[key].set(fmt.format(value))
        for path, _ in TEMPERATURE_METRICS:
            temperature = data.get(path)
            self.metrics[path].set(f"{temperature:.1f}" if temperature is not None
                                   and math.isfinite(temperature) else "—")
        gate = data.get("telemetry.gate_drive")
        fault = data.get("telemetry.fault", 0)
        self.update_fault_lights(data.get("telemetry.fault"))
        self.fault_readout.configure(fg=RED if fault else INK)
        self.set_state("故障" if fault else "已使能" if gate else "已连接 · 门极关闭",
                       "fault" if fault else "ready" if gate else "idle")
        self.update_plot_mode(data)
        _, actual_path, target_path, factor, _, _ = MOTION_PLOTS[self.plot_mode]
        points = (data.get(actual_path), data.get(target_path), iq, id_current)
        values = tuple(value * multiplier if value is not None and math.isfinite(value) else None
                       for value, multiplier in zip(points, (factor, factor, 1.0, 1.0)))
        bus_voltage = data.get("telemetry.v_bus")
        if bus_voltage is not None and not math.isfinite(bus_voltage):
            bus_voltage = None
        values += (motor_rpm if self.plot_mode == MODES[0] else None, bus_voltage)
        now = time.monotonic()
        self.record_sample(now, data)
        if any(value is not None for value in values) and now - self.last_plot >= 0.045:
            self.last_plot = now
            self.history.append((now, *values))
            self.draw_chart()

    def draw_chart(self):
        c = self.chart
        c.delete("all")
        width, height = c.winfo_width(), c.winfo_height()
        if width < 150 or height < 110:
            return
        now = self.history[-1][0] if self.history else 0.0
        rows = [row for row in self.history if now - row[0] <= 8.0]
        title, _, _, _, actual_label, target_label = MOTION_PLOTS[self.plot_mode]
        plots = [(title, ((1, CYAN, actual_label), (2, BLUE, target_label)))]
        if self.plot_mode == MODES[0]:
            plots.append(("电机轴转速（RPM）", ((5, CYAN, "实测"),)))
        plots.append(("双轴电流（A）", ((3, CYAN, "Iq"), (4, BLUE, "Id"))))
        plots.append(("母线电压（V）", ((6, CYAN, "实测"),)))
        box_height = height / len(plots)
        for section, (title, columns) in enumerate(plots):
            x0, x1 = 72, width - 17
            y0, y1 = section * box_height + 36, (section + 1) * box_height - 24
            if y1 <= y0:
                continue
            c.create_text(10, y0 - 19, anchor="w", text=title, fill=INK,
                          font=(UI_FONT, 10, "bold"))
            if width >= 310:
                for offset, (_, color, label) in enumerate(columns):
                    x = x1 - 55 - 60 * (len(columns) - 1 - offset)
                    c.create_line(x, y0 - 19, x + 15, y0 - 19, fill=color, width=2,
                                  dash=(4, 3) if offset else ())
                    c.create_text(x + 19, y0 - 19, anchor="w", text=label, fill=MUTED,
                                  font=(UI_FONT, 9))
            values = [row[i] for row in rows for i, _, _ in columns if row[i] is not None]
            position_plot = section == 0 and self.plot_mode == MODES[1]
            motor_plot = section == 1 and self.plot_mode == MODES[0]
            voltage_plot = section == len(plots) - 1
            auto_center = position_plot or motor_plot or voltage_plot
            midpoint = (min(values) + max(values)) / 2 if auto_center and values else 0.0
            peak = max((abs(value - midpoint) for value in values), default=0.0)
            scale = max(0.5 if position_plot or voltage_plot else 1.0, peak * 1.10)
            plot_background = c.create_rectangle(x0, y0, x1, y1, fill=BG, outline="")
            mid_y = (y0 + y1) / 2
            for seconds in (8, 6, 4, 2, 0):
                x = x1 - seconds * (x1 - x0) / 8
                c.create_line(x, y0, x, y1, fill=GRID)
                c.create_text(x, y1 + 12, text=f"{-seconds} s", fill=MUTED,
                              font=("Segoe UI", 9))
            for level in (1, 0, -1):
                y = y0 + (1 - level) * (y1 - y0) / 2
                c.create_line(x0, y, x1, y, fill=GRID if level else BASELINE)
                c.create_text(x0 - 7, y, anchor="e", text=f"{midpoint + level * scale:.1f}", fill=MUTED)
            if not values:
                c.create_text((x0 + x1) / 2, (y0 + y1) / 2,
                              text="等待测试", fill=MUTED)
            for series, (index, color, _) in enumerate(columns):
                coords = []
                for row in rows:
                    if row[index] is None:
                        continue
                    x = x1 - (now - row[0]) * (x1 - x0) / 8.0
                    y = mid_y - (row[index] - midpoint) / scale * (y1 - y0) / 2
                    coords.extend((x, y))
                if len(coords) >= 4:
                    if series == 0:
                        area = c.create_polygon(coords[0], mid_y, *coords, coords[-2], mid_y,
                                                fill=TRACE_FILL, outline="")
                        c.tag_raise(area, plot_background)
                    c.create_line(*coords, fill=color, width=2, dash=(5, 3) if series else ())

    def update(self):
        if self.closing:
            if self.worker.is_alive():
                self.root.after(35, self.update)
            else:
                self.root.destroy()
            return
        while True:
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "connection":
                self.apply_connection(value)
            elif event == "firmware_version":
                if self.connected:
                    self.firmware_version.set("固件版本 " + (value or "未获取"))
            elif event.startswith("encoder_"):
                self.encoder.event(event, value)
            elif event.startswith("lab_"):
                self.lab.event(event, value)
            elif event == "message":
                self.status.set(value)
                self.connect_button.configure(state="normal")
            elif event == "sample":
                self.apply_sample(value)
            elif event == "bulk":
                self.bulk_status.set(value)
            elif event == "tuning":
                self.tune_button.configure(state="disabled" if value or not self.tune_supported else "normal")
            elif event == "export":
                self.export_button.configure(state="normal")
                self.status.set(value)
            elif event == "parameter":
                name, data = value
                if name == "config.i_bw" and self.lab.supported:
                    self.lab.event("lab_info", (self.lab.fs, data))
                if name == POSITION_GAIN and isinstance(data, (int, float)):
                    self.position_gain_readout.set(f"位置环 P · 当前 {data:.6g}")
                    self.position_gain_input.set(f"{data:.6g}")
                if name in self.entries:
                    self.tree.set(name, "value", str(data))
                    if name in self.tree.selection():
                        self.param_value.set(str(data))
        self.root.after(35, self.update)

    def close(self):
        self.closing = True
        self.set_buttons(False)
        self.connect_button.configure(state="disabled")
        self.status.set("正在关闭连接…")
        self.worker.shutdown_requested.set()


def main():
    parser = argparse.ArgumentParser(description="RobotMC 独立台架上位机")
    parser.add_argument("--port", default="COM45", help="初始显示的 UART 端口")
    args = parser.parse_args()
    root = tk.Tk()
    BenchApp(root, args.port)
    root.mainloop()


if __name__ == "__main__":
    main()
