"""Standalone Windows bench GUI backed by the installed robotmc package."""

import argparse
import math
import queue
import threading
import time
import tkinter as tk
from collections import deque
from dataclasses import dataclass
from tkinter import messagebox, ttk

from rmc import EpError, TransportError, connect


RAD_PER_RPM = 2 * math.pi / 60
FEEDBACK = (
    "telemetry.velocity", "telemetry.v_setpoint", "telemetry.i_q",
    "telemetry.i_d", "telemetry.v_bus", "telemetry.fault",
    "telemetry.gate_drive", "telemetry.position", "command.mode",
    "system.save_status",
)
CAN_BACKENDS = ("slcan", "pcan", "socketcan", "gs_usb", "vector", "kvaser", "ixxat")
MODES = ("速度环 CSV", "位置环 CSP", "阻抗 MIT")


@dataclass
class Motion:
    mode: int
    target: float
    capture_position: bool = False
    ramp: float = 0.0
    kp: float = 0.0
    kd: float = 0.0
    torque: float = 0.0

    @property
    def refresh_path(self):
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

    def idle(self, force=False):
        self.motion = None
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
        self.motion = None
        self.owned_gate = False
        self.original_timeout = None
        self.samples.clear()
        self.emit("connection", None)

    def attach(self, kwargs):
        self.device = self.opener(timeout=0.25, **kwargs)
        required = ("telemetry.gate_drive", "telemetry.fault", "telemetry.velocity",
                    "command.mode", "command.v_des", "config.can_timeout",
                    "action.motor_mode", "action.idle_mode")
        missing = [name for name in required if name not in self.device.by_name]
        if missing:
            raise RuntimeError("设备缺少端点：" + ", ".join(missing))
        self.poll_index = 0
        self.next_read = 0.0
        self.emit("connection", list(self.device.by_name.values()))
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
        if self.motion:
            if self.motion.mode != motion.mode or motion.mode == 0:
                raise ValueError("请先停机，再切换控制模式或重设 MIT 参数")
            if motion.capture_position:
                motion.target = self.read("telemetry.position")
            self.motion = motion
            self.next_send = 0.0
            return

        if motion.capture_position:
            motion.target = self.read("telemetry.position")
        old_timeout = int(self.read("config.can_timeout"))
        lease_ms = min(old_timeout, 100) if old_timeout > 0 else 100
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
        else:
            self.write("command.p_des", motion.target)
            self.write("command.v_des", 0.0)
            self.write("command.t_ff", motion.torque)
            self.write("command.kd", motion.kd)
            self.write("command.kp", motion.kp)
        self.write("command.mode", motion.mode)
        self.motion = motion
        self.last_sent = self.next_send = time.monotonic()
        self.emit("message", f"给定已下发，驱动超时 {lease_ms} ms")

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

    def poll(self, now):
        name = FEEDBACK[self.poll_index]
        self.poll_index = (self.poll_index + 1) % len(FEEDBACK)
        self.next_read = now + 0.004
        if name not in self.device.by_name:
            return
        value = self.read(name)
        self.samples[name] = value
        if self.zero_pending and name == "system.save_status":
            self.check_zero(now, value)
        if self.motion and (
            (name == "telemetry.fault" and value)
            or (name == "telemetry.gate_drive" and not value)
            or (name == "command.mode" and value != self.motion.mode)
        ):
            # Fault protection in the firmware already shuts off the gate.
            # Keep latched faults visible until the user explicitly clears them.
            self.motion = None
            if name == "command.mode" or (name == "telemetry.gate_drive"
                                            and not self.samples.get("telemetry.fault")):
                if not self.read("telemetry.fault"):
                    self.idle(force=True)
            self.emit("message", "运动已中止，请检查模式和故障状态")
        if self.poll_index == 0 or name in ("telemetry.fault", "telemetry.gate_drive"):
            self.emit("sample", self.samples.copy())

    def dispatch(self, action, value, epoch):
        if action == "connect":
            if self.device:
                self.disconnect()
            self.attach(value)
        elif action == "disconnect":
            self.disconnect()
        elif not self.device:
            raise ValueError("请先连接设备")
        elif action in ("enable", "motion") and epoch != self.motion_epoch:
            return
        elif self.zero_pending and action in ("enable", "motion", "write", "action"):
            raise ValueError("请等待机械零点设置完成")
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


BG, PANEL, INK, MUTED = "#edf2f5", "#ffffff", "#142a39", "#526c7c"
NAV, CYAN, BLUE, RED = "#122c3d", "#008773", "#2264ad", "#a63137"


