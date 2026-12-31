#include "drv_pwm.h"
#include "drv_pin.h"
#include "phase_current_law.h"
#include "hpm_qeiv2_drv.h"
#include "hpm_gpio_drv.h"
#include "hpm_pwmv2_drv.h"

uint32_t hpm_pwm_reload;

#define ResetPwmOutput()                                                                       \
    do                                                                                         \
    {                                                                                          \
        for (unsigned int ch = 0; ch < 6; ++ch)                                                \
        {                                                                                      \
            BOARD_PMSM0PWM->PWM[ch].CFG1 = (BOARD_PMSM0PWM->PWM[ch].CFG1 &                     \
                                            ~PWMV2_PWM_CFG1_FORCE_TIME_MASK) |                 \
                                           PWMV2_PWM_CFG1_FORCE_TIME_SET(pwm_force_at_reload); \
        }                                                                                      \
        BOARD_PMSM0PWM->GLB_CTRL &= ~BRIDGE_PWM_FORCE_BITS;                                    \
    } while (0)

#define DisablePwmOutput() \
    do { \  
        BOARD_PMSM0PWM->WORK_CTRL0 = PWM_UNLOCK_KEY; \
        BOARD_PMSM0PWM->FORCE_MODE = (BOARD_PMSM0PWM->FORCE_MODE & \
            ~(PWMV2_FORCE_MODE_POLARITY_SET(0x3FU) | PWMV2_FORCE_MODE_FORCE_MODE_SET(0xFFFU))) | \
            PWMV2_FORCE_MODE_FORCE_MODE_SET(0x555U); /* Force level 1 on all six pins. */ \
        for (unsigned int ch = 0; ch < 6; ++ch) { \
            BOARD_PMSM0PWM->PWM[ch].CFG1 = (BOARD_PMSM0PWM->PWM[ch].CFG1 & \
                ~(PWMV2_PWM_CFG1_FORCE_TIME_MASK | PWMV2_PWM_CFG1_FORCE_UPDATE_TIME_MASK)) | \
                PWMV2_PWM_CFG1_SW_FORCE_EN_MASK; \
        } \
        BOARD_PMSM0PWM->WORK_CTRL1 |= PWMV2_WORK_CTRL1_SHADOW_LOCK_MASK; \
        BOARD_PMSM0PWM->GLB_CTRL |= BRIDGE_PWM_FORCE_BITS; \
    } while (0)
    

static void pwm_pins_init(void)
{
    HPM_IOC->PAD[IOC_PAD_PE00].FUNC_CTL = IOC_PE00_FUNC_CTL_PWM0_P_0;
    HPM_IOC->PAD[IOC_PAD_PE01].FUNC_CTL = IOC_PE01_FUNC_CTL_PWM0_P_1;
    HPM_IOC->PAD[IOC_PAD_PE02].FUNC_CTL = IOC_PE02_FUNC_CTL_PWM0_P_2;
    HPM_IOC->PAD[IOC_PAD_PE03].FUNC_CTL = IOC_PE03_FUNC_CTL_PWM0_P_3;
    HPM_IOC->PAD[IOC_PAD_PE04].FUNC_CTL = IOC_PE04_FUNC_CTL_PWM0_P_4;
    HPM_IOC->PAD[IOC_PAD_PE05].FUNC_CTL = IOC_PE05_FUNC_CTL_PWM0_P_5;
}

