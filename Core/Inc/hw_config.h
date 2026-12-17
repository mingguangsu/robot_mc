#ifndef HW_CONFIG_H
#define HW_CONFIG_H

/* Board calibration values are provisional until HPM bench verification. */
#define INVERT_DTC 		0
#define ENC_CPR			65536				// Encoder counts per revolution
#define INV_CPR			1.0f/ENC_CPR
/* 齿轮式双编的第二路编码器（输出轴侧）：同一颗 KTH7823、同一个 SPI1，只是 NSS
 * 独立（PD1）。帧格式/分辨率与主编码器相同，所以 CPR 和读命令直接复用。
 * 只在主循环里读（上电恢复、标定、gear_read），不进 40 kHz 中断 —— 见
 * position_sensor.c 的 ps_sec_read()。 */
#define SEC_ENC_CPR		ENC_CPR

/* Misc. GPIO */

/* CAN (the FDCAN2_InitType is defined in can.c; the old CAN_H = hcan1 alias was
 * removed - it was an ST-hal leftover and was never used) */

/* Other hardware-related constants */
/* HPM ADC16 samples are reduced to 12-bit counts by motor_adc_read().
 * U, V and W current offsets are measured at startup and subtracted in foc.c. */
#define ADC_VREF                 3.3f
#define ADC_FULL_SCALE           4096.0f
#define R_SHUNT                  0.001f    // Inline phase shunt (ohm)
#define CURRENT_SENSE_GAIN       20.0f     // Amplifier voltage gain (V/V)
#define VBUS_R_TOP_KOHM          499.0f
#define VBUS_R_BOTTOM_KOHM       21.0f
#define I_SCALE                  ((ADC_VREF / ADC_FULL_SCALE) / (R_SHUNT * CURRENT_SENSE_GAIN))
#define V_SCALE                  ((ADC_VREF / ADC_FULL_SCALE) * ((VBUS_R_TOP_KOHM + VBUS_R_BOTTOM_KOHM) / VBUS_R_BOTTOM_KOHM))
/* 下列调制、采样窗口和死区注释沿用 N32。HPM 在重载点采样，
 * 半窗口约为 (1-duty) × PWM 半周期，15% 对应 20 kHz 下的 3.75 µs。
 * HPM 硬件死区由 drv_pwm.h 的 PWM_DEAD_AREA_TICK 设置。 */
/* 调制上限（PWM 占空比的上界）。SVPWM 的线性极限（相电压峰值 = v_bus/√3）对应
 * 的占空比跨度是 1.0，这里留 10% 给死区与低边采样窗口，所以取 0.9，而原来的 0.7 等于
 * 白扔 30% 的母线电压（v_max 只有 0.404*v_bus，取 0.9 后是 0.52*v_bus）。
 *
 * 带来的连带变化（改这个值等于改"指令单位 → 伏特"的换算）：
 *  - V_PER_CMD 由 1.2369 变成 0.9623 V/单位。CAL_V_PER_CMD 已经指向它，标定
 *    （R/L/λ 都是物理量）不受影响；电流环 k = 2π*i_bw*L/V_PER_CMD 按比例变大，
 *    但 k*V_PER_CMD 不变，**物理穿越频率不变**；兜底常量 K_SCALE 必须同步。
 *  - duty 越大，最低的那一相低边导通越短：满调制时它只剩 ~1.7% 的窗口
 *    （CCR 接近 AR，低边几乎不导通），由 I_SAMPLE_MIN_LOW_FRAC 判据按 KCL 重建。
 *    ⚠ 提高这个值前先看低边门极波形，别只看数字。 */
#define DTC_MAX 			0.9f          	// Max duty cycle (calibration converts its voltages with CAL_V_PER_CMD - see calibration.c)
#define DTC_MIN 			0.0f          	// Min duty cycle
/* 低边电流采样的最小低边导通窗口（占 PWM 周期的比例）。低边分流电阻只在低边
 * MOSFET 导通时才有相电流流过；PWM1 下低边是 CHx 的互补（CNT > CCR 才导通），
 * 而三路注入 ADC 固定在 PWM 峰值触发，所以一相的窗口 = AR - CCR。
 * 本机 INVERT_DTC = 1 时 CCR = AR*(1-dtc) ⇒ 窗口 ∝ dtc：**duty 最小的那一相**
 * 低边几乎不导通、读数不可信，改由另外两相按 KCL 重建（phase_current_law.h，
 * analog_sample()）。0.15 表示"低边至少导通 15% 周期"= 450 tick ≈ 1.9 µs
 * （再扣掉 20 tick 死区），大致相当于调制深度 > 70% 时开始介入。
 * 与 DTC_MAX = 0.9 的关系：满调制时最底下那一相的 duty 只剩 ~0.017（窗口 ~50 tick），
 * 判据必然介入；min-max 注入保证同一时刻最多只有一相贴近底部，所以"只补一相"够用。
 * 设为 0 等于关闭这条判据（三相一律用实测值，加注释说明原因）。 */
