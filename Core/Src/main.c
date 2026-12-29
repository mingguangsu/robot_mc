#include "board.h"
#include "hpm_uart_drv.h"
#include "hpm_ewdg_drv.h"
#include "hpm_ppor_drv.h"
#include "hpm_otp_drv.h"
#include "hpm_gpio_drv.h"
#include "drv_adc.h"
#include "drv_pwm.h"
#include "drv_spi.h"
#include "drv_vofa.h"
#include "drv_pin.h"
#include "structs.h"
#include "motor_io.h"
#include "timing.h"
#include "endpoint_serial.h"
#include "prefs_defs.h"
#include "user_config.h"
#include <stdio.h>
#include <stdarg.h>
#include <string.h>

float __float_reg[80];
int __int_reg[256];
/* 布尔/标志类配置（见 user_config.h 的说明：TLV 里 bool 记录是 1 字节） */
uint8_t pre_calibrated_flag = 0;
uint8_t fet_temp_en_flag = 0;
uint8_t mot_temp_en_flag = 0;
uint8_t vel_limit_en_flag = 1;			// config.enable_vel_limit 默认 true：与改动前行为一致
uint8_t torque_vel_lim_en_flag = 0;		// config.enable_torque_vel_lim 默认 false
uint8_t gear_ref_valid_flag = 0;		// 双编参考未建立（跑一次 action.gear_capture 才置 1）
uint8_t gear_sec_reversed_flag = 0;		// 副编码器读数方向（1 = 随正转变小，解算前镜像）
uint8_t cogging_en_flag = 0;			// config.cogging_en：默认关（标定成功后再打开）
uint8_t cogging_valid_flag = 0;			// config.cogging_valid：表有效（标定成功才置 1）
uint8_t vel_sched_en_flag = 1;			// config.vel_sched_en：测速滞后大时自动降速度环带宽（默认开）
uint8_t mtpa_en_flag = 0;				// config.enable_mtpa：默认关（SPM 电机没有收益）
uint8_t stall_en_flag = 0;				// config.stall_enable：默认关（opt-in）
uint8_t stall_imp_en_flag = 0;			// config.stall_impedance_en：默认关（MIT 保持是正常工况）
uint8_t overload_en_flag = 0;			// config.overload_enable：默认关（opt-in）
PreferenceWriter prefs;

ControllerStruct controller;
ObserverStruct observer;
FSMStruct state;
EncoderStruct comm_encoder;
SecEncoderStruct sec_encoder;
CalStruct comm_encoder_cal;

CANTxMessage can_tx;
volatile IsrTiming isr_timing;
uint16_t adc_measurements_[3];
uint32_t _reboot_cookie;
static volatile unsigned offset_samples;
static uint32_t offset_sum[3];
static volatile bool control_ready;

void motor_watchdog_feed(void) { ewdg_refresh(HPM_EWDG0); }
void motor_reset(void) { ppor_sw_reset(HPM_PPOR, 1000); for (;;) {} }
void fault_shutdown(void) { motor_gate(0); controller.gate_drive_enabled = 0; }
void myprintf(const char *fmt, ...)
{
#if VOFA_ENABLE
    (void)fmt;
#else
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
#endif
}