void pwmv2_duty_init(PWMV2_Type *ptr)
{
    pwmv2_cmp_config_t cmp_cfg[2] = {0};
    pwmv2_pair_config_t pwm_cfg = {0};

    hpm_pwm_reload = clock_get_frequency(clock_pwm0) / PWM_FREQUENCY - 1U;
    pwmv2_disable_counter(ptr, pwm_counter_0);
    pwmv2_reset_counter(ptr, pwm_counter_0);

    pwmv2_shadow_register_unlock(ptr);
    pwmv2_set_shadow_val(ptr, PWMV2_SHADOW_INDEX(0), PWM_RELOAD, 0, false);
    pwmv2_set_shadow_val(ptr, PWMV2_SHADOW_INDEX(16), 0, 0, false);
    pwmv2_set_shadow_val(ptr, PWMV2_SHADOW_INDEX(17), 1000, 0, false);  // FOC IRQ 1000 PWM ticks after CMP16 triggers ADC and SPI.
    pwmv2_shadow_register_lock(ptr);

    pwmv2_counter_select_data_offset_from_shadow_value(BOARD_PMSM0PWM, pwm_counter_0, PWMV2_SHADOW_INDEX(0));
    pwmv2_counter_burst_disable(ptr, pwm_counter_0);
    pwmv2_set_reload_update_time(ptr, pwm_counter_0, pwm_reload_update_on_reload);

    pwmv2_counter_select_data_offset_from_shadow_value(BOARD_PMSM0PWM, pwm_counter_1, PWMV2_SHADOW_INDEX(0));
    pwmv2_counter_burst_disable(ptr, pwm_counter_1);
    pwmv2_set_reload_update_time(ptr, pwm_counter_1, pwm_reload_update_on_reload);

    pwmv2_counter_select_data_offset_from_shadow_value(BOARD_PMSM0PWM, pwm_counter_2, PWMV2_SHADOW_INDEX(0));
    pwmv2_counter_burst_disable(ptr, pwm_counter_2);
    pwmv2_set_reload_update_time(ptr, pwm_counter_2, pwm_reload_update_on_reload);

    pwmv2_select_cmp_source(ptr, PWMV2_CMP_INDEX(16), cmp_value_from_shadow_val, PWMV2_SHADOW_INDEX(16));
    pwmv2_cmp_update_trig_time(ptr, PWMV2_CMP_INDEX(16), pwm_shadow_register_update_on_reload);
    pwmv2_set_trigout_cmp_index(ptr, pwm_channel_0, PWMV2_CMP_INDEX(16)); // trigger ADC
#if ADC_TRIGGER_TRACE_PA28 == 4
    /* TRGO1 sets at CMP17 and clears at reload. PA28 inverts it. */
    pwmv2_set_trigout_cmp_index(ptr, pwm_channel_1, PWMV2_CMP_INDEX(17));
#endif
    /* PWM DMA0/DMA1 both fire at CMP16 to launch SPI0/SPI1 encoder reads. */
    pwmv2_enable_dma_at_compare_point(ptr, 0, PWMV2_CMP_INDEX(16));
    pwmv2_enable_dma_at_compare_point(ptr, 1, PWMV2_CMP_INDEX(16));

    pwmv2_select_cmp_source(ptr, PWMV2_CMP_INDEX(17), cmp_value_from_shadow_val, PWMV2_SHADOW_INDEX(17));
    pwmv2_cmp_update_trig_time(ptr, PWMV2_CMP_INDEX(17), pwm_shadow_register_update_on_reload);
    pwmv2_enable_cmp_irq(BOARD_PMSM0PWM, PWMV2_CMP_INDEX(17));
    intc_m_enable_irq_with_priority(BOARD_PMSM0APP_PWM_IRQ, 6); // trigger Current Loop

    cmp_cfg[0].cmp = PWM_RELOAD;
    cmp_cfg[0].enable_half_cmp = false;
    cmp_cfg[0].enable_hrcmp = false;
    cmp_cfg[0].cmp_source = cmp_value_from_shadow_val;
    cmp_cfg[0].cmp_source_index = PWMV2_SHADOW_INDEX(1);
    cmp_cfg[0].update_trigger = pwm_shadow_register_update_on_reload;

    cmp_cfg[1].cmp = PWM_RELOAD;
    cmp_cfg[1].enable_half_cmp = false;
    cmp_cfg[1].enable_hrcmp = false;
    cmp_cfg[1].cmp_source = cmp_value_from_shadow_val;
    cmp_cfg[1].cmp_source_index = PWMV2_SHADOW_INDEX(2);
    cmp_cfg[1].update_trigger = pwm_shadow_register_update_on_reload;

    pwm_cfg.pwm[0].enable_output = true;
    pwm_cfg.pwm[0].enable_async_fault = false;
    pwm_cfg.pwm[0].enable_sync_fault = false;
    pwm_cfg.pwm[0].invert_output = false;
    pwm_cfg.pwm[0].enable_four_cmp = false;
    pwm_cfg.pwm[0].update_trigger = pwm_reload_update_on_reload;
    pwm_cfg.pwm[0].dead_zone_in_half_cycle = PWM_DEAD_AREA_TICK;

    pwm_cfg.pwm[1].enable_output = true;
    pwm_cfg.pwm[1].enable_async_fault = false;
    pwm_cfg.pwm[1].enable_sync_fault = false;
    pwm_cfg.pwm[1].invert_output = false;
    pwm_cfg.pwm[1].enable_four_cmp = false;
    pwm_cfg.pwm[1].update_trigger = pwm_reload_update_on_reload;
    pwm_cfg.pwm[1].dead_zone_in_half_cycle = PWM_DEAD_AREA_TICK;
    pwmv2_setup_waveform_in_pair(ptr, pwm_channel_0, &pwm_cfg, PWMV2_CMP_INDEX(0), &cmp_cfg[0], 2);
    cmp_cfg[0].cmp_source_index = PWMV2_SHADOW_INDEX(3);
    cmp_cfg[1].cmp_source_index = PWMV2_SHADOW_INDEX(4);
    pwmv2_setup_waveform_in_pair(ptr, pwm_channel_2, &pwm_cfg, PWMV2_CMP_INDEX(4), &cmp_cfg[0], 2);
    cmp_cfg[0].cmp_source_index = PWMV2_SHADOW_INDEX(5);
    cmp_cfg[1].cmp_source_index = PWMV2_SHADOW_INDEX(6);
    pwmv2_setup_waveform_in_pair(ptr, pwm_channel_4, &pwm_cfg, PWMV2_CMP_INDEX(8), &cmp_cfg[0], 2);

    DisablePwmOutput();
    SetPwmDuty50();
    pwm_pins_init();

    pwmv2_enable_multi_counter_sync(ptr, 0x07);
    pwmv2_start_pwm_output_sync(ptr, 0x07);

    /* Enable PWM counter to start generating trigger signals */
    pwmv2_enable_counter(ptr, pwm_counter_0);
}

