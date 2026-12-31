#include "drv_adc.h"
#include <stdint.h>
#include <stdio.h>

#include "hpm_tsns_drv.h"
#include "hpm_otp_drv.h"
#include "hpm_adc16_drv.h"
#if defined(HPMSOC_HAS_HPMSDK_PWMV2)
#include "hpm_pwmv2_drv.h"
#endif
#ifndef ADC_SOC_NO_HW_TRIG_SRC
#include "hpm_trgm_drv.h"
#include "hpm_trgmmux_src.h"
#endif
#include "hpm_adc.h"
#include "hpm_interrupt.h"
#include "board.h"

#include "drv_pwm.h"
#include "drv_pin.h"

ATTR_PLACE_AT_NONCACHEABLE_WITH_ALIGNMENT(ADC_SOC_DMA_ADDR_ALIGNMENT)
volatile uint32_t adc_buff[3][BOARD_PMSM0_ADC_SEQ_DMA_SIZE_IN_4BYTES] = {0};  /* ADC2: U, ADC3: V then W */

void init_trigger_mux(uint8_t TRAG_INPUT, uint8_t TRAG_INPUT_FOR_ADC)
{
    trgm_output_t trgm_output_cfg = {0};

    trgm_output_cfg.invert = false;
    trgm_output_cfg.type = trgm_output_same_as_input;
    trgm_output_cfg.input = TRAG_INPUT;
    trgm_output_config(HPM_TRGM0, TRAG_INPUT_FOR_ADC, &trgm_output_cfg);
}

void init_trigger_cfg(ADC16_Type *ptr, uint8_t *channels, uint8_t trig_len)
{
    adc_pmt_config_t pmt_cfg = {0};
    pmt_cfg.module = ADCX_MODULE_ADC16;

    pmt_cfg.config.adc16.trig_ch = ADC16_CONFIG_TRG0A;
    pmt_cfg.config.adc16.trig_len = trig_len;
    for (uint8_t i = 0; i < trig_len; i++)
    {
        pmt_cfg.config.adc16.adc_ch[i] = channels[i];
        pmt_cfg.config.adc16.inten[i] = (i + 1U == trig_len); /* Signal only after the last sample. */
    }
    pmt_cfg.adc_base.adc16 = ptr;
    hpm_adc_set_preempt_config(&pmt_cfg);
}

void adc_cfg_init(ADC16_Type *ptr, uint8_t channel, uint32_t sample_cycle)
{
    adc_config_t cfg = {0};
    adc_channel_config_t ch_cfg = {0};
    cfg.module = ADCX_MODULE_ADC16;
    hpm_adc_init_default_config(&cfg);

    cfg.config.adc16.res = adc16_res_12_bits;
    cfg.config.adc16.conv_mode = adc16_conv_mode_preemption;
    cfg.config.adc16.adc_clk_div = adc16_clock_divider_4;
    cfg.config.adc16.sel_sync_ahb = true;
    cfg.config.adc16.adc_ahb_en = true;
    cfg.adc_base.adc16 = ptr;
    hpm_adc_init(&cfg);

    ch_cfg.module = ADCX_MODULE_ADC16;
    hpm_adc_init_channel_default_config(&ch_cfg);

    ch_cfg.config.adc16_ch.sample_cycle = sample_cycle;
    ch_cfg.adc_base.adc16 = ptr;
    ch_cfg.config.adc16_ch.ch = channel;
    hpm_adc_channel_init(&ch_cfg);
}

void adc_module_cfg(adc_type *adc_typ, ADC16_Type *HPM_ADC_BASE)
{
    adc_typ->adc_base.adc16 = HPM_ADC_BASE;
    adc_typ->module = ADCX_MODULE_ADC16;
}

