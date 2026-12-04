# robot_mc · HPM6E8Y

Open `hpm_mctrl/mctrl/hpm6e00evk_flash_xip_debug/segger_embedded_studio/fix_duty_cycle.emProject` with SEGGER Embedded Studio 8.24 and rebuild Debug. With emBuild on PATH, `make` rebuilds the same target. The ELF and BIN are in `Output/Debug/Exe` next to the project.

PWM0 drives the 40 kHz controller in `Core/Src/main.c`. ADC2/3 measure U/V. Two SPI-DMA channels supply 21-bit encoder angles mapped into the controller's 16-bit angle units. Current and bus voltage scaling and protection thresholds retain the provisional robot_mc values. Verify phase mapping, ADC scaling, valid shunt windows, PWM polarity, deadtime and ISR timing on the target board.

The board console UART accepts menu commands and framed endpoints. The CAN protocol layer uses the replaceable offline backend in `hpm_mctrl/mctrl/foc_driver/can_backend.c`. Flash configuration uses two 8 KiB slots at XPI offsets 0x3fc000 and 0x3fe000. The target uses the supplied HPM6E00EVK XIP startup. CAN OTA requires a separate HPM bootloader.

`make check` verifies generated endpoint files. `make hosttest` exercises the portable control laws, CAN codec, preference codec and endpoint protocol on the host.