uint32_t pwm_duty_set(uint16_t chn, float duty)
{
    uint32_t pwm_reload;
    uint32_t pwm_cmp_half, pwm_reload_half;
    uint32_t index0, index1;

    pwm_reload = (int32_t)(PWM_RELOAD);
    pwm_cmp_half = (uint32_t)(duty * pwm_reload) >> 1;
    pwm_reload_half = PWM_RELOAD >> 1;
    switch (chn)
    {
    case 0:
        index0 = BOARD_PMSM0PWM_CMP_INDEX_0;
        index1 = BOARD_PMSM0PWM_CMP_INDEX_1;
        break;
    case 1:
        index0 = BOARD_PMSM0PWM_CMP_INDEX_2;
        index1 = BOARD_PMSM0PWM_CMP_INDEX_3;
        break;
    case 2:
        index0 = BOARD_PMSM0PWM_CMP_INDEX_4;
        index1 = BOARD_PMSM0PWM_CMP_INDEX_5;
        break;
    default:
        return 1;
    }

    pwmv2_shadow_register_unlock(BOARD_PMSM0PWM);
    pwmv2_set_shadow_val(BOARD_PMSM0PWM, (index0 + 1), (pwm_reload_half - pwm_cmp_half), 0, false);
    pwmv2_set_shadow_val(BOARD_PMSM0PWM, (index1 + 1), (pwm_reload_half + pwm_cmp_half), 0, false);
    pwmv2_shadow_register_lock(BOARD_PMSM0PWM);

    return 0;
}