void adc_init_udc_temp(uint8_t udc_channel, uint8_t temp_board_channel, uint8_t temp_motor_channel, uint8_t ref_1d65_channel, uint32_t sample_cycle)
{
    board_init_adc_clock(HPM_ADC2, true);
    adc16_config_t cfg = {0};

    /* initialize an ADC instance */
    adc16_get_default_config(&cfg);
    cfg.res = adc16_res_16_bits;
    cfg.conv_mode = adc16_conv_mode_period;
    cfg.adc_clk_div = adc16_clock_divider_4;
    cfg.sel_sync_ahb = true;
    /* adc16 initialization */
    adc16_init(HPM_ADC2, &cfg);

    adc16_channel_config_t ch_cfg = {0};
    adc16_prd_config_t prd_cfg = {0};
    /* get a default channel config */
    adc16_get_channel_default_config(&ch_cfg);

    /* initialize an udc ADC channel */
    ch_cfg.ch = udc_channel;
    ch_cfg.sample_cycle = sample_cycle;
    adc16_init_channel(HPM_ADC2, &ch_cfg);

    prd_cfg.ch = udc_channel;
    prd_cfg.prescale = 22;    /* Set divider: 2^22 clocks */
    prd_cfg.period_count = 5; /* 104.86ms when AHB clock at 200MHz is ADC clock source  104.86ms =2^22*5 /200M */
    adc16_set_prd_config(HPM_ADC2, &prd_cfg);

    /* initialize an temp ADC channel */
    ch_cfg.ch = temp_board_channel;
    ch_cfg.sample_cycle = sample_cycle;
    adc16_init_channel(HPM_ADC2, &ch_cfg);

    prd_cfg.ch = temp_board_channel;
    prd_cfg.prescale = 22;    /* Set divider: 2^22 clocks */
    prd_cfg.period_count = 5; /* 104.86ms when AHB clock at 200MHz is ADC clock source */
    adc16_set_prd_config(HPM_ADC2, &prd_cfg);

    /* initialize an temp ADC channel */
    ch_cfg.ch = temp_motor_channel;
    ch_cfg.sample_cycle = sample_cycle;
    adc16_init_channel(HPM_ADC2, &ch_cfg);

    prd_cfg.ch = temp_motor_channel;
    prd_cfg.prescale = 22;    /* Set divider: 2^22 clocks */
    prd_cfg.period_count = 5; /* 104.86ms when AHB clock at 200MHz is ADC clock source */
    adc16_set_prd_config(HPM_ADC2, &prd_cfg);

    /* initialize an ref ADC channel */
    ch_cfg.ch = ref_1d65_channel;
    ch_cfg.sample_cycle = sample_cycle;
    adc16_init_channel(HPM_ADC2, &ch_cfg);

    prd_cfg.ch = ref_1d65_channel;
    prd_cfg.prescale = 22;    /* Set divider: 2^22 clocks */
    prd_cfg.period_count = 5; /* 104.86ms when AHB clock at 200MHz is ADC clock source */
    adc16_set_prd_config(HPM_ADC2, &prd_cfg);
}

void init_temp_udc_pins(void)
{
    HPM_IOC->PAD[IOC_PAD_PF20].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK; // NTC_Motor ADC2 CH3
    HPM_IOC->PAD[IOC_PAD_PF21].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK; // NTC_Board ADC2 CH2

    HPM_IOC->PAD[IOC_PAD_PF28].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK; // U
    HPM_IOC->PAD[IOC_PAD_PF29].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK; // V
    HPM_IOC->PAD[IOC_PAD_PF30].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK; // W

    HPM_IOC->PAD[IOC_PAD_PF31].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK; // VBUS      ADC2 CH7

    HPM_IOC->PAD[IOC_PAD_PF27].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK; // 1V65_REF  ADC2 CH0
}