class BenchApp:
    def __init__(self, root, port):
        self.root = root
        self.events = queue.Queue()
        self.worker = LinkWorker(self.events)
        self.worker.start()
        self.closing = False
        self.entries = {}
        self.history = deque(maxlen=420)
        self.latest = {}
        self.last_plot = 0.0
        self.connected = False
        self.buttons = []
        self.root.title("RobotMC 电机台架")
        self.root.geometry("1080x770")
        self.root.minsize(840, 660)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.style()
        self.build(port)
        self.root.after(35, self.update)

    def style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10), foreground=INK)
        style.configure("TButton", padding=(12, 7))
        style.configure("Stop.TButton", background=RED, foreground="white")
        style.map("Stop.TButton", background=[("active", "#85292e")])
        style.configure("Run.TButton", background=CYAN, foreground="white")
        style.map("Run.TButton", background=[("active", "#006f60")])
        style.configure("Treeview", rowheight=27, foreground=INK, background=PANEL)
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(21, 8))

    def build(self, port):
        head = tk.Frame(self.root, bg=NAV, padx=22, pady=16)
        head.pack(fill="x")
        tk.Label(head, text="RobotMC 电机台架", bg=NAV, fg="white",
                 font=("Microsoft YaHei UI", 18, "bold")).pack(side="left")
        self.state_text = tk.StringVar(value="未连接")
        tk.Label(head, textvariable=self.state_text, bg=NAV, fg="#b3e9df",
                 font=("Microsoft YaHei UI", 11)).pack(side="right")

        links = tk.Frame(self.root, bg=BG, padx=18, pady=13)
        links.pack(fill="x")
        self.transport = tk.StringVar(value="UART")
        self.channel = tk.StringVar(value=port)
        self.rate = tk.StringVar(value="115200")
        self.node = tk.StringVar(value="1")
        selector = ttk.Combobox(links, textvariable=self.transport, values=("UART", *CAN_BACKENDS),
                                state="readonly", width=11)
        selector.pack(side="left", padx=(0, 10))
        selector.bind("<<ComboboxSelected>>", self.transport_changed)
        for label, var, width in (("端口 / 通道", self.channel, 15),
                                  ("波特率", self.rate, 10), ("CAN 节点", self.node, 4)):
            ttk.Label(links, text=label).pack(side="left", padx=(0, 4))
            ttk.Entry(links, textvariable=var, width=width).pack(side="left", padx=(0, 10))
        self.connect_button = ttk.Button(links, text="连接", command=self.toggle_connection)
        self.connect_button.pack(side="left")
        self.stop_button = ttk.Button(links, text="停机", style="Stop.TButton",
                                      command=self.worker.stop_motion)
        self.stop_button.pack(side="right")
        self.buttons.append(self.stop_button)

        tabs = ttk.Notebook(self.root)
        tabs.pack(fill="both", expand=True, padx=18, pady=(0, 4))
        control = tk.Frame(tabs, bg=BG)
        params = tk.Frame(tabs, bg=BG)
        tabs.add(control, text="运动与监测")
        tabs.add(params, text="参数与标定")
        self.build_control(control)
        self.build_parameters(params)

        self.status = tk.StringVar(value="连接到已标定的控制器后可使能运动。")
        tk.Label(self.root, textvariable=self.status, anchor="w", padx=20, pady=8,
                 bg=BG, fg=MUTED).pack(fill="x")
        self.set_buttons(False)

    def add_button(self, parent, text, command, side="left", style=None):
        kwargs = {"style": style} if style else {}
        button = ttk.Button(parent, text=text, command=command, **kwargs)
        button.pack(side=side, padx=4)
        self.buttons.append(button)
        return button

    def build_control(self, parent):
        sidebar = tk.Frame(parent, bg=PANEL, padx=14, pady=14, width=250)
        sidebar.pack(side="left", fill="y", padx=(0, 10))
        self.mode = tk.StringVar(value=MODES[0])
        mode_box = ttk.Combobox(sidebar, textvariable=self.mode, values=MODES,
                                state="readonly", width=17)
        mode_box.pack(fill="x", pady=(0, 8))
        mode_box.bind("<<ComboboxSelected>>", self.show_mode)
        self.mode_fields = tk.Frame(sidebar, bg=PANEL)
        self.mode_fields.pack(fill="x")
        self.fields = {key: tk.StringVar(value=value) for key, value in (
            ("rpm", "0"), ("ramp", "10"), ("position", "0"),
            ("kp", "2.0"), ("kd", "0.10"), ("torque", "0"),
        )}
        self.capture_position = tk.BooleanVar(value=True)
        self.show_mode()
        actions = tk.Frame(sidebar, bg=PANEL)
        actions.pack(fill="x", pady=(8, 2))
        self.add_button(actions, "使能", lambda: self.worker.post("enable"))
        self.add_button(actions, "下发给定", self.send_target, style="Run.TButton")

        panel = tk.Frame(parent, bg=PANEL, padx=12, pady=12)
        panel.pack(side="left", fill="both", expand=True)
        tiles = tk.Frame(panel, bg=PANEL)
        tiles.pack(fill="x", pady=(0, 9))
        self.metrics = {}
        for key, label in (("speed", "输出轴转速"), ("iq", "Iq 电流"), ("id", "Id 电流"),
                           ("bus", "母线电压"), ("fault", "故障位")):
            cell = tk.Frame(tiles, bg=BG, padx=10, pady=8)
            cell.pack(side="left", fill="x", expand=True, padx=3)
            tk.Label(cell, text=label, bg=BG, fg=MUTED).pack(anchor="w")
            variable = tk.StringVar(value="—")
            tk.Label(cell, textvariable=variable, bg=BG, fg=INK,
                     font=("Segoe UI", 15, "bold")).pack(anchor="w")
            self.metrics[key] = variable
        self.chart = tk.Canvas(panel, bg=PANEL, highlightthickness=0)
        self.chart.pack(fill="both", expand=True)
        self.chart.bind("<Configure>", lambda _: self.draw_chart())

    def show_mode(self, _=None):
        for widget in self.mode_fields.winfo_children():
            widget.destroy()
        mode = self.mode.get()
        fields = [("rpm", "输出轴目标 RPM"), ("ramp", "斜坡 RPM/s")] if mode == MODES[0] else [
            ("position", "输出轴位置 °"),
        ]
        if mode == MODES[2]:
            fields += [("kp", "Kp  N·m/rad"), ("kd", "Kd  N·m/(rad/s)"), ("torque", "前馈 N·m")]
        for row, (key, label) in enumerate(fields):
            tk.Label(self.mode_fields, text=label, bg=PANEL, fg=MUTED, anchor="w").grid(
                row=row, column=0, sticky="w", pady=5)
            ttk.Entry(self.mode_fields, textvariable=self.fields[key], width=9).grid(
                row=row, column=1, padx=(6, 0), pady=5)
        if mode != MODES[0]:
            ttk.Checkbutton(self.mode_fields, text="以当前位置为目标",
                            variable=self.capture_position).grid(columnspan=2, sticky="w", pady=8)

    def build_parameters(self, parent):
        actions = tk.Frame(parent, bg=BG, pady=8)
        actions.pack(fill="x")
        for label, path in (("开始标定", "action.calibrate"), ("清故障", "action.clear_fault"),
                            ("保存到 Flash", "action.save")):
            self.add_button(actions, label, lambda p=path: self.worker.post("action", p))
        self.zero_button = self.add_button(actions, "设当前位置为机械零点", self.set_zero)
        self.position_text = tk.StringVar(value="当前位置 —")
        ttk.Label(actions, textvariable=self.position_text).pack(side="left", padx=8)
        table = tk.Frame(parent, bg=BG)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("parameter", "value", "unit", "range", "access"),
                                 show="headings", selectmode="browse")
        for key, label, width in (("parameter", "配置参数", 285), ("value", "当前值", 104),
                                  ("unit", "单位", 88), ("range", "范围", 148),
                                  ("access", "权限", 85)):
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda _: self.parameter_action("read"))
        editor = tk.Frame(parent, bg=BG, pady=9)
        editor.pack(fill="x")
        self.param_value = tk.StringVar()
        ttk.Entry(editor, textvariable=self.param_value, width=19).pack(side="left", padx=4)
        self.add_button(editor, "读取选中参数", lambda: self.parameter_action("read"))
        self.add_button(editor, "写入 RAM", lambda: self.parameter_action("write"))
        self.read_all_button = self.add_button(editor, "一键读取全部参数", self.read_all_parameters)
        self.bulk_status = tk.StringVar()
        ttk.Label(editor, textvariable=self.bulk_status).pack(side="left", padx=8)

    def set_zero(self):
        if self.latest.get("telemetry.gate_drive"):
            self.status.set("请先停机并关闭门极")
            return
        if messagebox.askyesno("设置机械零点",
                               "请确认输出轴已静止并处于所需零位。\n"
                               "确认后，当前位置将设为 0°，固件会将当前配置保存到 Flash。",
                               parent=self.root, default="no"):
            self.worker.post("action", "action.zero")

    def read_all_parameters(self):
        names = tuple(name for name, ep in self.entries.items() if "r" in ep.get("access", ""))
        if names:
            self.worker.post("read_all", names)

    def set_buttons(self, connected):
        for button in self.buttons:
            button.configure(state="normal" if connected else "disabled")

    def transport_changed(self, _):
        mode = self.transport.get()
        self.rate.set("115200" if mode == "UART" else "1000000")
        suggested = {"pcan": "PCAN_USBBUS1", "socketcan": "can0",
                     "gs_usb": "0", "vector": "0", "kvaser": "0", "ixxat": "0"}
        self.channel.set(suggested.get(mode, "COM45" if mode == "UART" else "COM3"))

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
            else:
                node = int(self.node.get())
                if not 1 <= node <= 127:
                    raise ValueError("CAN 节点号范围为 1–127")
                kwargs = {"interface": mode, "channel": channel, "bitrate": rate, "node_id": node}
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
        self.connect_button.configure(text="断开" if self.connected else "连接", state="normal")
        self.set_buttons(self.connected)
        if self.tree.get_children():
            self.tree.delete(*self.tree.get_children())
        self.entries.clear()
        self.history.clear()
        self.latest.clear()
        self.position_text.set("当前位置 —")
        self.bulk_status.set("")
        for metric in self.metrics.values():
            metric.set("—")
        self.state_text.set("已连接" if self.connected else "未连接")
        for ep in eps or ():
            name = ep["name"]
            if not name.startswith("config.") or ep.get("type") not in (
                "bool", "float", "int8", "uint8", "int16", "uint16", "int32", "uint32",
            ):
                continue
            self.entries[name] = ep
            interval = f"{ep.get('min', '—')} ～ {ep.get('max', '—')}"
            self.tree.insert("", "end", iid=name, values=(name, "", ep.get("unit", ""), interval,
                                                        ep.get("access", "")))
        if not any(ep["name"] == "action.zero" for ep in eps or ()):
            self.zero_button.configure(state="disabled")
        if not any("r" in ep.get("access", "") for ep in self.entries.values()):
            self.read_all_button.configure(state="disabled")
        self.draw_chart()

    def apply_sample(self, data):
        self.latest = data
        position = data.get("telemetry.position")
        if position is not None:
            self.position_text.set(f"当前位置 {math.degrees(position):+.2f}°")
        speed = data.get("telemetry.velocity")
        target = data.get("telemetry.v_setpoint")
        iq = data.get("telemetry.i_q")
        id_current = data.get("telemetry.i_d")
        for key, value, fmt in (("speed", None if speed is None else speed / RAD_PER_RPM, "{:+.1f} RPM"),
                                ("iq", iq, "{:+.2f} A"), ("id", id_current, "{:+.2f} A"),
                                ("bus", data.get("telemetry.v_bus"), "{:.1f} V"),
                                ("fault", data.get("telemetry.fault"), "0x{:X}")):
            if value is not None:
                self.metrics[key].set(fmt.format(value))
        gate = data.get("telemetry.gate_drive")
        fault = data.get("telemetry.fault", 0)
        self.state_text.set("故障" if fault else "已使能" if gate else "已连接 · 门极关闭")
        now = time.monotonic()
        if (all(value is not None and math.isfinite(value) for value in (speed, target, iq, id_current))
                and now - self.last_plot >= 0.045):
            self.last_plot = now
            self.history.append((now, speed / RAD_PER_RPM, target / RAD_PER_RPM, iq, id_current))
            self.draw_chart()

    def draw_chart(self):
        c = self.chart
        c.delete("all")
        width, height = c.winfo_width(), c.winfo_height()
        if width < 150 or height < 110:
            return
        now = self.history[-1][0] if self.history else 0.0
        rows = [row for row in self.history if now - row[0] <= 8.0]
        for section, title, columns in (
            (0, "输出轴速度  RPM    实测 / 给定", ((1, CYAN), (2, BLUE))),
            (1, "dq 电流  A    Iq / Id", ((3, CYAN), (4, BLUE))),
        ):
            x0, x1 = 50, width - 16
            box_height = height / 2
            y0, y1 = section * box_height + 31, (section + 1) * box_height - 13
            if y1 <= y0:
                continue
            c.create_text(8, y0 - 16, anchor="w", text=title, fill=INK,
                          font=("Microsoft YaHei UI", 10, "bold"))
            peak = max((abs(row[i]) for row in rows for i, _ in columns), default=0.0)
            scale = max(1.0, peak * 1.10)
            for level in (1, 0, -1):
                y = y0 + (1 - level) * (y1 - y0) / 2
                c.create_line(x0, y, x1, y, fill="#dce6ec")
                c.create_text(x0 - 7, y, anchor="e", text=f"{level * scale:.1f}", fill=MUTED)
            if not rows:
                c.create_text((x0 + x1) / 2, (y0 + y1) / 2,
                              text="等待遥测", fill=MUTED)
            for index, color in columns:
                coords = []
                for row in rows:
                    x = x1 - (now - row[0]) * (x1 - x0) / 8.0
                    y = y0 + (1 - row[index] / scale) * (y1 - y0) / 2
                    coords.extend((x, y))
                if len(coords) >= 4:
                    c.create_line(*coords, fill=color, width=2)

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
            elif event == "message":
                self.status.set(value)
                self.connect_button.configure(state="normal")
            elif event == "sample":
                self.apply_sample(value)
            elif event == "bulk":
                self.bulk_status.set(value)
            elif event == "parameter":
                name, data = value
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