ATTR_RAMFUNC void brake_all_pwm_output(PWMV2_Type *ptr)
{
    pwmv2_set_force_update_time(ptr, BOARD_BLDC_UH_PWM_OUTPIN, pwm_force_immediately);
    pwmv2_set_force_update_time(ptr, BOARD_BLDC_UL_PWM_OUTPIN, pwm_force_immediately);
    pwmv2_set_force_update_time(ptr, BOARD_BLDC_VH_PWM_OUTPIN, pwm_force_immediately);
    pwmv2_set_force_update_time(ptr, BOARD_BLDC_VL_PWM_OUTPIN, pwm_force_immediately);
    pwmv2_set_force_update_time(ptr, BOARD_BLDC_WH_PWM_OUTPIN, pwm_force_immediately);
    pwmv2_set_force_update_time(ptr, BOARD_BLDC_WL_PWM_OUTPIN, pwm_force_immediately);

    pwmv2_force_update_time_by_shadow(ptr, BOARD_BLDC_UH_PWM_OUTPIN, pwm_force_update_shadow_immediately);
    pwmv2_force_update_time_by_shadow(ptr, BOARD_BLDC_UL_PWM_OUTPIN, pwm_force_update_shadow_immediately);
    pwmv2_force_update_time_by_shadow(ptr, BOARD_BLDC_VH_PWM_OUTPIN, pwm_force_update_shadow_immediately);
    pwmv2_force_update_time_by_shadow(ptr, BOARD_BLDC_VL_PWM_OUTPIN, pwm_force_update_shadow_immediately);
    pwmv2_force_update_time_by_shadow(ptr, BOARD_BLDC_WH_PWM_OUTPIN, pwm_force_update_shadow_immediately);
    pwmv2_force_update_time_by_shadow(ptr, BOARD_BLDC_WL_PWM_OUTPIN, pwm_force_update_shadow_immediately);

    pwmv2_enable_force_by_software(ptr, BOARD_BLDC_UH_PWM_OUTPIN);
    pwmv2_enable_force_by_software(ptr, BOARD_BLDC_UL_PWM_OUTPIN);
    pwmv2_enable_force_by_software(ptr, BOARD_BLDC_VH_PWM_OUTPIN);
    pwmv2_enable_force_by_software(ptr, BOARD_BLDC_VL_PWM_OUTPIN);
    pwmv2_enable_force_by_software(ptr, BOARD_BLDC_WH_PWM_OUTPIN);
    pwmv2_enable_force_by_software(ptr, BOARD_BLDC_WL_PWM_OUTPIN);

    pwmv2_enable_software_force(ptr, BOARD_BLDC_UH_PWM_OUTPIN);
    pwmv2_enable_software_force(ptr, BOARD_BLDC_UL_PWM_OUTPIN);
    pwmv2_enable_software_force(ptr, BOARD_BLDC_VH_PWM_OUTPIN);
    pwmv2_enable_software_force(ptr, BOARD_BLDC_VL_PWM_OUTPIN);
    pwmv2_enable_software_force(ptr, BOARD_BLDC_WH_PWM_OUTPIN);
    pwmv2_enable_software_force(ptr, BOARD_BLDC_WL_PWM_OUTPIN);

    pwmv2_shadow_register_unlock(ptr);
    pwmv2_force_output(ptr, BOARD_BLDC_UH_PWM_OUTPIN, pwm_force_output_0, false);
    pwmv2_force_output(ptr, BOARD_BLDC_UL_PWM_OUTPIN, pwm_force_output_1, false);
    pwmv2_force_output(ptr, BOARD_BLDC_VH_PWM_OUTPIN, pwm_force_output_0, false);
    pwmv2_force_output(ptr, BOARD_BLDC_VL_PWM_OUTPIN, pwm_force_output_1, false);
    pwmv2_force_output(ptr, BOARD_BLDC_WH_PWM_OUTPIN, pwm_force_output_0, false);
    pwmv2_force_output(ptr, BOARD_BLDC_WL_PWM_OUTPIN, pwm_force_output_1, false);
    pwmv2_shadow_register_lock(ptr);
}
void pmsm_pwm_init(void)
{
    pwmv2_duty_init(HPM_PWM0);
}

#include "drv_adc.h"
void AdcFocIsr(void);
uint32_t adc_error;
SDK_DECLARE_EXT_ISR_M(BOARD_PMSM0APP_PWM_IRQ, isr_current_loop)
void isr_current_loop(void)
{
    uint32_t status;
    status = pwmv2_get_cmp_irq_status(BOARD_PMSM0PWM);

    if (PWM_IRQ_CMP(BOARD_PMSM0_PWM_TRIG_CMP_INDEX_CURRENTLOOP) == (status & PWM_IRQ_CMP(BOARD_PMSM0_PWM_TRIG_CMP_INDEX_CURRENTLOOP)))
    {
        if (motor_adc_pair_ready())
        {
            AdcFocIsr();
        }
        else
        {
            adc_error++;
        }
        pwmv2_clear_cmp_irq_status(BOARD_PMSM0PWM, status);
    }
}

void SetPwmDuty50(void)
{
    pwm_duty_set(0, 0.5f);
    pwm_duty_set(1, 0.5f);
    pwm_duty_set(2, 0.5f);
}



uint32_t motor_pwm_period(void)
{
    return hpm_pwm_reload;
}

/* At CMP16 = 0 the first active compare is the distance to the next edge.
 * CMP_VAL_WORK includes 8 fractional bits. Channels are physical U/V/W. */
int motor_pwm_worst_phase(uint32_t min_ticks)
{
    return pcl_worst_phase(pwmv2_get_cmp_working_status(BOARD_PMSM0PWM, 0) >> 8,
                           pwmv2_get_cmp_working_status(BOARD_PMSM0PWM, 4) >> 8,
                           pwmv2_get_cmp_working_status(BOARD_PMSM0PWM, 8) >> 8,
                           min_ticks);
}

void motor_pwm_write(float u, float v, float w)
{
    pwm_duty_set(0, u);
    pwm_duty_set(1, v);
    pwm_duty_set(2, w);
}

void motor_gate(int enable)
{
    if (enable) { ResetPwmOutput(); } else { DisablePwmOutput(); }
}
void motor_led(int enable)
{
    gpio_write_pin(HPM_GPIO0, 0, 29, enable);
}
unsigned motor_irq_save(void)
{
    return disable_global_irq(CSR_MSTATUS_MIE_MASK) & CSR_MSTATUS_MIE_MASK;
}
void motor_irq_restore(unsigned state)
{
    restore_global_irq(state);
}