void pmsm_adc_init(void)
{
    init_temp_udc_pins();

    adc_init_udc_temp(BOARD_APP_ADC16_UDC_CH, BOARD_APP_ADC16_TEMP_BOARD_CH, BOARD_APP_ADC16_TEMP_MOTOR_CH, BOARD_APP_ADC16_REF_1D65_CH, 20);

    /* Initialize ADC clock for motor phase current sampling */
    board_init_adc_clock(BOARD_PMSM0_ADC_U_BASE, true);
    board_init_adc_clock(BOARD_PMSM0_ADC_V_BASE, true);

    /* PF28..30 share ADC2/3. Keep U and V simultaneous, then sample W on ADC3. */
    adc_cfg_init(BOARD_PMSM0_ADC_U_BASE, BOARD_PMSM0_ADC_CH_U, 15);
    adc_cfg_init(BOARD_PMSM0_ADC_V_BASE, BOARD_PMSM0_ADC_CH_V, 15);
    adc16_channel_config_t w_cfg = {0};
    adc16_get_channel_default_config(&w_cfg);
    w_cfg.ch = BOARD_PMSM0_ADC_CH_W;
    w_cfg.sample_cycle = 15;
    adc16_init_channel(BOARD_PMSM0_ADC_V_BASE, &w_cfg);

    init_trigger_mux(HPM_TRGM0_INPUT_SRC_PWM0_TRGO_0, TRGM_TRGOCFG_ADCX_PTRGI0A);
#if ADC_TRIGGER_TRACE_PA28
#if ADC_TRIGGER_TRACE_PA28 == 4
    /* Mark reload to CMP17 on PA28. The ADC remains on TRGO0/CMP16. */
    trgm_output_t marker = {0};
    marker.input = HPM_TRGM0_INPUT_SRC_PWM0_TRGO_1;
    marker.type = trgm_output_same_as_input;
    marker.invert = true;
    trgm_output_config(HPM_TRGM0, TRGM_TRGOCFG_TRGM_P_28, &marker);
#else
    init_trigger_mux(HPM_TRGM0_INPUT_SRC_PWM0_TRGO_0, TRGM_TRGOCFG_TRGM_P_28);
#endif
    trgm_enable_io_output(HPM_TRGM0, 1UL << 28);
    HPM_IOC->PAD[IOC_PAD_PA28].FUNC_CTL = IOC_PA28_FUNC_CTL_TRGM_P_28;
#endif
    uint8_t adc2_channels[] = {BOARD_PMSM0_ADC_CH_U};
    uint8_t adc3_channels[] = {BOARD_PMSM0_ADC_CH_V, BOARD_PMSM0_ADC_CH_W};
    init_trigger_cfg(BOARD_PMSM0_ADC_U_BASE, adc2_channels, 1);
    init_trigger_cfg(BOARD_PMSM0_ADC_V_BASE, adc3_channels, 2);

    adc16_set_pmt_queue_enable(BOARD_PMSM0_ADC_U_BASE, BOARD_PMSM0_ADC_TRG, true);
    adc16_set_pmt_queue_enable(BOARD_PMSM0_ADC_V_BASE, BOARD_PMSM0_ADC_TRG, true);

    adc_type hpm_adc_motor0_a = {0};
    adc_type hpm_adc_motor0_b = {0};

    adc_module_cfg(&hpm_adc_motor0_a, BOARD_PMSM0_ADC_U_BASE);
    adc_module_cfg(&hpm_adc_motor0_b, BOARD_PMSM0_ADC_V_BASE);

    hpm_adc_init_pmt_dma(&hpm_adc_motor0_a, core_local_mem_to_sys_address(BOARD_RUNNING_CORE, (uint32_t)adc_buff[0]));
    hpm_adc_init_pmt_dma(&hpm_adc_motor0_b, core_local_mem_to_sys_address(BOARD_RUNNING_CORE, (uint32_t)adc_buff[1]));

}

/* CMP17 follows the synchronous CMP16 ADC trigger. Consume completion for
 * both ADC queues before using this period's DMA samples. */
bool motor_adc_pair_ready(void)
{
    uint32_t u = adc16_get_status_flags(BOARD_PMSM0_ADC_U_BASE);
    uint32_t v = adc16_get_status_flags(BOARD_PMSM0_ADC_V_BASE);
    adc16_clear_status_flags(BOARD_PMSM0_ADC_U_BASE, BOARD_PMSM0_ADC_TRIG_FLAG);
    adc16_clear_status_flags(BOARD_PMSM0_ADC_V_BASE, BOARD_PMSM0_ADC_TRIG_FLAG);
    return (u & v & BOARD_PMSM0_ADC_TRIG_FLAG) != 0;
}

int get_udc(void) {
      uint16_t adc_value = 0;
    if (adc16_get_prd_result(HPM_ADC2, BOARD_APP_ADC16_UDC_CH, &adc_value) == status_success)
    {
        return (adc_value >> 1);
    }
    return 0;
}

int get_temp(void)
{
    uint16_t adc_value = 0;

    if (adc16_get_prd_result(HPM_ADC2, BOARD_APP_ADC16_TEMP_BOARD_CH, &adc_value) == status_success)
    {
        return (adc_value >> 4);
    }

    return 0;
}

int16_t get_temp_motor(void)
{
    uint16_t adc_value = 0;

    if (adc16_get_prd_result(HPM_ADC2, BOARD_APP_ADC16_TEMP_MOTOR_CH, &adc_value) == status_success)
    {
        return (adc_value >> 1);
    }

    return 0;
}
/* HPM ADC16 keeps the valid 12 bits in bits [15:4] of the DMA result. */
void motor_adc_read(int *u, int *v, int *w, int *vbus, uint16_t aux[3])
{
    *u = ((uint16_t)adc_buff[0][0]) >> 4;
    *v = ((uint16_t)adc_buff[1][0]) >> 4;
    *w = ((uint16_t)adc_buff[1][1]) >> 4;
    *vbus = get_udc() >> 3;
    aux[0] = *vbus;
    aux[1] = get_temp();
    aux[2] = ((uint16_t)get_temp_motor()) >> 3;
}