uint32_t countkk;
void AdcFocIsr(void)
{
    led1_on();
    ISR_TIMING_BEGIN();
    motor_watchdog_feed();
    analog_sample(&controller);
    if (offset_samples < 60000U) {
        offset_sum[0] += controller.adc_a_raw;
        offset_sum[1] += controller.adc_b_raw;
        offset_sum[2] += controller.adc_c_raw;
        if (++offset_samples == 60000U) {
            controller.adc_a_offset = offset_sum[0] / 60000U;
            controller.adc_b_offset = offset_sum[1] / 60000U;
            controller.adc_c_offset = offset_sum[2] / 60000U;
        }
        return;
    }
    // countkk++;
    // if (countkk >= 200000)
    // {
    //     gpio_write_pin(CAL0_GPIO, CAL0_PORT, CAL0_PIN, 1);
    // }
    if (!control_ready) return;
    ISR_TIMING_MARK(ISR_SEG_ADC);
    check_faults(&controller);
    ISR_TIMING_MARK(ISR_SEG_FAULTS);
    if (ps_finish_sample(&comm_encoder, DT)) ps_update_pll(&comm_encoder, DT);
    ISR_TIMING_MARK(ISR_SEG_ENC);
    run_fsm(&state);
    ISR_TIMING_MARK(ISR_SEG_FSM);
#if VOFA_ENABLE
    /* analog_sample swaps logical A/B. Report physical U, V, W. */
printdata(controller.i_a,
          controller.i_b,
          comm_encoder.velocity_fast);
#endif
    can_proto_tick();
    can_frame_t frame;
    for(unsigned i=0; i<2 && can_rx_fetch(&frame); ++i) can_proto_rx(&frame, false);
    ISR_TIMING_MARK(ISR_SEG_CAN);
    ISR_TIMING_END();
    controller.loop_count++;
    led1_off();
}

int main(void)
{
    board_init();
#if VOFA_ENABLE
    debug_init();
#else
    board_init_console();
#endif
    user_pin_init();
    config_apply_defaults();
    preference_writer_load(&prefs);
    config_apply_limits();
    comm_encoder.m_zero = M_ZERO;
    comm_encoder.e_zero = E_ZERO;
    comm_encoder.ppairs = PPAIRS;
    if (EN_ENC_LINEARIZATION)
        memcpy(comm_encoder.offset_lut, &ENCODER_LUT, sizeof(comm_encoder.offset_lut));
    led1_on();
    led2_on();
    pmsm_adc_init();
    EncSPI_Init();
    clock_add_to_group(clock_watchdog0, 0);
    ewdg_config_t wd;
    ewdg_get_default_config(HPM_EWDG0, &wd);
    wd.enable_watchdog = true;
    wd.cnt_src_freq = 32768U;
    wd.ctrl_config.use_lowlevel_timeout = false;
    wd.ctrl_config.timeout_interrupt_us = 2000000U;
    wd.ctrl_config.timeout_reset_us = 4000000U;
    wd.int_rst_config.enable_timeout_reset = true;
    if (ewdg_init(HPM_EWDG0, &wd) != status_success) for (;;) {}
    pmsm_pwm_init();
    init_controller_params(&controller);
    set_dtc(&controller);
    while (offset_samples < 60000U) {}
    ps_sample(&comm_encoder, DT);
    ps_sec_probe();
    ps_dual_gear_restore(&comm_encoder);
    state.state = state.next_state = MENU_MODE;
    state.ready = state.print_pending = 1;
    motor_can_start();
    can_tx_init(&can_tx);
    can_proto_init();
    isr_timing.isr_period = clock_get_frequency(clock_cpu0) / PWM_FREQUENCY;
    isr_timing.reset_req = 1;
    control_ready = true;
    for (;;) {
#if !VOFA_ENABLE
        if (uart_check_status(BOARD_CONSOLE_UART_BASE, uart_stat_data_ready))
        {
            uint8_t ch = uart_read_byte(BOARD_CONSOLE_UART_BASE);
            if(!endpoint_serial_feed(ch)) update_fsm(&state,ch);
        }
        endpoint_serial_poll();
#endif
        can_proto_poll();
        run_fsm_slow(&state);
    }
}

void console_write_raw(const uint8_t *data, uint32_t size){
#if VOFA_ENABLE
    (void)data;
    (void)size;
#else
    while(size--) uart_send_byte(BOARD_CONSOLE_UART_BASE, *data++);
#endif
}

uint64_t board_serial_number(void)
{
    uint32_t lo = otp_read_from_shadow(OTP_SOC_UUID_IDX);
    uint32_t hi = otp_read_from_shadow(OTP_SOC_UUID_IDX + 1U);
    return ((uint64_t)hi << 32) | lo;
}

long exception_handler(long cause, long epc)
{
    (void)cause;
    (void)epc;
    fault_shutdown();
    for (;;) {} /* watchdog resets after gate shutdown */
}