#define I_SAMPLE_MIN_LOW_FRAC	0.15f
/* 死区补偿不是编译期常量：强度/平滑宽度是 config.dt_comp / config.dt_comp_tol
 * （params.json），算法在 Core/Inc/dtc_comp.h。硬件死区 = tim.c 的 DeadTime = 20 tick，
 * 中心对齐一个周期 2*AR = 6000 tick ⇒ 20/6000 = 0.00333，这就是出厂默认值；
 * 再往上加的部分是器件正向压降（见 docs/DEV.md "死区补偿"）。 */
#define PWM_FREQUENCY           20000U  // PWM and current-loop frequency (Hz)
#define CONTROL_CYCLES_PER_MS   (PWM_FREQUENCY / 1000U)
#define DT                      (1.0f / (float)PWM_FREQUENCY)
/* 硬件版本（system.hw_version_*；CYBERBEAST 的 QUERY_DEVICE_INFO 也报这组值）。
 * CBL89 板。换板/改版必须同步这三行 —— 上位机靠它区分引脚与量程。 */
#define HW_VERSION_MAJOR	4
#define HW_VERSION_MINOR	2
#define HW_VERSION_VARIANT	55
/* dq 电压指令 → 物理伏特：svm() 把 dq 电压按 v_scale = v_bus*(DTC_MAX-DTC_MIN)*sqrt(1/3)
 * 归一化，所以 1 个指令单位 = 0.5/((DTC_MAX-DTC_MIN)*sqrt(1/3)) 伏。
 * 标定（calibration.c 的 CAL_V_PER_CMD）和母线功率估算（foc.c 的 i_bus）共用它，
 * 改 svm()/DTC_MAX/DTC_MIN 时必须同步（sqrt(1/3) 与 math_ops.h 的 SQRT1_3 同值） */
#define V_PER_CMD			(0.5f/((DTC_MAX-DTC_MIN)*0.57735026919f))
/* 外环分频上限。速度环最低 40 kHz/100 = 400 Hz，仍远高于速度估计的可用带宽；
 * 再低就只是把相位裕度白白送掉 */
#define MOTION_PRESCALER_MAX	100
#define EN_ENC_LINEARIZATION 1				// Enable/disable encoder linearization
#define V_BUS_MAX			60.0f			// max drive voltage - torque command is cut above this (soft limit).
											// The hard overvoltage / undervoltage limits are configuration
											// parameters (config.vbus_ov_trip, default 67 V; config.vbus_uv_trip,
											// default 0 = off) - see check_faults()

/* Peak phase current command. At 60 A the 1.2x trip is 72 A (nominal ADC span +/-82.5 A). */
#define I_MAX_LIMIT             60.0f			// Hard upper bound for I_MAX (A)
#define I_OC_FAULT_FACTOR	1.2f			// Overcurrent latch threshold = factor * I_MAX

/* Current controller
 *
 * k_d/k_q/ki_d/ki_q 不再用这里的常量，而是由标定出来的 R_PHASE / L_D / L_Q 与
 * config.i_bw 推导（foc.c 的 current_loop_retune()，极点对消），这样 i_bw 就是
 * 真正的穿越频率、且与电机无关。下面三个只是**未标定时的兜底**（出厂 R_PHASE=0），
 * 等价于"假设 L≈24 µH、R/L≈1800 rad/s"，保留是为了第一次上电/没跑标定时行为不变。 */
#define K_SCALE 0.000157f            // 兜底：k = K_SCALE*I_BW（假设 L≈24 µH：2π·24µH/V_PER_CMD）
#define KI_D (1800.0f * DT)                // 兜底：PI 零点，rad/sample（假设 R/L≈1800 rad/s）
#define KI_Q (1800.0f * DT)                // 同上（q 轴）
/* 推导出的 P 增益上限（指令 V/A）。防止 l_d/l_q 被写成量级错误的值时增益大 100
 * 倍直接失稳：本机（45 µH @ 1 kHz）只需 0.23，10 mH 级电机才用得到 10 */
#define I_LOOP_K_MAX		10.0f
#define OVERMODULATION 1.0f        // 1.0 = no overmodulation
#define CURRENT_FILT_ALPHA	.1f	// 1st order d/q current filter (not used in control)
#define VBUS_FILT_ALPHA		.1f		// 1st order bus voltage filter


#endif
