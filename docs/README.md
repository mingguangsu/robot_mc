# 文档

当前目标为 HPM6E8Y 三相 FOC 关节控制器。固件源码版本为 **1.1.1**，设备实际版本可读 `system.fw_version_major/minor/revision`。构建见[仓库首页](../README.md)。

| 文档 | 内容 |
|---|---|
| [USER.md](USER.md) | HPM 连接、CAN 遥测、配置保存及通用操作 |
| [DEV.md](DEV.md) | HPM 集成入口、控制和协议实现、参数生成与持久化 |
| [parameters.md](parameters.md) | 从 `params.json` 生成的参数、动作与遥测清单 |

## HPM 首次连接

出厂使用 CyberBeast、Classic CAN 1 Mbit/s、节点 1。CAN 接收工具启用 29 位扩展帧并使用正常模式，启动完成后应看到约 100 ms 一帧的心跳。在设备尚未学习其他主站且使用默认地址时，心跳 ID 为 `0x19200404`。

安装 `robotmc` 后，可在电机禁用时通过 CAN 适配器查询母线电压。以下示例的 `COM3` 是 CANable 的串口，按实际连接调整。

```powershell
rmc --interface slcan --channel COM3 --bitrate 1000000 --can-id 1 get telemetry.v_bus
```

板上保存的 CAN 参数可能覆盖默认值。心跳验证板到上位机的发送方向，成功读到 endpoint 应答可验证双向通信。详情见[CAN 遥测](USER.md#hpm-连接与-can-遥测)和[配置保存](USER.md#3-保存)。

## HPM 固件更新

当前使用 SEGGER/J-Link 烧录。现有 `rmc flash` 和 `tools/blcan.py` 默认升级流程面向 N32 OpenBootloader。HPM 的 XPI NOR 布局和启动入口不同，当前工程尚未接通 HPM CAN OTA。
