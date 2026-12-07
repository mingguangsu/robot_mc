# robot_mc · HPM6E8Y

当前工程是基于 HPM6E8Y 的三相 FOC 关节控制固件。用户操作见[文档入口](docs/README.md)，参数定义见[生成参数表](docs/parameters.md)。

## 构建

用 SEGGER Embedded Studio 打开 [HPM 工程](hpm_mctrl/mctrl/hpm6e00evk_flash_xip_debug/segger_embedded_studio/fix_duty_cycle.emProject) 并构建 Debug。若 `emBuild` 已加入 PATH，可在仓库根目录运行 `make`。ELF 和 BIN 位于工程旁的 `Output/Debug/Exe`。

## 当前硬件与接口

- PWM0 提供 40 kHz 控制时基。ADC2/ADC3 采样 U/V 相电流，W 相由两相重建。SPI DMA 读取编码器，控制层使用 16 位单圈角度。
- CAN 已接入 MCAN0。出厂默认 CyberBeast、Classic CAN 1 Mbit/s、节点 1、100 ms 心跳。串口控制台提供菜单和串行 endpoint。
- HPM 通过 XPI NOR 的两块 8 KiB 配置区保存参数。现有 `rmc flash` 面向 N32 OpenBootloader。HPM 固件使用 SEGGER/J-Link 烧录，CAN OTA 需要适配 HPM Bootloader。
- 板级换算采用 499 kΩ / 21 kΩ 母线分压、1 mΩ 相电流分流和 20 倍增益。出厂运行峰值电流限制为 60 A，输出转矩限制为 100 N·m，减速比为 18:1。设备已保存的参数会在上电时覆盖出厂默认值。

`make check` 校验生成文件，`make hosttest` 在主机验证可移植控制律、CAN 编解码、配置记录和 endpoint 协议。实板需单独验证相序、采样比例、低边采样窗口、PWM 极性、死区、故障关断及 ISR 耗时。
